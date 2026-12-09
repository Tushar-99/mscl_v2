//! Reading event logs back into the kernel's types, and verifying a log against the engine.

use arrow_array::cast::AsArray;
use arrow_array::types::{Int64Type, Int8Type, UInt32Type, UInt64Type};
use arrow_array::{Array, RecordBatch, StringArray};
use arrow_ipc::reader::FileReader;
use mscl_core::*;
use mscl_engine::{Engine, ReplayMsg};
use mscl_kernel::{Action, DeliveryKind, ExecReport, OrderSpec, Report};
use mscl_profile::Profile;
use serde::de::DeserializeOwned;
use std::fs::File;
use std::io::BufReader;
use std::path::Path;

/// All record batches of `dir/<table>.arrow`.
pub fn read_table(dir: &Path, table: &str) -> Result<Vec<RecordBatch>, String> {
    let p = dir.join(format!("{table}.arrow"));
    let f = File::open(&p).map_err(|e| format!("{}: {e}", p.display()))?;
    let r = FileReader::try_new(BufReader::new(f), None).map_err(|e| format!("{}: {e}", p.display()))?;
    r.collect::<Result<Vec<_>, _>>().map_err(|e| e.to_string())
}

/// Typed access to one record batch by column name.
struct Rows<'a>(&'a RecordBatch);

impl Rows<'_> {
    fn col(&self, n: &str) -> &dyn Array {
        self.0.column_by_name(n).unwrap_or_else(|| panic!("missing column {n}")).as_ref()
    }
    fn u64(&self, n: &str, i: usize) -> Option<u64> {
        let a = self.col(n).as_primitive::<UInt64Type>();
        a.is_valid(i).then(|| a.value(i))
    }
    fn i64(&self, n: &str, i: usize) -> Option<i64> {
        let a = self.col(n).as_primitive::<Int64Type>();
        a.is_valid(i).then(|| a.value(i))
    }
    fn u32(&self, n: &str, i: usize) -> Option<u32> {
        let a = self.col(n).as_primitive::<UInt32Type>();
        a.is_valid(i).then(|| a.value(i))
    }
    fn b(&self, n: &str, i: usize) -> Option<bool> {
        let a = self.col(n).as_boolean();
        a.is_valid(i).then(|| a.value(i))
    }
    fn s(&self, n: &str, i: usize) -> Option<&str> {
        let d = self.col(n).as_dictionary::<Int8Type>();
        if d.is_null(i) {
            return None;
        }
        let v = d.values().as_any().downcast_ref::<StringArray>().expect("string dictionary");
        Some(v.value(d.keys().value(i) as usize))
    }
    fn e<T: DeserializeOwned>(&self, n: &str, i: usize) -> Option<T> {
        self.s(n, i).map(|s| serde_json::from_value(serde_json::Value::String(s.to_string())).expect("enum name"))
    }
}

fn req<T>(x: Option<T>, what: &str) -> T {
    x.unwrap_or_else(|| panic!("missing {what}"))
}

#[derive(Clone, Debug, PartialEq)]
pub struct ArrivalRec {
    pub arrival: u64,
    pub t: TsNs,
    pub src: u32,
    pub msg: Arrived,
}

/// What reached the engine: a participant or kernel message, or a real replayed message (mode M2).
#[derive(Clone, Debug, PartialEq)]
pub enum Arrived {
    Inbound(Inbound),
    Replay(ReplayMsg),
}

