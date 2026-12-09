//! `ArrowRecorder`: the kernel's ground-truth event log as Arrow IPC files (`software_architecture.md` §5).
//!
//! One file per table, written in record batches of `batch_rows` rows with LZ4 frame compression:
//!
//! | Table | One row per | Key columns |
//! |---|---|---|
//! | `arrivals` | inbound or real replayed (`Replay…`) message reaching the engine | `arrival` (0, 1, …), `t`, `src`, `type`, order fields |
//! | `events` | engine output event (public and private, including hidden executions) | `arrival` (cause), `ts`, `seq`, `kind` |
//! | `batches` | published feed packet | `batch_id`, `ts`, `arrival`, `n_mbo` |
//! | `deliveries` | packet or report bundle delivered to a strategy | `owner`, `t`, `engine_ts`, `kind`, `batch_id` |
//! | `actions` | strategy request | `owner`, `t_local`, `t_sent`, `t_arrive`, `kind`, client ids |
//! | `reports` | execution report as the strategy received it | `owner`, `t`, `engine_ts`, `seq`, `kind`, client ids |
//!
//! Enum columns are dictionary-encoded strings with fixed dictionaries (`names`). The arrivals alone determine every
//! engine event (`read::verify_log` replays them); deliveries, batches and events determine what each strategy saw.

use crate::names;
use arrow_array::builder::{BooleanBuilder, Int64Builder, StringDictionaryBuilder, UInt32Builder, UInt64Builder};
use arrow_array::types::Int8Type;
use arrow_array::{ArrayRef, RecordBatch, StringArray};
use arrow_ipc::writer::{FileWriter, IpcWriteOptions};
use arrow_ipc::CompressionType;
use arrow_schema::{DataType, Field, Schema, SchemaRef};
use mscl_core::*;
use mscl_engine::ReplayMsg;
use mscl_kernel::{Action, Batch, DeliveryKind, ExecReport, PublicBook, Recorder, Report};
use serde::{Deserialize, Serialize};
use std::fs::File;
use std::io::BufWriter;
use std::path::{Path, PathBuf};
use std::sync::Arc;

#[derive(Clone, Copy, Debug)]
pub struct IoOptions {
    /// Rows per record batch.
    pub batch_rows: usize,
    /// LZ4 frame compression of record-batch buffers.
    pub compress: bool,
}

impl Default for IoOptions {
    fn default() -> Self {
        IoOptions { batch_rows: 65_536, compress: true }
    }
}

/// A finished output file, as listed in the run manifest.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct OutputFile {
    pub name: String,
    pub path: String,
    pub rows: u64,
    pub bytes: u64,
    pub sha256: String,
}

// ------------------------------------------------------------------------------------------------ column helpers

pub(crate) fn dict_type() -> DataType {
    DataType::Dictionary(Box::new(DataType::Int8), Box::new(DataType::Utf8))
}

struct Dict(StringDictionaryBuilder<Int8Type>);

impl Dict {
    fn new(values: &[&str]) -> Self {
        let d = StringArray::from(values.to_vec());
        Dict(StringDictionaryBuilder::new_with_dictionary(1024, &d).expect("small dictionary"))
    }
    fn push(&mut self, v: Option<&str>) {
        match v {
            Some(s) => {
                self.0.append_value(s);
            }
            None => self.0.append_null(),
        }
    }
    /// Keeps the (fixed) dictionary, so every batch carries the same one.
    fn finish(&mut self) -> ArrayRef {
        Arc::new(self.0.finish_preserve_values())
    }
}

fn f(name: &str, t: DataType, nullable: bool) -> Field {
    Field::new(name, t, nullable)
}

fn fin<B: arrow_array::builder::ArrayBuilder>(b: &mut B) -> ArrayRef {
    b.finish()
}

trait Cols {
    fn schema() -> Schema;
    fn len(&self) -> usize;
    fn arrays(&mut self) -> Vec<ArrayRef>;
}

struct Table<C: Cols> {
    name: &'static str,
    cols: C,
    schema: SchemaRef,
    w: Option<FileWriter<BufWriter<File>>>,
    rows: u64,
    path: PathBuf,
}

impl<C: Cols> Table<C> {
    fn create(dir: &Path, name: &'static str, cols: C, opts: &IoOptions) -> Result<Self, String> {
        let schema = Arc::new(C::schema());
        let path = dir.join(format!("{name}.arrow"));
        let file = File::create(&path).map_err(|e| format!("{}: {e}", path.display()))?;
        let mut o = IpcWriteOptions::default();
        if opts.compress {
            o = o.try_with_compression(Some(CompressionType::LZ4_FRAME)).map_err(|e| e.to_string())?;
        }
        let w = FileWriter::try_new_with_options(BufWriter::new(file), &schema, o).map_err(|e| e.to_string())?;
        Ok(Table { name, cols, schema, w: Some(w), rows: 0, path })
    }

