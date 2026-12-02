//! Pipeline steps 2–5 for one symbol-day: replay the ingested ITCH messages through the engine from the start of
//! the feed.
//!
//! * **Integrity (step 2).** Counters for unknown references, sizes above what rests, crossed or locked books by
//!   session phase, executions away from the best, FIFO consistency (EV-07), time-stamp order, halts. Pre-data
//!   seeds are never created: an unknown reference is an integrity failure.
//! * **Events (step 3) and trades (step 5).** Consecutive executions (E, printable C, P) with the same time stamp form
//!   one aggressor group as long as the visible ones share the resting side; hidden executions (P) join any group at
//!   the same time stamp, because their side field is always `B` (AS-30; fixed in Stage 7 increment 1, the
//!   increment-5 trades tables labelled hidden-only groups as seller-initiated). Each group becomes a trade row with
//!   the pre- and post-trade best quotes; the aggressor of a hidden-only group is inferred from its average price.
//! * **LOBSTER rows (export).** For messages at 09:30–16:00, each LOBSTER row comes with the 10-level book after it.
//!   The conventions are BRACE `itch_to_lobster.py`:
//!   * a replace is a deletion plus a new order;
//!   * an execution carries the order's limit price;
//!   * a cross has id 0 and direction 0;
//!   * a halt has price −1 / 0 / 1.

use crate::ingest::Row;
use arrow_array::cast::AsArray;
use arrow_array::types::{Int64Type, Int8Type, UInt32Type, UInt64Type};
use arrow_array::{Array, StringArray};
use arrow_ipc::reader::FileReader;
use mscl_core::*;
use mscl_engine::{Engine, EngineStats, ReplayMsg};
use mscl_profile::Profile;
use serde::Serialize;
use std::collections::BTreeMap;
use std::fs::File;
use std::io::BufReader;
use std::path::Path;

pub const T_OPEN: TsNs = 34_200_000_000_000;
pub const T_CLOSE: TsNs = 57_600_000_000_000;
const FIFO_FROM: TsNs = 36_000_000_000_000;
const FIFO_TO: TsNs = 55_800_000_000_000;
pub const ASK_DUMMY: i64 = 9_999_999_999;
pub const BID_DUMMY: i64 = -9_999_999_999;

/// Stream the rows of an ingested symbol table (decoded columns only; `text` and `raw` are skipped).
pub fn for_each_row(path: &Path, mut f: impl FnMut(&Row) -> Result<(), String>) -> Result<u64, String> {
    let mut n = 0u64;
    for rows in RowStream::open(path)?.batches() {
        for row in &rows? {
            f(row)?;
            n += 1;
        }
    }
    Ok(n)
}

/// Lazy reader of an ingested symbol table, one record batch at a time.
pub struct RowStream {
    rd: FileReader<BufReader<File>>,
}

impl RowStream {
    pub fn open(path: &Path) -> Result<Self, String> {
        let file = File::open(path).map_err(|e| format!("{}: {e}", path.display()))?;
        Ok(RowStream { rd: FileReader::try_new(BufReader::new(file), None).map_err(|e| e.to_string())? })
    }
    /// Decoded rows of each record batch in turn.
    pub fn batches(self) -> impl Iterator<Item = Result<Vec<Row>, String>> {
        self.rd.map(|rb| rb.map_err(|e| e.to_string()).map(|rb| decode_batch(&rb)))
    }
}