pub fn arrivals(dir: &Path) -> Result<Vec<ArrivalRec>, String> {
    let mut out = Vec::new();
    for rb in read_table(dir, "arrivals")? {
        let r = Rows(&rb);
        for i in 0..rb.num_rows() {
            let owner = || req(r.u32("owner", i), "owner");
            let id = || req(r.u64("id", i), "id");
            let side = || req(r.e::<Side>("side", i), "side");
            let px = || req(r.i64("price", i), "price");
            let q = || req(r.u64("qty", i), "qty");
            let msg = match req(r.s("type", i), "type") {
                "ReplayAdd" => Arrived::Replay(ReplayMsg::Add { id: id(), side: side(), price: px(), qty: q() }),
                "ReplayReduce" => Arrived::Replay(ReplayMsg::Reduce { id: id(), side: side(), price: px(), qty: q() }),
                "ReplayDelete" => Arrived::Replay(ReplayMsg::Delete { id: id(), side: side(), price: px(), qty: q() }),
                "ReplayExecute" => {
                    Arrived::Replay(ReplayMsg::Execute { id: id(), side: side(), price: px(), qty: q() })
                }
                "ReplayHidden" => Arrived::Replay(ReplayMsg::HiddenTrade { side: side(), price: px(), qty: q() }),
                "ReplayNop" => Arrived::Replay(ReplayMsg::Nop),
                k => Arrived::Inbound(match k {
                    "New" => Inbound::New(NewOrder {
                        id: id(),
                        owner: owner(),
                        side: req(r.e("side", i), "side"),
                        ord_type: req(r.e("ord_type", i), "ord_type"),
                        price: r.i64("price", i),
                        qty: req(r.u64("qty", i), "qty"),
                        display: r.u64("display", i),
                        tif: req(r.e("tif", i), "tif"),
                        post_only: req(r.b("post_only", i), "post_only"),
                        non_displayed: req(r.b("non_displayed", i), "non_displayed"),
                        elo: req(r.b("elo", i), "elo"),
                        stp: r.u32("stp", i),
                    }),
                    "Cancel" => Inbound::Cancel { owner: owner(), id: id() },
                    "ModifyQtyDown" => {
                        Inbound::ModifyQtyDown { owner: owner(), id: id(), qty: req(r.u64("qty", i), "qty") }
                    }
                    "Replace" => Inbound::Replace {
                        owner: owner(),
                        id: id(),
                        new_id: req(r.u64("new_id", i), "new_id"),
                        price: req(r.i64("price", i), "price"),
                        qty: req(r.u64("qty", i), "qty"),
                    },
                    "MassCancel" => Inbound::MassCancel { owner: owner(), side: r.e("side", i) },
                    "Session" => Inbound::Session { cmd: req(r.e("cmd", i), "cmd") },
                    "SetBand" => Inbound::SetBand { lo: r.i64("band_lo", i), hi: r.i64("band_hi", i) },
                    k => return Err(format!("unknown arrival type {k}")),
                }),
            };
            out.push(ArrivalRec {
                arrival: req(r.u64("arrival", i), "arrival"),
                t: req(r.i64("t", i), "t"),
                src: req(r.u32("src", i), "src"),
                msg,
            });
        }
    }
    Ok(out)
}

/// (arrival index, envelope) for every engine event.
pub fn events(dir: &Path) -> Result<Vec<(u64, Envelope)>, String> {
    let mut out = Vec::new();
    for rb in read_table(dir, "events")? {
        let r = Rows(&rb);
        for i in 0..rb.num_rows() {
            let id = || req(r.u64("id", i), "id");
            let owner = || req(r.u32("owner", i), "owner");
            let side = || req(r.e::<Side>("side", i), "side");
            let price = || req(r.i64("price", i), "price");
            let qty = || req(r.u64("qty", i), "qty");
            let trade = || req(r.u64("trade", i), "trade");
            let ev = match req(r.s("kind", i), "kind") {
                "Ack" => Event::Ack { id: id(), owner: owner() },
                "Reject" => Event::Reject { id: id(), owner: owner(), reason: req(r.e("reason", i), "reason") },
                "Fill" => Event::Fill {
                    id: id(),
                    owner: owner(),
                    trade: trade(),
                    price: price(),
                    qty: qty(),
                    leaves: req(r.u64("leaves", i), "leaves"),
                    liq: req(r.e("liq", i), "liq"),
                },
                "CancelAck" => Event::CancelAck { id: id(), owner: owner(), qty: qty() },
                "CancelReject" => {
                    Event::CancelReject { id: id(), owner: owner(), reason: req(r.e("reason", i), "reason") }
                }
                "ReplaceAck" => {
                    Event::ReplaceAck { id: id(), new_id: req(r.u64("new_id", i), "new_id"), owner: owner() }
                }
                "Expired" => {
                    Event::Expired { id: id(), owner: owner(), qty: qty(), reason: req(r.e("reason", i), "reason") }
                }
                "MdAdd" => Event::MdAdd { id: id(), side: side(), price: price(), qty: qty() },
                "MdExecute" => Event::MdExecute { id: id(), side: side(), price: price(), qty: qty(), trade: trade() },
                "MdReduce" => Event::MdReduce { id: id(), side: side(), price: price(), qty: qty() },
                "MdDelete" => Event::MdDelete { id: id(), side: side(), price: price() },
                "MdHiddenTrade" => Event::MdHiddenTrade { side: side(), price: price(), qty: qty(), trade: trade() },
                "MdSession" => Event::MdSession { state: req(r.e("state", i), "state") },
                k => return Err(format!("unknown event kind {k}")),
            };
            let env = Envelope { ts: req(r.i64("ts", i), "ts"), seq: req(r.u64("seq", i), "seq"), ev };
            out.push((req(r.u64("arrival", i), "arrival"), env));
        }
    }
    Ok(out)
}

