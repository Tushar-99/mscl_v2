//! Pipeline step 1 (T-D1): raw ITCH 5.0 → one Arrow table of messages per symbol and day.
//!
//! * **Coverage:** every message of the selected symbols, from the start of the feed (≈ 03:00–04:00). System-wide
//!   messages (S, V, W; locate 0) are copied into every symbol's table.
//! * **Fields kept that the BRACE converter dropped:**
//!   * the replace link (`U` → `new_ref`);
//!   * the execution price and printable flag (`C`);
//!   * the MPID (`F`);
//!   * NOII (`I`), LULD auction collars (`J`), MWCB (`V`, `W`), Reg SHO (`Y`), MPP (`L`) and operational halts (`h`).
//! * **Undecoded types** (R, K, O, V, L) also keep their raw bytes.
//!
//! **Columns** (null where not applicable):
//!
//! | Column | Content |
//! |---|---|
//! | `seq`, `ts`, `locate`, `type` | File message index, ns since midnight, stock locate, type character |
//! | `ref`, `new_ref` | Order reference; the new reference of a `U` |
//! | `side` | "B" / "S" (A, F, P) |
//! | `shares` | A F E C X U P; Q (64-bit); I paired shares; J extension count; R round-lot size |
//! | `shares2` | I imbalance shares |
//! | `price` | A F U P limit price; C execution price; Q cross price; I current reference price; J collar reference; V level 1 (8 decimals) |
//! | `price2`, `price3` | I far / near price; J upper / lower collar; V levels 2 / 3 |
//! | `match_no` | E C P Q B match number |
//! | `printable` | C printable flag |
//! | `code` | S event; H trading state; Q / I cross type; Y action; W level; h market; N flag; R market category; L primary-MM flag |
//! | `code2`, `code3` | I imbalance direction / price-variation indicator; h action; R financial-status indicator / LULD tier; L mode / state |
//! | `text` | F MPID; H reason; L MPID; R symbol |
//! | `raw` | Full message bytes for R K O V L |

use crate::itch::{expected_len, Msg, Reader};
use arrow_array::builder::{
    BinaryBuilder, BooleanBuilder, Int64Builder, StringBuilder, StringDictionaryBuilder, UInt32Builder, UInt64Builder,
};
use arrow_array::types::Int8Type;
use arrow_array::{ArrayRef, RecordBatch, StringArray};
use arrow_ipc::writer::{FileWriter, IpcWriteOptions};
use arrow_ipc::CompressionType;
use arrow_schema::{DataType, Field, Schema, SchemaRef};
use serde::Serialize;
use std::collections::BTreeMap;
use std::fs::File;
use std::io::{BufWriter, Read};
use std::path::{Path, PathBuf};
use std::sync::Arc;

pub const TYPES: &[&str] = &[
    "S", "R", "H", "Y", "L", "V", "W", "K", "J", "h", "A", "F", "E", "C", "X", "D", "U", "P", "Q", "B", "I", "N", "O",
];

fn dict_type() -> DataType {
    DataType::Dictionary(Box::new(DataType::Int8), Box::new(DataType::Utf8))
}

/// One-character code columns: the dictionary is printable ASCII (32…126); other bytes are stored as null.
fn ascii_values() -> Vec<String> {
    (32u8..127).map(|b| (b as char).to_string()).collect()
}

struct Dict(StringDictionaryBuilder<Int8Type>);

impl Dict {
    fn new(values: &[&str]) -> Self {
        Dict(StringDictionaryBuilder::new_with_dictionary(1024, &StringArray::from(values.to_vec())).unwrap())
    }
    fn ascii() -> Self {
        let v = ascii_values();
        let r: Vec<&str> = v.iter().map(String::as_str).collect();
        Self::new(&r)
    }
    fn push(&mut self, v: Option<&str>) {
        match v {
            Some(s) => {
                self.0.append_value(s);
            }
            None => self.0.append_null(),
        }
    }
    fn finish(&mut self) -> ArrayRef {
        Arc::new(self.0.finish_preserve_values())
    }
}