/// Decode one record batch of an ingested table (`text` and `raw` are skipped).
pub fn decode_batch(rb: &arrow_array::RecordBatch) -> Vec<Row> {
    let mut out = Vec::with_capacity(rb.num_rows());
    {
        let u64c = |c: &str| rb.column_by_name(c).unwrap().as_primitive::<UInt64Type>().clone();
        let i64c = |c: &str| rb.column_by_name(c).unwrap().as_primitive::<Int64Type>().clone();
        let (seq, refc, newr, sh, sh2, mt) =
            (u64c("seq"), u64c("ref"), u64c("new_ref"), u64c("shares"), u64c("shares2"), u64c("match_no"));
        let (ts, pr, pr2, pr3) = (i64c("ts"), i64c("price"), i64c("price2"), i64c("price3"));
        let loc = rb.column_by_name("locate").unwrap().as_primitive::<UInt32Type>().clone();
        let prn = rb.column_by_name("printable").unwrap().as_boolean().clone();
        let dict = |c: &str| {
            let d = rb.column_by_name(c).unwrap().as_dictionary::<Int8Type>().clone();
            let v = d.values().as_any().downcast_ref::<StringArray>().unwrap().clone();
            (d, v)
        };
        let (typ, typv) = dict("type");
        let (side, sidev) = dict("side");
        let (code, codev) = dict("code");
        let (code2, code2v) = dict("code2");
        let (code3, code3v) = dict("code3");
        let opt_u = |a: &arrow_array::UInt64Array, i: usize| a.is_valid(i).then(|| a.value(i));
        let opt_i = |a: &arrow_array::Int64Array, i: usize| a.is_valid(i).then(|| a.value(i));
        let opt_c = |d: &arrow_array::DictionaryArray<Int8Type>, v: &StringArray, i: usize| {
            d.is_valid(i).then(|| v.value(d.keys().value(i) as usize).as_bytes()[0])
        };
        for i in 0..rb.num_rows() {
            let row = Row {
                seq: seq.value(i),
                ts: ts.value(i),
                locate: loc.value(i),
                typ: opt_c(&typ, &typv, i).unwrap(),
                r#ref: opt_u(&refc, i),
                new_ref: opt_u(&newr, i),
                side: opt_c(&side, &sidev, i),
                shares: opt_u(&sh, i),
                shares2: opt_u(&sh2, i),
                price: opt_i(&pr, i),
                price2: opt_i(&pr2, i),
                price3: opt_i(&pr3, i),
                match_no: opt_u(&mt, i),
                printable: prn.is_valid(i).then(|| prn.value(i)),
                code: opt_c(&code, &codev, i),
                code2: opt_c(&code2, &code2v, i),
                code3: opt_c(&code3, &code3v, i),
                text: None,
                raw: None,
            };
            out.push(row);
        }
    }
    out
}

/// One LOBSTER message row (time in ns; LOBSTER files store seconds).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct LobsterRow {
    pub ts: TsNs,
    pub typ: i8,
    pub oid: i64,
    pub size: i64,
    pub price: i64,
    pub dir: i8,
}

/// Book after a message: ask price, ask size, bid price, bid size for levels 1…10.
pub type Book10 = [i64; 40];

/// Receiver of LOBSTER rows with the book after each.
pub type LobsterSink<'a> = &'a mut dyn FnMut(&LobsterRow, &Book10) -> Result<(), String>;

#[derive(Clone, Debug, Default, Serialize)]
pub struct Integrity {
    pub messages: u64,
    pub by_type: BTreeMap<String, u64>,
    /// References not on the book (executions, cancels, deletes, replaces), by type. Must be 0 from the feed start.
    pub unknown_ref: BTreeMap<String, u64>,
    /// Adds whose reference is already on the book.
    pub duplicate_add: u64,
    /// Engine replay anomalies (size above what rests, side or price mismatch).
    pub replay_anomalies: u64,
    /// Seed orders created (must be 0: the book starts empty at the feed start).
    pub seed_orders: u64,
    pub ts_decreases: u64,
    /// Rows with best bid ≥ best ask after the message: before 09:30, 09:30–16:00, after 16:00.
    pub crossed_pre: u64,
    pub crossed_regular: u64,
    pub crossed_post: u64,
    /// 09:30–16:00 visible executions not at the best price of their side.
    pub exec_off_best: u64,
    pub exec_visible_regular: u64,
    /// 10:00–15:30 visible executions: of the oldest order at that price (FIFO-consistent) or not (EV-07).
    pub fifo_oldest: u64,
    pub fifo_not_oldest: u64,
    pub halts: BTreeMap<String, u64>,
    pub non_printable_executions: u64,
    pub cross_trades: u64,
    pub resting_at_end: u64,
    pub first_ts: Option<TsNs>,
    pub last_ts: Option<TsNs>,
    pub lobster_rows: u64,
    /// With `m2_check`: messages whose `Engine::replay_m2` output differs from `Engine::replay` (must be 0).
    pub m2_mismatches: Option<u64>,
}

