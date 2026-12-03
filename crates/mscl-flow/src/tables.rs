//! Arrow IPC files of the flow observer: `<stem>.flow.arrow`, `<stem>.orders.arrow`, `<stem>.grid.arrow` (LZ4, in
//! batches of 65,536 rows), plus `<stem>.flow.json` with the configuration, counts and exposure integrals.
//! Column names follow `observe::FlowRow` / `OrderRow` / `GridRow`; state columns carry the prefix of nothing
//! (bid, ask, qb, qa, db, da, mid_dir, mid_ts).

use crate::observe::{FlowRow, GridRow, ObsSink, OrderRow, SHAPE};
use arrow_array::{
    ArrayRef, BooleanArray, Int32Array, Int64Array, Int8Array, RecordBatch, UInt32Array, UInt64Array, UInt8Array,
};
use arrow_ipc::writer::{FileWriter, IpcWriteOptions};
use arrow_ipc::CompressionType;
use arrow_schema::{DataType, Field, Schema, SchemaRef};
use std::fs::File;
use std::io::BufWriter;
use std::path::{Path, PathBuf};
use std::sync::Arc;

const BATCH: usize = 65_536;

fn writer(path: &Path, schema: &SchemaRef) -> Result<FileWriter<BufWriter<File>>, String> {
    let o =
        IpcWriteOptions::default().try_with_compression(Some(CompressionType::LZ4_FRAME)).map_err(|e| e.to_string())?;
    let f = File::create(path).map_err(|e| format!("{}: {e}", path.display()))?;
    FileWriter::try_new_with_options(BufWriter::new(f), schema, o).map_err(|e| e.to_string())
}

fn schema(cols: &[(&str, DataType, bool)]) -> SchemaRef {
    Arc::new(Schema::new(cols.iter().map(|(n, d, null)| Field::new(*n, d.clone(), *null)).collect::<Vec<_>>()))
}

macro_rules! col {
    ($arr:ident, $rows:expr, $f:expr) => {
        Arc::new($arr::from($rows.iter().map($f).collect::<Vec<_>>())) as ArrayRef
    };
}

pub fn flow_schema() -> SchemaRef {
    use DataType::*;
    schema(&[
        ("ts", Int64, false),
        ("seq", UInt64, false),
        ("kind", UInt8, false),
        ("side", Int8, false),
        ("price", Int64, false),
        ("qty", UInt64, false),
        ("repl", Boolean, false),
        ("after_trade", Boolean, false),
        ("off", Int32, true),
        ("dopp", Int32, true),
        ("ahead", UInt64, true),
        ("n_ahead", UInt32, true),
        ("level", UInt64, true),
        ("n_level", UInt32, true),
        ("age", Int64, true),
        ("n_exec", UInt32, false),
        ("vis_qty", UInt64, false),
        ("hid_qty", UInt64, false),
        ("levels", UInt32, false),
        ("pop", Boolean, false),
        ("drift", Int32, true),
        ("bid", Int64, true),
        ("ask", Int64, true),
        ("qb", UInt64, false),
        ("qa", UInt64, false),
        ("db", UInt64, false),
        ("da", UInt64, false),
        ("mid_dir", Int8, false),
        ("mid_ts", Int64, true),
    ])
}