    fn flush(&mut self) -> Result<(), String> {
        if self.cols.len() == 0 {
            return Ok(());
        }
        let rb = RecordBatch::try_new(self.schema.clone(), self.cols.arrays()).map_err(|e| e.to_string())?;
        self.rows += rb.num_rows() as u64;
        self.w.as_mut().ok_or("table already closed")?.write(&rb).map_err(|e| format!("{}: {e}", self.name))
    }

    fn maybe_flush(&mut self, max: usize) -> Result<(), String> {
        if self.cols.len() >= max {
            self.flush()?;
        }
        Ok(())
    }

    fn close(&mut self) -> Result<OutputFile, String> {
        self.flush()?;
        if let Some(mut w) = self.w.take() {
            w.finish().map_err(|e| e.to_string())?;
            let mut inner = w.into_inner().map_err(|e| e.to_string())?;
            std::io::Write::flush(&mut inner).map_err(|e| e.to_string())?;
        }
        let bytes = std::fs::metadata(&self.path).map_err(|e| e.to_string())?.len();
        Ok(OutputFile {
            name: self.name.to_string(),
            path: self.path.file_name().unwrap().to_string_lossy().into_owned(),
            rows: self.rows,
            bytes,
            sha256: crate::manifest::sha256_file(&self.path).map_err(|e| e.to_string())?,
        })
    }
}

// ------------------------------------------------------------------------------------------------ tables

struct ArrivalCols {
    arrival: UInt64Builder,
    t: Int64Builder,
    src: UInt32Builder,
    kind: Dict,
    id: UInt64Builder,
    owner: UInt32Builder,
    side: Dict,
    ord_type: Dict,
    price: Int64Builder,
    qty: UInt64Builder,
    display: UInt64Builder,
    tif: Dict,
    post_only: BooleanBuilder,
    non_displayed: BooleanBuilder,
    elo: BooleanBuilder,
    stp: UInt32Builder,
    new_id: UInt64Builder,
    cmd: Dict,
    band_lo: Int64Builder,
    band_hi: Int64Builder,
}

impl ArrivalCols {
    fn new() -> Self {
        ArrivalCols {
            arrival: UInt64Builder::new(),
            t: Int64Builder::new(),
            src: UInt32Builder::new(),
            kind: Dict::new(names::INBOUND),
            id: UInt64Builder::new(),
            owner: UInt32Builder::new(),
            side: Dict::new(names::SIDE),
            ord_type: Dict::new(names::ORD_TYPE),
            price: Int64Builder::new(),
            qty: UInt64Builder::new(),
            display: UInt64Builder::new(),
            tif: Dict::new(names::TIF),
            post_only: BooleanBuilder::new(),
            non_displayed: BooleanBuilder::new(),
            elo: BooleanBuilder::new(),
            stp: UInt32Builder::new(),
            new_id: UInt64Builder::new(),
            cmd: Dict::new(names::SESSION_CMD),
            band_lo: Int64Builder::new(),
            band_hi: Int64Builder::new(),
        }
    }

    fn push(&mut self, arrival: u64, t: TsNs, src: u32, m: &Inbound) {
        self.arrival.append_value(arrival);
        self.t.append_value(t);
        self.src.append_value(src);
        let (mut id, mut owner, mut side, mut ot, mut price, mut qty, mut disp, mut tif) =
            (None, None, None, None, None, None, None, None);
        let (mut po, mut nd, mut elo, mut stp, mut new_id, mut cmd, mut lo, mut hi) =
            (None, None, None, None, None, None, None, None);
        let kind = match m {
            Inbound::New(o) => {
                id = Some(o.id);
                owner = Some(o.owner);
                side = Some(names::side(o.side));
                ot = Some(names::ord_type(o.ord_type));
                price = o.price;
                qty = Some(o.qty);
                disp = o.display;
                tif = Some(names::tif(o.tif));
                po = Some(o.post_only);
                nd = Some(o.non_displayed);
                elo = Some(o.elo);
                stp = o.stp;
                "New"
            }
            Inbound::Cancel { owner: w, id: i } => {
                id = Some(*i);
                owner = Some(*w);
                "Cancel"
            }
            Inbound::ModifyQtyDown { owner: w, id: i, qty: q } => {
                id = Some(*i);
                owner = Some(*w);
                qty = Some(*q);
                "ModifyQtyDown"
            }
            Inbound::Replace { owner: w, id: i, new_id: n, price: p, qty: q } => {
                id = Some(*i);
                owner = Some(*w);
                new_id = Some(*n);
                price = Some(*p);
                qty = Some(*q);
                "Replace"
            }
            Inbound::MassCancel { owner: w, side: s } => {
                owner = Some(*w);
                side = s.map(names::side);
                "MassCancel"
            }
            Inbound::Session { cmd: c } => {
                cmd = Some(names::session_cmd(*c));
                "Session"
            }
            Inbound::SetBand { lo: l, hi: h } => {
                lo = *l;
                hi = *h;
                "SetBand"
            }
        };
        self.kind.push(Some(kind));
        self.id.append_option(id);
        self.owner.append_option(owner);
        self.side.push(side);
        self.ord_type.push(ot);
        self.price.append_option(price);
        self.qty.append_option(qty);
        self.display.append_option(disp);
        self.tif.push(tif);
        self.post_only.append_option(po);
        self.non_displayed.append_option(nd);
        self.elo.append_option(elo);
        self.stp.append_option(stp);
        self.new_id.append_option(new_id);
        self.cmd.push(cmd);
        self.band_lo.append_option(lo);
        self.band_hi.append_option(hi);
    }
}