impl Integrity {
    /// Quarantine rule (`data_requirements.md` §3 step 2).
    pub fn clean(&self) -> bool {
        self.unknown_ref.values().all(|&v| v == 0)
            && self.duplicate_add == 0
            && self.seed_orders == 0
            && self.replay_anomalies == 0
            && self.crossed_regular == 0
            && self.ts_decreases == 0
            && self.m2_mismatches.unwrap_or(0) == 0
    }
}

/// One aggressor group (or a cross).
#[derive(Clone, Debug, Default, PartialEq, Serialize)]
pub struct TradeRow {
    pub group: u64,
    pub kind: &'static str,
    pub first_seq: u64,
    pub last_seq: u64,
    pub ts: TsNs,
    /// "B" or "S" (None for crosses).
    pub aggressor: Option<&'static str>,
    pub n_execs: u32,
    pub visible_qty: u64,
    pub hidden_qty: u64,
    pub notional: i64,
    pub min_price: i64,
    pub max_price: i64,
    pub n_levels: u32,
    pub pre_bid: Option<(i64, u64)>,
    pub pre_ask: Option<(i64, u64)>,
    pub post_bid: Option<(i64, u64)>,
    pub post_ask: Option<(i64, u64)>,
}

struct Group {
    row: TradeRow,
    /// Resting side of the visible executions (None while the group has only hidden executions).
    side: Option<Side>,
    prices: Vec<i64>,
}

/// Aggressor of a group from its resting side, or, for hidden-only groups, from the average execution price against
/// the quotes before the group (Nasdaq fills the side of non-cross `P` messages with `B` whatever the resting side;
/// AS-30). None at the midpoint.
fn aggressor(g: &Group) -> Option<&'static str> {
    if let Some(s) = g.side {
        return Some(if s == Side::Buy { "S" } else { "B" });
    }
    let (n, q) = (g.row.notional as i128, g.row.hidden_qty as i128);
    if q == 0 {
        return None;
    }
    let (b, a) = (g.row.pre_bid.map(|x| x.0 as i128), g.row.pre_ask.map(|x| x.0 as i128));
    match (b, a) {
        (_, Some(a)) if n >= a * q => Some("B"),
        (Some(b), _) if n <= b * q => Some("S"),
        (Some(b), Some(a)) if 2 * n > (a + b) * q => Some("B"),
        (Some(b), Some(a)) if 2 * n < (a + b) * q => Some("S"),
        _ => None,
    }
}

fn best(e: &Engine, s: Side) -> Option<(i64, u64)> {
    let p = e.book().best_displayed(s)?;
    Some((p, e.book().level(s, p).map_or(0, |l| l.disp)))
}

fn book10(e: &Engine, a: &mut Vec<(Price, Qty)>, b: &mut Vec<(Price, Qty)>) -> Book10 {
    e.book().top_displayed(Side::Sell, 10, a);
    e.book().top_displayed(Side::Buy, 10, b);
    let mut r = [0i64; 40];
    for i in 0..10 {
        let j = 4 * i;
        match a.get(i) {
            Some(&(p, q)) => (r[j], r[j + 1]) = (p, q as i64),
            None => r[j] = ASK_DUMMY,
        }
        match b.get(i) {
            Some(&(p, q)) => (r[j + 2], r[j + 3]) = (p, q as i64),
            None => r[j + 2] = BID_DUMMY,
        }
    }
    r
}

fn dir(s: Side) -> i8 {
    match s {
        Side::Buy => 1,
        Side::Sell => -1,
    }
}

fn side_of(c: Option<u8>) -> Option<Side> {
    match c {
        Some(b'B') => Some(Side::Buy),
        Some(b'S') => Some(Side::Sell),
        _ => None,
    }
}

/// Result of replaying one symbol-day.
pub struct DayReplay {
    pub integrity: Integrity,
    pub trades: Vec<TradeRow>,
    pub engine: EngineStats,
}

/// Apply a message to the main engine (pure replay) and, if present, to a second engine in M2 mode; count
/// differences in their output.
fn both(eng: &mut Engine, m2: &mut Option<Engine>, mism: &mut u64, ts: TsNs, m: &ReplayMsg) {
    let a = eng.replay(ts, m);
    if let Some(e2) = m2.as_mut() {
        if e2.replay_m2(ts, m) != a {
            *mism += 1;
        }
    }
}