pub fn schema() -> Schema {
    use DataType::*;
    let f = |n: &str, t: DataType, null: bool| Field::new(n, t, null);
    Schema::new(vec![
        f("seq", UInt64, false),
        f("ts", Int64, false),
        f("locate", UInt32, false),
        f("type", dict_type(), false),
        f("ref", UInt64, true),
        f("new_ref", UInt64, true),
        f("side", dict_type(), true),
        f("shares", UInt64, true),
        f("shares2", UInt64, true),
        f("price", Int64, true),
        f("price2", Int64, true),
        f("price3", Int64, true),
        f("match_no", UInt64, true),
        f("printable", Boolean, true),
        f("code", dict_type(), true),
        f("code2", dict_type(), true),
        f("code3", dict_type(), true),
        f("text", Utf8, true),
        f("raw", Binary, true),
    ])
}

/// Decoded fields of one message.
#[derive(Default, Clone, Debug, PartialEq)]
pub struct Row {
    pub seq: u64,
    pub ts: i64,
    pub locate: u32,
    pub typ: u8,
    pub r#ref: Option<u64>,
    pub new_ref: Option<u64>,
    pub side: Option<u8>,
    pub shares: Option<u64>,
    pub shares2: Option<u64>,
    pub price: Option<i64>,
    pub price2: Option<i64>,
    pub price3: Option<i64>,
    pub match_no: Option<u64>,
    pub printable: Option<bool>,
    pub code: Option<u8>,
    pub code2: Option<u8>,
    pub code3: Option<u8>,
    pub text: Option<String>,
    pub raw: Option<Vec<u8>>,
}

/// Decode one message into a row (`seq` = file message index).
pub fn decode(seq: u64, m: &Msg) -> Row {
    let mut r = Row { seq, ts: m.ts(), locate: m.locate() as u32, typ: m.typ(), ..Row::default() };
    let u32p = |o: usize| Some(m.u32_at(o) as i64);
    match m.typ() {
        b'S' => r.code = Some(m.u8_at(11)),
        b'R' => {
            r.text = Some(m.text(11, 8).to_string());
            r.code = Some(m.u8_at(19));
            r.code2 = Some(m.u8_at(20));
            r.shares = Some(m.u32_at(21) as u64);
            r.code3 = Some(m.u8_at(32));
            r.raw = Some(m.0.to_vec());
        }
        b'H' => {
            r.code = Some(m.u8_at(19));
            r.text = Some(m.text(21, 4).to_string());
        }
        b'Y' => r.code = Some(m.u8_at(19)),
        b'L' => {
            r.text = Some(m.text(11, 4).to_string());
            r.code = Some(m.u8_at(23));
            r.code2 = Some(m.u8_at(24));
            r.code3 = Some(m.u8_at(25));
            r.raw = Some(m.0.to_vec());
        }
        b'V' => {
            r.price = Some(m.u64_at(11) as i64);
            r.price2 = Some(m.u64_at(19) as i64);
            r.price3 = Some(m.u64_at(27) as i64);
            r.raw = Some(m.0.to_vec());
        }
        b'W' => r.code = Some(m.u8_at(11)),
        b'K' | b'O' => r.raw = Some(m.0.to_vec()),
        b'J' => {
            r.price = u32p(19);
            r.price2 = u32p(23);
            r.price3 = u32p(27);
            r.shares = Some(m.u32_at(31) as u64);
        }
        b'h' => {
            r.code = Some(m.u8_at(19));
            r.code2 = Some(m.u8_at(20));
        }
        b'A' | b'F' => {
            r.r#ref = Some(m.u64_at(11));
            r.side = Some(m.u8_at(19));
            r.shares = Some(m.u32_at(20) as u64);
            r.price = u32p(32);
            if m.typ() == b'F' {
                r.text = Some(m.text(36, 4).to_string());
            }
        }
        b'E' => {
            r.r#ref = Some(m.u64_at(11));
            r.shares = Some(m.u32_at(19) as u64);
            r.match_no = Some(m.u64_at(23));
        }
        b'C' => {
            r.r#ref = Some(m.u64_at(11));
            r.shares = Some(m.u32_at(19) as u64);
            r.match_no = Some(m.u64_at(23));
            r.printable = Some(m.u8_at(31) == b'Y');
            r.price = u32p(32);
        }
        b'X' => {
            r.r#ref = Some(m.u64_at(11));
            r.shares = Some(m.u32_at(19) as u64);
        }
        b'D' => r.r#ref = Some(m.u64_at(11)),
        b'U' => {
            r.r#ref = Some(m.u64_at(11));
            r.new_ref = Some(m.u64_at(19));
            r.shares = Some(m.u32_at(27) as u64);
            r.price = u32p(31);
        }
        b'P' => {
            r.r#ref = Some(m.u64_at(11));
            r.side = Some(m.u8_at(19));
            r.shares = Some(m.u32_at(20) as u64);
            r.price = u32p(32);
            r.match_no = Some(m.u64_at(36));
        }
        b'Q' => {
            r.shares = Some(m.u64_at(11));
            r.price = u32p(27);
            r.match_no = Some(m.u64_at(31));
            r.code = Some(m.u8_at(39));
        }
        b'B' => r.match_no = Some(m.u64_at(11)),
        b'I' => {
            r.shares = Some(m.u64_at(11));
            r.shares2 = Some(m.u64_at(19));
            r.code2 = Some(m.u8_at(27));
            r.price2 = u32p(36);
            r.price3 = u32p(40);
            r.price = u32p(44);
            r.code = Some(m.u8_at(48));
            r.code3 = Some(m.u8_at(49));
        }
        b'N' => r.code = Some(m.u8_at(19)),
        _ => r.raw = Some(m.0.to_vec()),
    }
    r
}