impl ArrivalCols {
    /// A real replayed message: type `Replay…`, with id, side, price and quantity.
    fn push_replay(&mut self, arrival: u64, t: TsNs, src: u32, m: &ReplayMsg) {
        let (kind, id, side, price, qty) = match *m {
            ReplayMsg::Add { id, side, price, qty } => ("ReplayAdd", Some(id), Some(side), Some(price), Some(qty)),
            ReplayMsg::Reduce { id, side, price, qty } => {
                ("ReplayReduce", Some(id), Some(side), Some(price), Some(qty))
            }
            ReplayMsg::Delete { id, side, price, qty } => {
                ("ReplayDelete", Some(id), Some(side), Some(price), Some(qty))
            }
            ReplayMsg::Execute { id, side, price, qty } => {
                ("ReplayExecute", Some(id), Some(side), Some(price), Some(qty))
            }
            ReplayMsg::HiddenTrade { side, price, qty } => ("ReplayHidden", None, Some(side), Some(price), Some(qty)),
            ReplayMsg::Nop => ("ReplayNop", None, None, None, None),
        };
        self.arrival.append_value(arrival);
        self.t.append_value(t);
        self.src.append_value(src);
        self.kind.push(Some(kind));
        self.id.append_option(id);
        self.owner.append_null();
        self.side.push(side.map(names::side));
        self.ord_type.push(None);
        self.price.append_option(price);
        self.qty.append_option(qty);
        self.display.append_null();
        self.tif.push(None);
        self.post_only.append_null();
        self.non_displayed.append_null();
        self.elo.append_null();
        self.stp.append_null();
        self.new_id.append_null();
        self.cmd.push(None);
        self.band_lo.append_null();
        self.band_hi.append_null();
    }
}

impl Cols for ArrivalCols {
    fn schema() -> Schema {
        use DataType::*;
        Schema::new(vec![
            f("arrival", UInt64, false),
            f("t", Int64, false),
            f("src", UInt32, false),
            f("type", dict_type(), false),
            f("id", UInt64, true),
            f("owner", UInt32, true),
            f("side", dict_type(), true),
            f("ord_type", dict_type(), true),
            f("price", Int64, true),
            f("qty", UInt64, true),
            f("display", UInt64, true),
            f("tif", dict_type(), true),
            f("post_only", Boolean, true),
            f("non_displayed", Boolean, true),
            f("elo", Boolean, true),
            f("stp", UInt32, true),
            f("new_id", UInt64, true),
            f("cmd", dict_type(), true),
            f("band_lo", Int64, true),
            f("band_hi", Int64, true),
        ])
    }
    fn len(&self) -> usize {
        arrow_array::builder::ArrayBuilder::len(&self.arrival)
    }
    fn arrays(&mut self) -> Vec<ArrayRef> {
        vec![
            fin(&mut self.arrival),
            fin(&mut self.t),
            fin(&mut self.src),
            self.kind.finish(),
            fin(&mut self.id),
            fin(&mut self.owner),
            self.side.finish(),
            self.ord_type.finish(),
            fin(&mut self.price),
            fin(&mut self.qty),
            fin(&mut self.display),
            self.tif.finish(),
            fin(&mut self.post_only),
            fin(&mut self.non_displayed),
            fin(&mut self.elo),
            fin(&mut self.stp),
            fin(&mut self.new_id),
            self.cmd.finish(),
            fin(&mut self.band_lo),
            fin(&mut self.band_hi),
        ]
    }
}

struct EventCols {
    arrival: UInt64Builder,
    ts: Int64Builder,
    seq: UInt64Builder,
    kind: Dict,
    id: UInt64Builder,
    owner: UInt32Builder,
    side: Dict,
    price: Int64Builder,
    qty: UInt64Builder,
    leaves: UInt64Builder,
    trade: UInt64Builder,
    liq: Dict,
    reason: Dict,
    new_id: UInt64Builder,
    state: Dict,
}