pub fn flow_batch(r: &[FlowRow]) -> RecordBatch {
    let cols: Vec<ArrayRef> = vec![
        col!(Int64Array, r, |x| x.ts),
        col!(UInt64Array, r, |x| x.seq),
        col!(UInt8Array, r, |x| x.kind),
        col!(Int8Array, r, |x| x.side),
        col!(Int64Array, r, |x| x.price),
        col!(UInt64Array, r, |x| x.qty),
        col!(BooleanArray, r, |x| x.repl),
        col!(BooleanArray, r, |x| x.after_trade),
        col!(Int32Array, r, |x| x.off),
        col!(Int32Array, r, |x| x.dopp),
        col!(UInt64Array, r, |x| x.ahead),
        col!(UInt32Array, r, |x| x.n_ahead),
        col!(UInt64Array, r, |x| x.level),
        col!(UInt32Array, r, |x| x.n_level),
        col!(Int64Array, r, |x| x.age),
        col!(UInt32Array, r, |x| x.n_exec),
        col!(UInt64Array, r, |x| x.vis_qty),
        col!(UInt64Array, r, |x| x.hid_qty),
        col!(UInt32Array, r, |x| x.levels),
        col!(BooleanArray, r, |x| x.pop),
        col!(Int32Array, r, |x| x.drift),
        col!(Int64Array, r, |x| x.st.bid),
        col!(Int64Array, r, |x| x.st.ask),
        col!(UInt64Array, r, |x| x.st.qb),
        col!(UInt64Array, r, |x| x.st.qa),
        col!(UInt64Array, r, |x| x.st.db),
        col!(UInt64Array, r, |x| x.st.da),
        col!(Int8Array, r, |x| x.st.mid_dir),
        col!(Int64Array, r, |x| x.st.mid_ts),
    ];
    RecordBatch::try_new(flow_schema(), cols).expect("flow batch")
}

pub fn orders_schema() -> SchemaRef {
    use DataType::*;
    schema(&[
        ("birth", Int64, true),
        ("end_ts", Int64, false),
        ("end", UInt8, false),
        ("side", Int8, false),
        ("price", Int64, false),
        ("qty", UInt64, false),
        ("exec_qty", UInt64, false),
        ("red_qty", UInt64, false),
        ("off", Int32, true),
        ("dopp", Int32, true),
        ("spread", Int32, true),
        ("q_same", UInt64, false),
        ("repl_born", Boolean, false),
        ("after_trade", Boolean, false),
        ("pop", Boolean, false),
        ("ref_best", Int64, true),
        ("drift_end", Int32, true),
    ])
}

pub fn orders_batch(r: &[OrderRow]) -> RecordBatch {
    let cols: Vec<ArrayRef> = vec![
        col!(Int64Array, r, |x| x.birth),
        col!(Int64Array, r, |x| x.end_ts),
        col!(UInt8Array, r, |x| x.end),
        col!(Int8Array, r, |x| x.side),
        col!(Int64Array, r, |x| x.price),
        col!(UInt64Array, r, |x| x.qty),
        col!(UInt64Array, r, |x| x.exec_qty),
        col!(UInt64Array, r, |x| x.red_qty),
        col!(Int32Array, r, |x| x.off),
        col!(Int32Array, r, |x| x.dopp),
        col!(Int32Array, r, |x| x.spread),
        col!(UInt64Array, r, |x| x.q_same),
        col!(BooleanArray, r, |x| x.repl_born),
        col!(BooleanArray, r, |x| x.after_trade),
        col!(BooleanArray, r, |x| x.pop),
        col!(Int64Array, r, |x| x.ref_best),
        col!(Int32Array, r, |x| x.drift_end),
    ];
    RecordBatch::try_new(orders_schema(), cols).expect("orders batch")
}

pub fn grid_schema() -> SchemaRef {
    use DataType::*;
    let mut c: Vec<(String, DataType, bool)> =
        vec![("ts".into(), Int64, false), ("bid".into(), Int64, true), ("ask".into(), Int64, true)];
    for s in ["vb", "va"] {
        for d in 0..SHAPE {
            c.push((format!("{s}{d}"), UInt64, false));
        }
    }
    Arc::new(Schema::new(c.into_iter().map(|(n, d, null)| Field::new(n, d, null)).collect::<Vec<_>>()))
}

pub fn grid_batch(r: &[GridRow]) -> RecordBatch {
    let mut cols: Vec<ArrayRef> =
        vec![col!(Int64Array, r, |x| x.ts), col!(Int64Array, r, |x| x.bid), col!(Int64Array, r, |x| x.ask)];
    for d in 0..SHAPE {
        cols.push(col!(UInt64Array, r, |x| x.vb[d]));
    }
    for d in 0..SHAPE {
        cols.push(col!(UInt64Array, r, |x| x.va[d]));
    }
    RecordBatch::try_new(grid_schema(), cols).expect("grid batch")
}