/// (batch_id, ts, arrival, n_mbo) per published feed packet.
pub fn batches(dir: &Path) -> Result<Vec<(u64, TsNs, u64, u32)>, String> {
    let mut out = Vec::new();
    for rb in read_table(dir, "batches")? {
        let r = Rows(&rb);
        for i in 0..rb.num_rows() {
            out.push((
                req(r.u64("batch_id", i), "batch_id"),
                req(r.i64("ts", i), "ts"),
                req(r.u64("arrival", i), "arrival"),
                req(r.u32("n_mbo", i), "n_mbo"),
            ));
        }
    }
    Ok(out)
}

/// (owner, t, engine_ts, kind, n_msgs) of one delivery.
pub type DeliveryRec = (OwnerId, TsNs, TsNs, DeliveryKind, u32);

/// Every delivery to a strategy.
pub fn deliveries(dir: &Path) -> Result<Vec<DeliveryRec>, String> {
    let mut out = Vec::new();
    for rb in read_table(dir, "deliveries")? {
        let r = Rows(&rb);
        for i in 0..rb.num_rows() {
            let kind = match req(r.s("kind", i), "kind") {
                "Md" => DeliveryKind::Md { batch_id: req(r.u64("batch_id", i), "batch_id") },
                "Snapshot" => DeliveryKind::Snapshot { batch_id: req(r.u64("batch_id", i), "batch_id") },
                "Glimpse" => DeliveryKind::Glimpse { batch_id: req(r.u64("batch_id", i), "batch_id") },
                "Reports" => DeliveryKind::Reports,
                k => return Err(format!("unknown delivery kind {k}")),
            };
            out.push((
                req(r.u32("owner", i), "owner"),
                req(r.i64("t", i), "t"),
                req(r.i64("engine_ts", i), "engine_ts"),
                kind,
                req(r.u32("n_msgs", i), "n_msgs"),
            ));
        }
    }
    Ok(out)
}

#[derive(Clone, Debug, PartialEq)]
pub struct ActionRec {
    pub owner: OwnerId,
    pub t_local: TsNs,
    pub t_sent: TsNs,
    pub t_arrive: TsNs,
    pub action: Action,
}

pub fn actions(dir: &Path) -> Result<Vec<ActionRec>, String> {
    let mut out = Vec::new();
    for rb in read_table(dir, "actions")? {
        let r = Rows(&rb);
        for i in 0..rb.num_rows() {
            let cl = || req(r.u64("cl", i), "cl");
            let action = match req(r.s("kind", i), "kind") {
                "New" => Action::New {
                    cl: cl(),
                    spec: OrderSpec {
                        side: req(r.e("side", i), "side"),
                        ord_type: req(r.e("ord_type", i), "ord_type"),
                        price: r.i64("price", i),
                        qty: req(r.u64("qty", i), "qty"),
                        display: r.u64("display", i),
                        tif: req(r.e("tif", i), "tif"),
                        post_only: req(r.b("post_only", i), "post_only"),
                        non_displayed: req(r.b("non_displayed", i), "non_displayed"),
                        stp: req(r.b("stp", i), "stp"),
                    },
                },
                "Cancel" => Action::Cancel { cl: cl() },
                "ModifyQtyDown" => Action::ModifyQtyDown { cl: cl(), qty: req(r.u64("qty", i), "qty") },
                "Replace" => Action::Replace {
                    cl: cl(),
                    new_cl: req(r.u64("new_cl", i), "new_cl"),
                    price: req(r.i64("price", i), "price"),
                    qty: req(r.u64("qty", i), "qty"),
                },
                "MassCancel" => Action::MassCancel { side: r.e("side", i) },
                k => return Err(format!("unknown action kind {k}")),
            };
            out.push(ActionRec {
                owner: req(r.u32("owner", i), "owner"),
                t_local: req(r.i64("t_local", i), "t_local"),
                t_sent: req(r.i64("t_sent", i), "t_sent"),
                t_arrive: req(r.i64("t_arrive", i), "t_arrive"),
                action,
            });
        }
    }
    Ok(out)
}