impl EventCols {
    fn new() -> Self {
        EventCols {
            arrival: UInt64Builder::new(),
            ts: Int64Builder::new(),
            seq: UInt64Builder::new(),
            kind: Dict::new(names::EVENT),
            id: UInt64Builder::new(),
            owner: UInt32Builder::new(),
            side: Dict::new(names::SIDE),
            price: Int64Builder::new(),
            qty: UInt64Builder::new(),
            leaves: UInt64Builder::new(),
            trade: UInt64Builder::new(),
            liq: Dict::new(names::LIQ),
            reason: Dict::new(names::REASON),
            new_id: UInt64Builder::new(),
            state: Dict::new(names::SESSION_STATE),
        }
    }

    fn push(&mut self, arrival: u64, e: &Envelope) {
        self.arrival.append_value(arrival);
        self.ts.append_value(e.ts);
        self.seq.append_value(e.seq);
        let (mut id, mut owner, mut side, mut price, mut qty, mut leaves, mut trade) =
            (None, None, None, None, None, None, None);
        let (mut liq, mut reason, mut new_id, mut state) = (None, None, None, None);
        let kind = match e.ev {
            Event::Ack { id: i, owner: o } => {
                (id, owner) = (Some(i), Some(o));
                "Ack"
            }
            Event::Reject { id: i, owner: o, reason: r } => {
                (id, owner, reason) = (Some(i), Some(o), Some(names::reject(r)));
                "Reject"
            }
            Event::Fill { id: i, owner: o, trade: t, price: p, qty: q, leaves: l, liq: lq } => {
                (id, owner, trade, price, qty, leaves) = (Some(i), Some(o), Some(t), Some(p), Some(q), Some(l));
                liq = Some(names::liq(lq));
                "Fill"
            }
            Event::CancelAck { id: i, owner: o, qty: q } => {
                (id, owner, qty) = (Some(i), Some(o), Some(q));
                "CancelAck"
            }
            Event::CancelReject { id: i, owner: o, reason: r } => {
                (id, owner, reason) = (Some(i), Some(o), Some(names::cancel_reject(r)));
                "CancelReject"
            }
            Event::ReplaceAck { id: i, new_id: n, owner: o } => {
                (id, owner, new_id) = (Some(i), Some(o), Some(n));
                "ReplaceAck"
            }
            Event::Expired { id: i, owner: o, qty: q, reason: r } => {
                (id, owner, qty, reason) = (Some(i), Some(o), Some(q), Some(names::expire(r)));
                "Expired"
            }
            Event::MdAdd { id: i, side: s, price: p, qty: q } => {
                (id, side, price, qty) = (Some(i), Some(names::side(s)), Some(p), Some(q));
                "MdAdd"
            }
            Event::MdExecute { id: i, side: s, price: p, qty: q, trade: t } => {
                (id, side, price, qty, trade) = (Some(i), Some(names::side(s)), Some(p), Some(q), Some(t));
                "MdExecute"
            }
            Event::MdReduce { id: i, side: s, price: p, qty: q } => {
                (id, side, price, qty) = (Some(i), Some(names::side(s)), Some(p), Some(q));
                "MdReduce"
            }
            Event::MdDelete { id: i, side: s, price: p } => {
                (id, side, price) = (Some(i), Some(names::side(s)), Some(p));
                "MdDelete"
            }
            Event::MdHiddenTrade { side: s, price: p, qty: q, trade: t } => {
                (side, price, qty, trade) = (Some(names::side(s)), Some(p), Some(q), Some(t));
                "MdHiddenTrade"
            }
            Event::MdSession { state: s } => {
                state = Some(names::session_state(s));
                "MdSession"
            }
        };
        self.kind.push(Some(kind));
        self.id.append_option(id);
        self.owner.append_option(owner);
        self.side.push(side);
        self.price.append_option(price);
        self.qty.append_option(qty);
        self.leaves.append_option(leaves);
        self.trade.append_option(trade);
        self.liq.push(liq);
        self.reason.push(reason);
        self.new_id.append_option(new_id);
        self.state.push(state);
    }
}

