//! Exports: LOBSTER CSV files (message + order book, the LOBSTER / LOB-Bench format) and the trades table (Arrow).

use crate::replay::{Book10, LobsterRow, TradeRow};
use arrow_array::builder::{Int64Builder, StringDictionaryBuilder, UInt32Builder, UInt64Builder};
use arrow_array::types::Int8Type;
use arrow_array::{ArrayRef, RecordBatch, StringArray};
use arrow_ipc::writer::{FileWriter, IpcWriteOptions};
use arrow_ipc::CompressionType;
use arrow_schema::{DataType, Field, Schema};
use std::fs::File;
use std::io::{BufWriter, Write};
use std::path::Path;
use std::sync::Arc;

/// LOBSTER CSV writer: `<SYM>_<date>_34200000_57600000_message_10.csv` and `..._orderbook_10.csv`.
/// Time is written in seconds after midnight with nanosecond precision (9 decimals).
pub struct LobsterCsv {
    msg: BufWriter<File>,
    book: BufWriter<File>,
    pub rows: u64,
}

impl LobsterCsv {
    pub fn create(dir: &Path, sym: &str, date: &str) -> Result<Self, String> {
        std::fs::create_dir_all(dir).map_err(|e| e.to_string())?;
        let stem = format!("{sym}_{date}_34200000_57600000");
        let open = |s: &str| {
            File::create(dir.join(format!("{stem}_{s}_10.csv"))).map(BufWriter::new).map_err(|e| e.to_string())
        };
        Ok(LobsterCsv { msg: open("message")?, book: open("orderbook")?, rows: 0 })
    }

    pub fn write(&mut self, r: &LobsterRow, b: &Book10) -> Result<(), String> {
        let secs = r.ts / 1_000_000_000;
        let frac = r.ts % 1_000_000_000;
        writeln!(self.msg, "{secs}.{frac:09},{},{},{},{},{}", r.typ, r.oid, r.size, r.price, r.dir)
            .map_err(|e| e.to_string())?;
        let line: Vec<String> = b.iter().map(|x| x.to_string()).collect();
        writeln!(self.book, "{}", line.join(",")).map_err(|e| e.to_string())?;
        self.rows += 1;
        Ok(())
    }

    pub fn finish(mut self) -> Result<u64, String> {
        self.msg.flush().map_err(|e| e.to_string())?;
        self.book.flush().map_err(|e| e.to_string())?;
        Ok(self.rows)
    }
}

/// Write the trades table (one row per aggressor group or cross).
pub fn write_trades(path: &Path, t: &[TradeRow]) -> Result<(), String> {
    use DataType::*;
    let dict = DataType::Dictionary(Box::new(Int8), Box::new(Utf8));
    let f = |n: &str, d: DataType, null: bool| Field::new(n, d, null);
    let schema = Arc::new(Schema::new(vec![
        f("group", UInt64, false),
        f("kind", dict.clone(), false),
        f("first_seq", UInt64, false),
        f("last_seq", UInt64, false),
        f("ts", Int64, false),
        f("aggressor", dict, true),
        f("n_execs", UInt32, false),
        f("visible_qty", UInt64, false),
        f("hidden_qty", UInt64, false),
        f("notional", Int64, false),
        f("min_price", Int64, false),
        f("max_price", Int64, false),
        f("n_levels", UInt32, false),
        f("pre_bid", Int64, true),
        f("pre_bid_qty", UInt64, true),
        f("pre_ask", Int64, true),
        f("pre_ask_qty", UInt64, true),
        f("post_bid", Int64, true),
        f("post_bid_qty", UInt64, true),
        f("post_ask", Int64, true),
        f("post_ask_qty", UInt64, true),
    ]));
    let mut kind = StringDictionaryBuilder::<Int8Type>::new_with_dictionary(
        t.len(),
        &StringArray::from(vec!["continuous", "cross"]),
    )
    .map_err(|e| e.to_string())?;
    let mut aggr =
        StringDictionaryBuilder::<Int8Type>::new_with_dictionary(t.len(), &StringArray::from(vec!["B", "S"]))
            .map_err(|e| e.to_string())?;
    let (mut g, mut fs, mut ls, mut n, mut lv) =
        (UInt64Builder::new(), UInt64Builder::new(), UInt64Builder::new(), UInt32Builder::new(), UInt32Builder::new());
    let (mut ts, mut not, mut mn, mut mx) =
        (Int64Builder::new(), Int64Builder::new(), Int64Builder::new(), Int64Builder::new());
    let (mut vq, mut hq) = (UInt64Builder::new(), UInt64Builder::new());
    let mut px: Vec<Int64Builder> = (0..4).map(|_| Int64Builder::new()).collect();
    let mut qx: Vec<UInt64Builder> = (0..4).map(|_| UInt64Builder::new()).collect();
    for r in t {
        g.append_value(r.group);
        kind.append_value(r.kind);
        fs.append_value(r.first_seq);
        ls.append_value(r.last_seq);
        ts.append_value(r.ts);
        match r.aggressor {
            Some(a) => {
                aggr.append_value(a);
            }
            None => aggr.append_null(),
        }
        n.append_value(r.n_execs);
        vq.append_value(r.visible_qty);
        hq.append_value(r.hidden_qty);
        not.append_value(r.notional);
        mn.append_value(r.min_price);
        mx.append_value(r.max_price);
        lv.append_value(r.n_levels);
        for (k, q) in [r.pre_bid, r.pre_ask, r.post_bid, r.post_ask].iter().enumerate() {
            px[k].append_option(q.map(|x| x.0));
            qx[k].append_option(q.map(|x| x.1));
        }
    }
    use arrow_array::builder::ArrayBuilder;
    let mut cols: Vec<ArrayRef> = vec![
        ArrayBuilder::finish(&mut g),
        Arc::new(kind.finish()),
        ArrayBuilder::finish(&mut fs),
        ArrayBuilder::finish(&mut ls),
        ArrayBuilder::finish(&mut ts),
        Arc::new(aggr.finish()),
        ArrayBuilder::finish(&mut n),
        ArrayBuilder::finish(&mut vq),
        ArrayBuilder::finish(&mut hq),
        ArrayBuilder::finish(&mut not),
        ArrayBuilder::finish(&mut mn),
        ArrayBuilder::finish(&mut mx),
        ArrayBuilder::finish(&mut lv),
    ];
    for k in 0..4 {
        cols.push(ArrayBuilder::finish(&mut px[k]));
        cols.push(ArrayBuilder::finish(&mut qx[k]));
    }
    let rb = RecordBatch::try_new(schema.clone(), cols).map_err(|e| e.to_string())?;
    let o =
        IpcWriteOptions::default().try_with_compression(Some(CompressionType::LZ4_FRAME)).map_err(|e| e.to_string())?;
    let file = File::create(path).map_err(|e| format!("{}: {e}", path.display()))?;
    let mut w = FileWriter::try_new_with_options(BufWriter::new(file), &schema, o).map_err(|e| e.to_string())?;
    w.write(&rb).map_err(|e| e.to_string())?;
    w.finish().map_err(|e| e.to_string())
}