/// Replay one ingested symbol-day. `lobster` receives each 09:30–16:00 LOBSTER row with the book after it.
/// `m2_check` replays the same messages through `Engine::replay_m2` as well and counts any difference.
pub fn replay_day(
    path: &Path,
    mut lobster: Option<LobsterSink>,
    want_trades: bool,
    m2_check: bool,
) -> Result<DayReplay, String> {
    let mut eng = Engine::new(Profile::nasdaq_equity());
    let mut m2 = m2_check.then(|| Engine::new(Profile::nasdaq_equity()));
    let mut m2_mism = 0u64;
    let mut ig = Integrity::default();
    let mut trades: Vec<TradeRow> = Vec::new();
    let mut cur: Option<Group> = None;
    let mut n_groups = 0u64;
    let (mut va, mut vb) = (Vec::new(), Vec::new());
    let mut last_ts = i64::MIN;

    let close_group = |g: Option<Group>, eng: &Engine, trades: &mut Vec<TradeRow>| {
        if let Some(mut g) = g {
            g.prices.sort_unstable();
            g.prices.dedup();
            g.row.n_levels = g.prices.len() as u32;
            g.row.post_bid = best(eng, Side::Buy);
            g.row.post_ask = best(eng, Side::Sell);
            g.row.aggressor = aggressor(&g);
            trades.push(g.row);
        }
    };

    for_each_row(path, |r| {
        ig.messages += 1;
        *ig.by_type.entry((r.typ as char).to_string()).or_default() += 1;
        if r.ts < last_ts {
            ig.ts_decreases += 1;
        }
        last_ts = r.ts;
        ig.first_ts.get_or_insert(r.ts);
        ig.last_ts = Some(r.ts);
        let regular = (T_OPEN..=T_CLOSE).contains(&r.ts);
        let mut rows: [Option<LobsterRow>; 2] = [None, None];
        let unknown = |t: u8, ig: &mut Integrity| *ig.unknown_ref.entry((t as char).to_string()).or_default() += 1;

        // ---- aggressor groups: executions with the same ts and resting side continue a group
        // hidden executions (P) carry no usable side: they join any group at the same time stamp
        let (is_exec, rest_side): (bool, Option<Side>) = match r.typ {
            b'E' | b'C' => {
                let printable = r.typ == b'E' || r.printable == Some(true);
                if !printable {
                    ig.non_printable_executions += 1;
                }
                let id = r.r#ref.unwrap();
                let s = eng.book().get(id).filter(|_| printable).map(|i| eng.book().node(i).side);
                (s.is_some(), s)
            }
            b'P' => (true, None),
            _ => (false, None),
        };
        if want_trades {
            let continues = match &cur {
                Some(g) if is_exec && g.row.ts == r.ts => match (g.side, rest_side) {
                    (Some(a), Some(b)) => a == b,
                    _ => true,
                },
                _ => false,
            };
            if continues {
                if let (Some(g), Some(s)) = (cur.as_mut(), rest_side) {
                    g.side.get_or_insert(s);
                }
            } else {
                close_group(cur.take(), &eng, &mut trades);
                if is_exec {
                    n_groups += 1;
                    cur = Some(Group {
                        row: TradeRow {
                            group: n_groups,
                            kind: "continuous",
                            first_seq: r.seq,
                            last_seq: r.seq,
                            ts: r.ts,
                            aggressor: None,
                            min_price: i64::MAX,
                            max_price: i64::MIN,
                            pre_bid: best(&eng, Side::Buy),
                            pre_ask: best(&eng, Side::Sell),
                            ..TradeRow::default()
                        },
                        side: rest_side,
                        prices: Vec::new(),
                    });
                }
            }
        }

        match r.typ {
            b'A' | b'F' => {
                let (id, s, q, p) = (r.r#ref.unwrap(), side_of(r.side).unwrap(), r.shares.unwrap(), r.price.unwrap());
                if eng.book().get(id).is_some() {
                    ig.duplicate_add += 1;
                } else {
                    both(&mut eng, &mut m2, &mut m2_mism, r.ts, &ReplayMsg::Add { id, side: s, price: p, qty: q });
                    rows[0] =
                        Some(LobsterRow { ts: r.ts, typ: 1, oid: id as i64, size: q as i64, price: p, dir: dir(s) });
                }
            }
            b'E' | b'C' => {
                let (id, q) = (r.r#ref.unwrap(), r.shares.unwrap());
                match eng.book().get(id) {
                    None => unknown(r.typ, &mut ig),
                    Some(i) => {
                        let n = eng.book().node(i);
                        let (s, p) = (n.side, n.price);
                        if regular {
                            ig.exec_visible_regular += 1;
                            if eng.book().best_displayed(s) != Some(p) {
                                ig.exec_off_best += 1;
                            }
                        }
                        if (FIFO_FROM..=FIFO_TO).contains(&r.ts) {
                            if eng.book().front(s, p, PriorityClass::Displayed) == Some(i) {
                                ig.fifo_oldest += 1;
                            } else {
                                ig.fifo_not_oldest += 1;
                            }
                        }
                        if let Some(g) = cur.as_mut().filter(|_| is_exec) {
                            let px = if r.typ == b'C' { r.price.unwrap() } else { p };
                            g.row.n_execs += 1;
                            g.row.visible_qty += q;
                            g.row.notional += px * q as i64;
                            g.row.min_price = g.row.min_price.min(px);
                            g.row.max_price = g.row.max_price.max(px);
                            g.row.last_seq = r.seq;
                            g.prices.push(px);
                        }
                        both(
                            &mut eng,
                            &mut m2,
                            &mut m2_mism,
                            r.ts,
                            &ReplayMsg::Execute { id, side: s, price: p, qty: q },
                        );
                        rows[0] = Some(LobsterRow {
                            ts: r.ts,
                            typ: 4,
                            oid: id as i64,
                            size: q as i64,
                            price: p,
                            dir: dir(s),
                        });
                    }
                }
            }
            b'X' => {
                let (id, q) = (r.r#ref.unwrap(), r.shares.unwrap());
                match eng.book().get(id) {
                    None => unknown(r.typ, &mut ig),
                    Some(i) => {
                        let n = eng.book().node(i);
                        let (s, p) = (n.side, n.price);
                        both(
                            &mut eng,
                            &mut m2,
                            &mut m2_mism,
                            r.ts,
                            &ReplayMsg::Reduce { id, side: s, price: p, qty: q },
                        );
                        rows[0] = Some(LobsterRow {
                            ts: r.ts,
                            typ: 2,
                            oid: id as i64,
                            size: q as i64,
                            price: p,
                            dir: dir(s),
                        });
                    }
                }
            }
            b'D' => {
                let id = r.r#ref.unwrap();
                match eng.book().get(id) {
                    None => unknown(r.typ, &mut ig),
                    Some(i) => {
                        let n = eng.book().node(i);
                        let (s, p, q) = (n.side, n.price, n.disp);
                        both(
                            &mut eng,
                            &mut m2,
                            &mut m2_mism,
                            r.ts,
                            &ReplayMsg::Delete { id, side: s, price: p, qty: q },
                        );
                        rows[0] = Some(LobsterRow {
                            ts: r.ts,
                            typ: 3,
                            oid: id as i64,
                            size: q as i64,
                            price: p,
                            dir: dir(s),
                        });
                    }
                }
            }
            b'U' => {
                let (id, nid, q, np) = (r.r#ref.unwrap(), r.new_ref.unwrap(), r.shares.unwrap(), r.price.unwrap());
                match eng.book().get(id) {
                    None => unknown(r.typ, &mut ig),
                    Some(i) => {
                        let n = eng.book().node(i);
                        let (s, p, left) = (n.side, n.price, n.disp);
                        both(
                            &mut eng,
                            &mut m2,
                            &mut m2_mism,
                            r.ts,
                            &ReplayMsg::Delete { id, side: s, price: p, qty: left },
                        );
                        rows[0] = Some(LobsterRow {
                            ts: r.ts,
                            typ: 3,
                            oid: id as i64,
                            size: left as i64,
                            price: p,
                            dir: dir(s),
                        });
                        if eng.book().get(nid).is_some() {
                            ig.duplicate_add += 1;
                        } else {
                            // the LOBSTER deletion row needs the book between the two halves: emit it now
                            if let (Some(lr), Some(f)) = (rows[0].take(), lobster.as_mut()) {
                                if regular {
                                    ig.lobster_rows += 1;
                                    f(&lr, &book10(&eng, &mut va, &mut vb))?;
                                }
                            }
                            both(
                                &mut eng,
                                &mut m2,
                                &mut m2_mism,
                                r.ts,
                                &ReplayMsg::Add { id: nid, side: s, price: np, qty: q },
                            );
                            rows[1] = Some(LobsterRow {
                                ts: r.ts,
                                typ: 1,
                                oid: nid as i64,
                                size: q as i64,
                                price: np,
                                dir: dir(s),
                            });
                        }
                    }
                }
            }
            b'P' => {
                let (s, q, p) = (side_of(r.side), r.shares.unwrap(), r.price.unwrap());
                if let Some(s) = s {
                    both(&mut eng, &mut m2, &mut m2_mism, r.ts, &ReplayMsg::HiddenTrade { side: s, price: p, qty: q });
                }
                if let Some(g) = cur.as_mut().filter(|_| is_exec) {
                    g.row.n_execs += 1;
                    g.row.hidden_qty += q;
                    g.row.notional += p * q as i64;
                    g.row.min_price = g.row.min_price.min(p);
                    g.row.max_price = g.row.max_price.max(p);
                    g.row.last_seq = r.seq;
                    g.prices.push(p);
                }
                let d = s.map_or(0, dir);
                rows[0] = Some(LobsterRow {
                    ts: r.ts,
                    typ: 5,
                    oid: r.r#ref.unwrap() as i64,
                    size: q as i64,
                    price: p,
                    dir: d,
                });
            }
            b'Q' => {
                ig.cross_trades += 1;
                let q = r.shares.unwrap().min(u32::MAX as u64) as i64;
                rows[0] = Some(LobsterRow { ts: r.ts, typ: 6, oid: 0, size: q, price: r.price.unwrap(), dir: 0 });
                if want_trades {
                    n_groups += 1;
                    let p = r.price.unwrap();
                    trades.push(TradeRow {
                        group: n_groups,
                        kind: "cross",
                        first_seq: r.seq,
                        last_seq: r.seq,
                        ts: r.ts,
                        n_execs: 1,
                        visible_qty: r.shares.unwrap(),
                        notional: p * r.shares.unwrap() as i64,
                        min_price: p,
                        max_price: p,
                        n_levels: 1,
                        pre_bid: best(&eng, Side::Buy),
                        pre_ask: best(&eng, Side::Sell),
                        post_bid: best(&eng, Side::Buy),
                        post_ask: best(&eng, Side::Sell),
                        ..TradeRow::default()
                    });
                }
            }
            b'H' => {
                let st = r.code.unwrap_or(b'?');
                *ig.halts.entry((st as char).to_string()).or_default() += 1;
                let code = match st {
                    b'H' | b'P' => -1,
                    b'T' => 1,
                    _ => 0,
                };
                rows[0] = Some(LobsterRow { ts: r.ts, typ: 7, oid: 0, size: 0, price: code, dir: 0 });
            }
            _ => {}
        }
        // crossed / locked visible book after the message
        if let (Some(b), Some(a)) = (eng.book().best_displayed(Side::Buy), eng.book().best_displayed(Side::Sell)) {
            if b >= a {
                if r.ts < T_OPEN {
                    ig.crossed_pre += 1;
                } else if r.ts <= T_CLOSE {
                    ig.crossed_regular += 1;
                } else {
                    ig.crossed_post += 1;
                }
            }
        }
        if regular {
            if let Some(f) = lobster.as_mut() {
                let mut book: Option<Book10> = None;
                for lr in rows.iter().flatten() {
                    ig.lobster_rows += 1;
                    let b = *book.get_or_insert_with(|| book10(&eng, &mut va, &mut vb));
                    f(lr, &b)?;
                }
            }
        }
        Ok(())
    })?;
    close_group(cur.take(), &eng, &mut trades);
    if m2.is_some() {
        ig.m2_mismatches = Some(m2_mism);
    }
    ig.seed_orders = eng.stats.seed_orders;
    ig.replay_anomalies = eng.stats.replay_anomalies;
    ig.resting_at_end = eng.book().len() as u64;
    Ok(DayReplay { integrity: ig, trades, engine: eng.stats.clone() })
}