impl Cols for EventCols {
    fn schema() -> Schema {
        use DataType::*;
        Schema::new(vec![
            f("arrival", UInt64, false),
            f("ts", Int64, false),
            f("seq", UInt64, false),
            f("kind", dict_type(), false),
            f("id", UInt64, true),
            f("owner", UInt32, true),
            f("side", dict_type(), true),
            f("price", Int64, true),
            f("qty", UInt64, true),
            f("leaves", UInt64, true),
            f("trade", UInt64, true),
            f("liq", dict_type(), true),
            f("reason", dict_type(), true),
            f("new_id", UInt64, true),
            f("state", dict_type(), true),
        ])
    }
    fn len(&self) -> usize {
        arrow_array::builder::ArrayBuilder::len(&self.arrival)
    }
    fn arrays(&mut self) -> Vec<ArrayRef> {
        vec![
            fin(&mut self.arrival),
            fin(&mut self.ts),
            fin(&mut self.seq),
            self.kind.finish(),
            fin(&mut self.id),
            fin(&mut self.owner),
            self.side.finish(),
            fin(&mut self.price),
            fin(&mut self.qty),
            fin(&mut self.leaves),
            fin(&mut self.trade),
            self.liq.finish(),
            self.reason.finish(),
            fin(&mut self.new_id),
            self.state.finish(),
        ]
    }
}

struct BatchCols {
    batch_id: UInt64Builder,
    ts: Int64Builder,
    arrival: UInt64Builder,
    n_mbo: UInt32Builder,
}

impl Cols for BatchCols {
    fn schema() -> Schema {
        use DataType::*;
        Schema::new(vec![
            f("batch_id", UInt64, false),
            f("ts", Int64, false),
            f("arrival", UInt64, false),
            f("n_mbo", UInt32, false),
        ])
    }
    fn len(&self) -> usize {
        arrow_array::builder::ArrayBuilder::len(&self.batch_id)
    }
    fn arrays(&mut self) -> Vec<ArrayRef> {
        vec![fin(&mut self.batch_id), fin(&mut self.ts), fin(&mut self.arrival), fin(&mut self.n_mbo)]
    }
}

struct DeliveryCols {
    owner: UInt32Builder,
    t: Int64Builder,
    engine_ts: Int64Builder,
    kind: Dict,
    batch_id: UInt64Builder,
    n_msgs: UInt32Builder,
}

impl Cols for DeliveryCols {
    fn schema() -> Schema {
        use DataType::*;
        Schema::new(vec![
            f("owner", UInt32, false),
            f("t", Int64, false),
            f("engine_ts", Int64, false),
            f("kind", dict_type(), false),
            f("batch_id", UInt64, true),
            f("n_msgs", UInt32, false),
        ])
    }
    fn len(&self) -> usize {
        arrow_array::builder::ArrayBuilder::len(&self.owner)
    }
    fn arrays(&mut self) -> Vec<ArrayRef> {
        vec![
            fin(&mut self.owner),
            fin(&mut self.t),
            fin(&mut self.engine_ts),
            self.kind.finish(),
            fin(&mut self.batch_id),
            fin(&mut self.n_msgs),
        ]
    }
}

struct ActionCols {
    owner: UInt32Builder,
    t_local: Int64Builder,
    t_sent: Int64Builder,
    t_arrive: Int64Builder,
    kind: Dict,
    cl: UInt64Builder,
    new_cl: UInt64Builder,
    side: Dict,
    ord_type: Dict,
    price: Int64Builder,
    qty: UInt64Builder,
    display: UInt64Builder,
    tif: Dict,
    post_only: BooleanBuilder,
    non_displayed: BooleanBuilder,
    stp: BooleanBuilder,
}

impl ActionCols {
    fn push(&mut self, owner: OwnerId, t_local: TsNs, t_sent: TsNs, t_arrive: TsNs, a: &Action) {
        self.owner.append_value(owner);
        self.t_local.append_value(t_local);
        self.t_sent.append_value(t_sent);
        self.t_arrive.append_value(t_arrive);
        let (mut cl, mut new_cl, mut side, mut ot, mut price, mut qty, mut disp) =
            (None, None, None, None, None, None, None);
        let (mut tif, mut po, mut nd, mut stp) = (None, None, None, None);
        let kind = match a {
            Action::New { cl: c, spec } => {
                cl = Some(*c);
                side = Some(names::side(spec.side));
                ot = Some(names::ord_type(spec.ord_type));
                price = spec.price;
                qty = Some(spec.qty);
                disp = spec.display;
                tif = Some(names::tif(spec.tif));
                (po, nd, stp) = (Some(spec.post_only), Some(spec.non_displayed), Some(spec.stp));
                "New"
            }
            Action::Cancel { cl: c } => {
                cl = Some(*c);
                "Cancel"
            }
            Action::ModifyQtyDown { cl: c, qty: q } => {
                (cl, qty) = (Some(*c), Some(*q));
                "ModifyQtyDown"
            }
            Action::Replace { cl: c, new_cl: n, price: p, qty: q } => {
                (cl, new_cl, price, qty) = (Some(*c), Some(*n), Some(*p), Some(*q));
                "Replace"
            }
            Action::MassCancel { side: s } => {
                side = s.map(names::side);
                "MassCancel"
            }
        };
        self.kind.push(Some(kind));
        self.cl.append_option(cl);
        self.new_cl.append_option(new_cl);
        self.side.push(side);
        self.ord_type.push(ot);
        self.price.append_option(price);
        self.qty.append_option(qty);
        self.display.append_option(disp);
        self.tif.push(tif);
        self.post_only.append_option(po);
        self.non_displayed.append_option(nd);
        self.stp.append_option(stp);
    }
}