/// (owner, delivery time, report) for every execution report a strategy received.
pub fn reports(dir: &Path) -> Result<Vec<(OwnerId, TsNs, ExecReport)>, String> {
    let mut out = Vec::new();
    for rb in read_table(dir, "reports")? {
        let r = Rows(&rb);
        for i in 0..rb.num_rows() {
            let cl = req(r.u64("cl", i), "cl");
            let id = || req(r.u64("id", i), "id");
            let qty = || req(r.u64("qty", i), "qty");
            let rep = match req(r.s("kind", i), "kind") {
                "Ack" => Report::Ack { cl, id: id() },
                "Reject" => Report::Reject { cl, reason: req(r.e("reason", i), "reason") },
                "Fill" => Report::Fill {
                    cl,
                    id: id(),
                    trade: req(r.u64("trade", i), "trade"),
                    price: req(r.i64("price", i), "price"),
                    qty: qty(),
                    leaves: req(r.u64("leaves", i), "leaves"),
                    liq: req(r.e("liq", i), "liq"),
                },
                "CancelAck" => Report::CancelAck { cl, id: id(), qty: qty() },
                "CancelReject" => {
                    Report::CancelReject { cl, reason: req(r.e("reason", i), "reason"), new_cl: r.u64("new_cl", i) }
                }
                "ReplaceAck" => Report::ReplaceAck {
                    cl,
                    new_cl: req(r.u64("new_cl", i), "new_cl"),
                    new_id: req(r.u64("new_id", i), "new_id"),
                },
                "Expired" => Report::Expired { cl, id: id(), qty: qty(), reason: req(r.e("reason", i), "reason") },
                "RiskReject" => Report::RiskReject {
                    cl,
                    rule: req(r.s("reason", i).and_then(mscl_kernel::account::RiskRule::parse), "reason"),
                },
                k => return Err(format!("unknown report kind {k}")),
            };
            let er = ExecReport {
                engine_ts: req(r.i64("engine_ts", i), "engine_ts"),
                seq: req(r.u64("seq", i), "seq"),
                r: rep,
            };
            out.push((req(r.u32("owner", i), "owner"), req(r.i64("t", i), "t"), er));
        }
    }
    Ok(out)
}

/// Result of `verify_log`.
#[derive(Clone, Debug, PartialEq, Eq, serde::Serialize)]
pub struct VerifyReport {
    pub arrivals: u64,
    pub events: u64,
    pub mismatches: u64,
    pub first_mismatch: Option<String>,
}

/// Replay the logged arrivals through a fresh engine built from the manifest's profile and compare its output with
/// the logged events. A complete, uncorrupted log of a run with this engine gives 0 mismatches.
pub fn verify_log(dir: &Path) -> Result<VerifyReport, String> {
    let m = crate::manifest::read_manifest(dir)?;
    let profile: Profile = serde_json::from_value(m["config"]["profile"].clone())
        .map_err(|e| format!("manifest has no usable config.profile: {e}"))?;
    let arr = arrivals(dir)?;
    let evs = events(dir)?;
    let mut eng = Engine::new(profile);
    let (mut k, mut mism, mut first) = (0usize, 0u64, None);
    for (i, a) in arr.iter().enumerate() {
        if a.arrival != i as u64 {
            return Err(format!("arrival index {} at row {i}", a.arrival));
        }
        let out = match &a.msg {
            Arrived::Inbound(m) => eng.process(a.t, m),
            Arrived::Replay(m) => eng.replay_m2(a.t, m),
        };
        for e in out {
            let ok = evs.get(k).is_some_and(|(ai, le)| *ai == a.arrival && le == e);
            if !ok {
                mism += 1;
                first.get_or_insert_with(|| format!("arrival {i}: engine {e:?} vs log {:?}", evs.get(k)));
            }
            k += 1;
        }
    }
    if k != evs.len() {
        mism += (evs.len() as i64 - k as i64).unsigned_abs();
        first.get_or_insert_with(|| format!("log has {} events, replay produced {k}", evs.len()));
    }
    Ok(VerifyReport { arrivals: arr.len() as u64, events: evs.len() as u64, mismatches: mism, first_mismatch: first })
}