struct Cols {
    seq: UInt64Builder,
    ts: Int64Builder,
    locate: UInt32Builder,
    typ: Dict,
    r#ref: UInt64Builder,
    new_ref: UInt64Builder,
    side: Dict,
    shares: UInt64Builder,
    shares2: UInt64Builder,
    price: Int64Builder,
    price2: Int64Builder,
    price3: Int64Builder,
    match_no: UInt64Builder,
    printable: BooleanBuilder,
    code: Dict,
    code2: Dict,
    code3: Dict,
    text: StringBuilder,
    raw: BinaryBuilder,
    n: usize,
}

fn ch(b: Option<u8>) -> Option<String> {
    b.filter(|x| (32..127).contains(x)).map(|x| (x as char).to_string())
}

impl Cols {
    fn new() -> Self {
        Cols {
            seq: UInt64Builder::new(),
            ts: Int64Builder::new(),
            locate: UInt32Builder::new(),
            typ: Dict::new(TYPES),
            r#ref: UInt64Builder::new(),
            new_ref: UInt64Builder::new(),
            side: Dict::new(&["B", "S"]),
            shares: UInt64Builder::new(),
            shares2: UInt64Builder::new(),
            price: Int64Builder::new(),
            price2: Int64Builder::new(),
            price3: Int64Builder::new(),
            match_no: UInt64Builder::new(),
            printable: BooleanBuilder::new(),
            code: Dict::ascii(),
            code2: Dict::ascii(),
            code3: Dict::ascii(),
            text: StringBuilder::new(),
            raw: BinaryBuilder::new(),
            n: 0,
        }
    }
    fn push(&mut self, r: &Row) {
        self.seq.append_value(r.seq);
        self.ts.append_value(r.ts);
        self.locate.append_value(r.locate);
        self.typ.push(Some(&(r.typ as char).to_string()));
        self.r#ref.append_option(r.r#ref);
        self.new_ref.append_option(r.new_ref);
        let side = r.side.and_then(|s| match s {
            b'B' => Some("B"),
            b'S' => Some("S"),
            _ => None,
        });
        self.side.push(side);
        self.shares.append_option(r.shares);
        self.shares2.append_option(r.shares2);
        self.price.append_option(r.price);
        self.price2.append_option(r.price2);
        self.price3.append_option(r.price3);
        self.match_no.append_option(r.match_no);
        self.printable.append_option(r.printable);
        self.code.push(ch(r.code).as_deref());
        self.code2.push(ch(r.code2).as_deref());
        self.code3.push(ch(r.code3).as_deref());
        self.text.append_option(r.text.as_deref());
        self.raw.append_option(r.raw.as_deref());
        self.n += 1;
    }
    fn arrays(&mut self) -> Vec<ArrayRef> {
        use arrow_array::builder::ArrayBuilder;
        fn f<B: ArrayBuilder>(b: &mut B) -> ArrayRef {
            b.finish()
        }
        self.n = 0;
        vec![
            f(&mut self.seq),
            f(&mut self.ts),
            f(&mut self.locate),
            self.typ.finish(),
            f(&mut self.r#ref),
            f(&mut self.new_ref),
            self.side.finish(),
            f(&mut self.shares),
            f(&mut self.shares2),
            f(&mut self.price),
            f(&mut self.price2),
            f(&mut self.price3),
            f(&mut self.match_no),
            f(&mut self.printable),
            self.code.finish(),
            self.code2.finish(),
            self.code3.finish(),
            f(&mut self.text),
            f(&mut self.raw),
        ]
    }
}

struct SymWriter {
    cols: Cols,
    schema: SchemaRef,
    w: FileWriter<BufWriter<File>>,
    path: PathBuf,
    rows: u64,
    batch_rows: usize,
}

impl SymWriter {
    fn create(path: PathBuf, batch_rows: usize) -> Result<Self, String> {
        let schema = Arc::new(schema());
        let f = File::create(&path).map_err(|e| format!("{}: {e}", path.display()))?;
        let o = IpcWriteOptions::default()
            .try_with_compression(Some(CompressionType::LZ4_FRAME))
            .map_err(|e| e.to_string())?;
        let w = FileWriter::try_new_with_options(BufWriter::new(f), &schema, o).map_err(|e| e.to_string())?;
        Ok(SymWriter { cols: Cols::new(), schema, w, path, rows: 0, batch_rows })
    }
    fn push(&mut self, r: &Row) -> Result<(), String> {
        self.cols.push(r);
        self.rows += 1;
        if self.cols.n >= self.batch_rows {
            self.flush()?;
        }
        Ok(())
    }
    fn flush(&mut self) -> Result<(), String> {
        if self.cols.n == 0 {
            return Ok(());
        }
        let rb = RecordBatch::try_new(self.schema.clone(), self.cols.arrays()).map_err(|e| e.to_string())?;
        self.w.write(&rb).map_err(|e| e.to_string())
    }
    fn close(mut self) -> Result<(PathBuf, u64), String> {
        self.flush()?;
        self.w.finish().map_err(|e| e.to_string())?;
        let mut inner = self.w.into_inner().map_err(|e| e.to_string())?;
        std::io::Write::flush(&mut inner).map_err(|e| e.to_string())?;
        Ok((self.path, self.rows))
    }
}

/// Stock-directory facts of one symbol (from its `R` message).
#[derive(Clone, Debug, Default, Serialize, PartialEq)]
pub struct Directory {
    pub locate: u32,
    pub market_category: String,
    pub financial_status: String,
    pub round_lot_size: u64,
    pub round_lots_only: String,
    pub issue_classification: String,
    pub authenticity: String,
    pub short_sale_threshold: String,
    pub luld_tier: String,
    pub etp: String,
}

fn directory(m: &Msg) -> Directory {
    let c = |o: usize| (m.u8_at(o) as char).to_string();
    Directory {
        locate: m.locate() as u32,
        market_category: c(19),
        financial_status: c(20),
        round_lot_size: m.u32_at(21) as u64,
        round_lots_only: c(25),
        issue_classification: c(26),
        authenticity: c(29),
        short_sale_threshold: c(30),
        luld_tier: c(32),
        etp: c(33),
    }
}

#[derive(Clone, Debug, Default, Serialize)]
pub struct SymbolOut {
    pub file: String,
    pub rows: u64,
    pub sha256: String,
    pub directory: Option<Directory>,
    pub first_ts: Option<i64>,
    pub last_ts: Option<i64>,
}

#[derive(Clone, Debug, Default, Serialize)]
pub struct IngestSummary {
    pub messages: u64,
    pub bytes: u64,
    /// Message counts by type over the whole file.
    pub counts: BTreeMap<String, u64>,
    /// Messages whose length differs from the specification, by type (must be empty).
    pub length_errors: BTreeMap<String, u64>,
    pub unknown_types: u64,
    /// Time stamps lower than the previous message's (file order).
    pub ts_decreases: u64,
    /// (event code, ts) of the system events.
    pub system_events: Vec<(String, i64)>,
    pub symbols: BTreeMap<String, SymbolOut>,
    /// Requested symbols without a directory message.
    pub missing_symbols: Vec<String>,
}

/// Read a whole ITCH stream and write `<out>/<SYM>.arrow` for each requested symbol.
pub fn ingest<R: Read>(
    input: &mut R,
    symbols: &[String],
    out: &Path,
    batch_rows: usize,
) -> Result<IngestSummary, String> {
    std::fs::create_dir_all(out).map_err(|e| format!("{}: {e}", out.display()))?;
    let mut rd = Reader::new(input);
    let mut s = IngestSummary::default();
    let mut loc: Vec<Option<usize>> = vec![None; 65_536];
    let mut writers: Vec<Option<SymWriter>> = (0..symbols.len()).map(|_| None).collect();
    let mut dirs: Vec<Option<Directory>> = vec![None; symbols.len()];
    let mut ts_range: Vec<(Option<i64>, Option<i64>)> = vec![(None, None); symbols.len()];
    let mut globals: Vec<Row> = Vec::new();
    let mut last_ts = i64::MIN;
    let mut counts = [0u64; 256];
    let mut len_err = [0u64; 256];
    loop {
        let at = rd.seq;
        let Some((seq, m)) = rd.next_msg().map_err(|e| format!("message {at}: {e}"))? else { break };
        let t = m.typ();
        counts[t as usize] += 1;
        match expected_len(t) {
            None => {
                s.unknown_types += 1;
                continue;
            }
            Some(n) if n != m.0.len() => {
                len_err[t as usize] += 1;
                continue;
            }
            _ => {}
        }
        let ts = m.ts();
        if ts < last_ts {
            s.ts_decreases += 1;
        }
        last_ts = ts;
        if t == b'S' {
            s.system_events.push(((m.u8_at(11) as char).to_string(), ts));
        }
        if t == b'R' {
            let sym = m.text(11, 8);
            if let Some(i) = symbols.iter().position(|x| x == sym) {
                loc[m.locate() as usize] = Some(i);
                dirs[i] = Some(directory(&m));
                if writers[i].is_none() {
                    let mut w = SymWriter::create(out.join(format!("{sym}.arrow")), batch_rows)?;
                    for g in &globals {
                        w.push(g)?;
                    }
                    writers[i] = Some(w);
                }
            }
        }
        let locate = m.locate();
        if locate == 0 {
            if matches!(t, b'S' | b'V' | b'W') {
                let row = decode(seq, &m);
                for w in writers.iter_mut().flatten() {
                    w.push(&row)?;
                }
                globals.push(row);
            }
            continue;
        }
        if let Some(i) = loc[locate as usize] {
            let row = decode(seq, &m);
            let tr = &mut ts_range[i];
            tr.0.get_or_insert(ts);
            tr.1 = Some(ts);
            writers[i].as_mut().expect("writer exists once located").push(&row)?;
        }
    }
    s.messages = rd.seq;
    s.bytes = rd.bytes;
    for c in 0..256 {
        if counts[c] > 0 {
            s.counts.insert((c as u8 as char).to_string(), counts[c]);
        }
        if len_err[c] > 0 {
            s.length_errors.insert((c as u8 as char).to_string(), len_err[c]);
        }
    }
    for (i, w) in writers.into_iter().enumerate() {
        match w {
            None => s.missing_symbols.push(symbols[i].clone()),
            Some(w) => {
                let (path, rows) = w.close()?;
                let sha = mscl_io::manifest::sha256_file(&path).map_err(|e| e.to_string())?;
                s.symbols.insert(
                    symbols[i].clone(),
                    SymbolOut {
                        file: path.file_name().unwrap().to_string_lossy().into_owned(),
                        rows,
                        sha256: sha,
                        directory: dirs[i].clone(),
                        first_ts: ts_range[i].0,
                        last_ts: ts_range[i].1,
                    },
                );
            }
        }
    }
    Ok(s)
}