impl Cols for ActionCols {
    fn schema() -> Schema {
        use DataType::*;
        Schema::new(vec![
            f("owner", UInt32, false),
            f("t_local", Int64, false),
            f("t_sent", Int64, false),
            f("t_arrive", Int64, false),
            f("kind", dict_type(), false),
            f("cl", UInt64, true),
            f("new_cl", UInt64, true),
            f("side", dict_type(), true),
            f("ord_type", dict_type(), true),
            f("price", Int64, true),
            f("qty", UInt64, true),
            f("display", UInt64, true),
            f("tif", dict_type(), true),
            f("post_only", Boolean, true),
            f("non_displayed", Boolean, true),
            f("stp", Boolean, true),
        ])
    }
    fn len(&self) -> usize {
        arrow_array::builder::ArrayBuilder::len(&self.owner)
    }
    fn arrays(&mut self) -> Vec<ArrayRef> {
        vec![
            fin(&mut self.owner),
            fin(&mut self.t_local),
            fin(&mut self.t_sent),
            fin(&mut self.t_arrive),
            self.kind.finish(),
            fin(&mut self.cl),
            fin(&mut self.new_cl),
            self.side.finish(),
            self.ord_type.finish(),
            fin(&mut self.price),
            fin(&mut self.qty),
            fin(&mut self.display),
            self.tif.finish(),
            fin(&mut self.post_only),
            fin(&mut self.non_displayed),
            fin(&mut self.stp),
        ]
    }
}

struct ReportCols {
    owner: UInt32Builder,
    t: Int64Builder,
    engine_ts: Int64Builder,
    seq: UInt64Builder,
    kind: Dict,
    cl: UInt64Builder,
    id: UInt64Builder,
    new_cl: UInt64Builder,
    new_id: UInt64Builder,
    trade: UInt64Builder,
    price: Int64Builder,
    qty: UInt64Builder,
    leaves: UInt64Builder,
    liq: Dict,
    reason: Dict,
}

fn report_cl(r: &Report) -> u64 {
    match r {
        Report::Ack { cl, .. }
        | Report::Reject { cl, .. }
        | Report::Fill { cl, .. }
        | Report::CancelAck { cl, .. }
        | Report::CancelReject { cl, .. }
        | Report::ReplaceAck { cl, .. }
        | Report::Expired { cl, .. }
        | Report::RiskReject { cl, .. } => *cl,
    }
}

impl ReportCols {
    fn push(&mut self, owner: OwnerId, t: TsNs, r: &ExecReport) {
        self.owner.append_value(owner);
        self.t.append_value(t);
        self.engine_ts.append_value(r.engine_ts);
        self.seq.append_value(r.seq);
        let (mut id, mut new_cl, mut new_id, mut trade, mut price, mut qty, mut leaves) =
            (None, None, None, None, None, None, None);
        let (mut liq, mut reason) = (None, None);
        let kind = match &r.r {
            Report::Ack { id: i, .. } => {
                id = Some(*i);
                "Ack"
            }
            Report::Reject { reason: x, .. } => {
                reason = Some(names::reject(*x));
                "Reject"
            }
            Report::Fill { id: i, trade: tr, price: p, qty: q, leaves: l, liq: lq, .. } => {
                (id, trade, price, qty, leaves) = (Some(*i), Some(*tr), Some(*p), Some(*q), Some(*l));
                liq = Some(names::liq(*lq));
                "Fill"
            }
            Report::CancelAck { id: i, qty: q, .. } => {
                (id, qty) = (Some(*i), Some(*q));
                "CancelAck"
            }
            Report::CancelReject { reason: x, new_cl: n, .. } => {
                (reason, new_cl) = (Some(names::cancel_reject(*x)), *n);
                "CancelReject"
            }
            Report::ReplaceAck { new_cl: n, new_id: ni, .. } => {
                (new_cl, new_id) = (Some(*n), Some(*ni));
                "ReplaceAck"
            }
            Report::Expired { id: i, qty: q, reason: x, .. } => {
                (id, qty, reason) = (Some(*i), Some(*q), Some(names::expire(*x)));
                "Expired"
            }
            Report::RiskReject { rule, .. } => {
                reason = Some(rule.name());
                "RiskReject"
            }
        };
        self.kind.push(Some(kind));
        self.cl.append_value(report_cl(&r.r));
        self.id.append_option(id);
        self.new_cl.append_option(new_cl);
        self.new_id.append_option(new_id);
        self.trade.append_option(trade);
        self.price.append_option(price);
        self.qty.append_option(qty);
        self.leaves.append_option(leaves);
        self.liq.push(liq);
        self.reason.push(reason);
    }
}