/// Writes the three tables in batches. Call `finish` to close the files.
pub struct ArrowSink {
    pub stem: PathBuf,
    flow: (Vec<FlowRow>, FileWriter<BufWriter<File>>),
    orders: (Vec<OrderRow>, FileWriter<BufWriter<File>>),
    grid: (Vec<GridRow>, FileWriter<BufWriter<File>>),
    pub error: Option<String>,
}

impl ArrowSink {
    /// `stem`: path prefix, e.g. `out/AAPL` → `out/AAPL.flow.arrow`, ….
    pub fn create(stem: &Path) -> Result<Self, String> {
        if let Some(d) = stem.parent() {
            std::fs::create_dir_all(d).map_err(|e| e.to_string())?;
        }
        let p = |s: &str| PathBuf::from(format!("{}.{s}.arrow", stem.display()));
        Ok(ArrowSink {
            stem: stem.to_path_buf(),
            flow: (Vec::with_capacity(BATCH), writer(&p("flow"), &flow_schema())?),
            orders: (Vec::with_capacity(BATCH), writer(&p("orders"), &orders_schema())?),
            grid: (Vec::with_capacity(BATCH), writer(&p("grid"), &grid_schema())?),
            error: None,
        })
    }

    fn flush(&mut self) {
        let mut err = Vec::new();
        if !self.flow.0.is_empty() {
            err.push(self.flow.1.write(&flow_batch(&self.flow.0)));
            self.flow.0.clear();
        }
        if !self.orders.0.is_empty() {
            err.push(self.orders.1.write(&orders_batch(&self.orders.0)));
            self.orders.0.clear();
        }
        if !self.grid.0.is_empty() {
            err.push(self.grid.1.write(&grid_batch(&self.grid.0)));
            self.grid.0.clear();
        }
        for e in err {
            if let Err(e) = e {
                self.error.get_or_insert(e.to_string());
            }
        }
    }

    pub fn finish(mut self) -> Result<(), String> {
        self.flush();
        for r in [self.flow.1.finish(), self.orders.1.finish(), self.grid.1.finish()] {
            r.map_err(|e| e.to_string())?;
        }
        match self.error {
            Some(e) => Err(e),
            None => Ok(()),
        }
    }
}

impl ObsSink for ArrowSink {
    fn flow(&mut self, r: &FlowRow) {
        self.flow.0.push(r.clone());
        if self.flow.0.len() >= BATCH {
            if let Err(e) = self.flow.1.write(&flow_batch(&self.flow.0)) {
                self.error.get_or_insert(e.to_string());
            }
            self.flow.0.clear();
        }
    }
    fn order(&mut self, r: &OrderRow) {
        self.orders.0.push(r.clone());
        if self.orders.0.len() >= BATCH {
            if let Err(e) = self.orders.1.write(&orders_batch(&self.orders.0)) {
                self.error.get_or_insert(e.to_string());
            }
            self.orders.0.clear();
        }
    }
    fn grid(&mut self, r: &GridRow) {
        self.grid.0.push(r.clone());
        if self.grid.0.len() >= BATCH {
            if let Err(e) = self.grid.1.write(&grid_batch(&self.grid.0)) {
                self.error.get_or_insert(e.to_string());
            }
            self.grid.0.clear();
        }
    }
}

/// Write `<stem>.flow.json`: configuration, counts, exposure and anything else the caller adds.
pub fn write_summary(stem: &Path, v: &serde_json::Value) -> Result<(), String> {
    let p = PathBuf::from(format!("{}.flow.json", stem.display()));
    std::fs::write(&p, serde_json::to_string_pretty(v).unwrap() + "\n").map_err(|e| e.to_string())
}