impl Cols for ReportCols {
    fn schema() -> Schema {
        use DataType::*;
        Schema::new(vec![
            f("owner", UInt32, false),
            f("t", Int64, false),
            f("engine_ts", Int64, false),
            f("seq", UInt64, false),
            f("kind", dict_type(), false),
            f("cl", UInt64, true),
            f("id", UInt64, true),
            f("new_cl", UInt64, true),
            f("new_id", UInt64, true),
            f("trade", UInt64, true),
            f("price", Int64, true),
            f("qty", UInt64, true),
            f("leaves", UInt64, true),
            f("liq", dict_type(), true),
            f("reason", dict_type(), true),
        ])
    }
    fn len(&self) -> usize {
        arrow_array::builder::ArrayBuilder::len(&self.owner)
    }
    fn arrays(&mut self) -> Vec<ArrayRef> {
        vec![
            fin(&mut self.owner),
            fin(&mut self.t),
            fin(&mut self.engine_ts),
            fin(&mut self.seq),
            self.kind.finish(),
            fin(&mut self.cl),
            fin(&mut self.id),
            fin(&mut self.new_cl),
            fin(&mut self.new_id),
            fin(&mut self.trade),
            fin(&mut self.price),
            fin(&mut self.qty),
            fin(&mut self.leaves),
            self.liq.finish(),
            self.reason.finish(),
        ]
    }
}

// ------------------------------------------------------------------------------------------------ recorder

/// Writes the event log of one run into `dir` (see the module documentation for the tables).
pub struct ArrowRecorder {
    dir: PathBuf,
    opts: IoOptions,
    arrivals: Table<ArrivalCols>,
    events: Table<EventCols>,
    batches: Table<BatchCols>,
    deliveries: Table<DeliveryCols>,
    actions: Table<ActionCols>,
    reports: Table<ReportCols>,
    n_arrivals: u64,
    err: Option<String>,
    closed: Option<Vec<OutputFile>>,
}

impl ArrowRecorder {
    /// Create the log files in `dir`, which must not exist or must be empty (runs are never overwritten).
    pub fn create(dir: &Path, opts: IoOptions) -> Result<Self, String> {
        if dir.exists() {
            let mut rd = std::fs::read_dir(dir).map_err(|e| format!("{}: {e}", dir.display()))?;
            if rd.next().is_some() {
                return Err(format!("{} is not empty; refusing to overwrite a run", dir.display()));
            }
        } else {
            std::fs::create_dir_all(dir).map_err(|e| format!("{}: {e}", dir.display()))?;
        }
        assert!(opts.batch_rows > 0);
        Ok(ArrowRecorder {
            dir: dir.to_path_buf(),
            opts,
            arrivals: Table::create(dir, "arrivals", ArrivalCols::new(), &opts)?,
            events: Table::create(dir, "events", EventCols::new(), &opts)?,
            batches: Table::create(
                dir,
                "batches",
                BatchCols {
                    batch_id: UInt64Builder::new(),
                    ts: Int64Builder::new(),
                    arrival: UInt64Builder::new(),
                    n_mbo: UInt32Builder::new(),
                },
                &opts,
            )?,
            deliveries: Table::create(
                dir,
                "deliveries",
                DeliveryCols {
                    owner: UInt32Builder::new(),
                    t: Int64Builder::new(),
                    engine_ts: Int64Builder::new(),
                    kind: Dict::new(names::DELIVERY),
                    batch_id: UInt64Builder::new(),
                    n_msgs: UInt32Builder::new(),
                },
                &opts,
            )?,
            actions: Table::create(
                dir,
                "actions",
                ActionCols {
                    owner: UInt32Builder::new(),
                    t_local: Int64Builder::new(),
                    t_sent: Int64Builder::new(),
                    t_arrive: Int64Builder::new(),
                    kind: Dict::new(names::ACTION),
                    cl: UInt64Builder::new(),
                    new_cl: UInt64Builder::new(),
                    side: Dict::new(names::SIDE),
                    ord_type: Dict::new(names::ORD_TYPE),
                    price: Int64Builder::new(),
                    qty: UInt64Builder::new(),
                    display: UInt64Builder::new(),
                    tif: Dict::new(names::TIF),
                    post_only: BooleanBuilder::new(),
                    non_displayed: BooleanBuilder::new(),
                    stp: BooleanBuilder::new(),
                },
                &opts,
            )?,
            reports: Table::create(
                dir,
                "reports",
                ReportCols {
                    owner: UInt32Builder::new(),
                    t: Int64Builder::new(),
                    engine_ts: Int64Builder::new(),
                    seq: UInt64Builder::new(),
                    kind: Dict::new(names::REPORT),
                    cl: UInt64Builder::new(),
                    id: UInt64Builder::new(),
                    new_cl: UInt64Builder::new(),
                    new_id: UInt64Builder::new(),
                    trade: UInt64Builder::new(),
                    price: Int64Builder::new(),
                    qty: UInt64Builder::new(),
                    leaves: UInt64Builder::new(),
                    liq: Dict::new(names::LIQ),
                    reason: Dict::new(names::REASON),
                },
                &opts,
            )?,
            n_arrivals: 0,
            err: None,
            closed: None,
        })
    }

    pub fn dir(&self) -> &Path {
        &self.dir
    }

    fn check(&mut self, r: Result<(), String>) {
        if let Err(e) = r {
            self.err.get_or_insert(e);
        }
    }

    /// Flush and close every table; returns the files with rows, bytes and SHA-256. Idempotent.
    pub fn finish(&mut self) -> Result<Vec<OutputFile>, String> {
        if let Some(c) = &self.closed {
            return Ok(c.clone());
        }
        if let Some(e) = self.err.take() {
            return Err(e);
        }
        let out = vec![
            self.arrivals.close()?,
            self.events.close()?,
            self.batches.close()?,
            self.deliveries.close()?,
            self.actions.close()?,
            self.reports.close()?,
        ];
        self.closed = Some(out.clone());
        Ok(out)
    }
}

impl Recorder for ArrowRecorder {
    fn arrival(&mut self, t: TsNs, src: u32, msg: &Inbound) {
        if self.err.is_some() || self.closed.is_some() {
            return;
        }
        self.arrivals.cols.push(self.n_arrivals, t, src, msg);
        self.n_arrivals += 1;
        let r = self.arrivals.maybe_flush(self.opts.batch_rows);
        self.check(r);
    }

    fn replay(&mut self, t: TsNs, src: u32, msg: &ReplayMsg) {
        if self.err.is_some() || self.closed.is_some() {
            return;
        }
        self.arrivals.cols.push_replay(self.n_arrivals, t, src, msg);
        self.n_arrivals += 1;
        let r = self.arrivals.maybe_flush(self.opts.batch_rows);
        self.check(r);
    }

    fn engine(&mut self, evs: &[Envelope]) {
        if self.err.is_some() || self.closed.is_some() {
            return;
        }
        let a = self.n_arrivals.wrapping_sub(1);
        for e in evs {
            self.events.cols.push(a, e);
            let r = self.events.maybe_flush(self.opts.batch_rows);
            self.check(r);
        }
    }

    fn md_batch(&mut self, b: &Batch, _book: &PublicBook) {
        if self.err.is_some() || self.closed.is_some() {
            return;
        }
        let c = &mut self.batches.cols;
        c.batch_id.append_value(b.id);
        c.ts.append_value(b.ts);
        c.arrival.append_value(self.n_arrivals.wrapping_sub(1));
        c.n_mbo.append_value(b.mbo.len() as u32);
        let r = self.batches.maybe_flush(self.opts.batch_rows);
        self.check(r);
    }

    fn delivery(&mut self, owner: OwnerId, t: TsNs, engine_ts: TsNs, kind: DeliveryKind, n: usize) {
        if self.err.is_some() || self.closed.is_some() {
            return;
        }
        let (k, b) = names::delivery(&kind);
        let c = &mut self.deliveries.cols;
        c.owner.append_value(owner);
        c.t.append_value(t);
        c.engine_ts.append_value(engine_ts);
        c.kind.push(Some(k));
        c.batch_id.append_option(b);
        c.n_msgs.append_value(n as u32);
        let r = self.deliveries.maybe_flush(self.opts.batch_rows);
        self.check(r);
    }

    fn action(&mut self, owner: OwnerId, t_local: TsNs, t_sent: TsNs, t_arrive: TsNs, a: &Action) {
        if self.err.is_some() || self.closed.is_some() {
            return;
        }
        self.actions.cols.push(owner, t_local, t_sent, t_arrive, a);
        let r = self.actions.maybe_flush(self.opts.batch_rows);
        self.check(r);
    }

    fn reports(&mut self, owner: OwnerId, t: TsNs, reps: &[ExecReport]) {
        if self.err.is_some() || self.closed.is_some() {
            return;
        }
        for rep in reps {
            self.reports.cols.push(owner, t, rep);
            let r = self.reports.maybe_flush(self.opts.batch_rows);
            self.check(r);
        }
    }
}
