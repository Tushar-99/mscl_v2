//! Pipeline tests on a synthetic ITCH stream with hand-computed expectations (D-1…D-3).

use mscl_data::ingest::{self, Row};
use mscl_data::itch::build as b;
use mscl_data::replay::{self, Book10, LobsterRow, TradeRow, ASK_DUMMY, BID_DUMMY};
use std::path::{Path, PathBuf};

const H10: i64 = 36_000_000_000_000; // 10:00
const SEC: i64 = 1_000_000_000;

fn scratch(name: &str) -> PathBuf {
    let d = Path::new(env!("CARGO_TARGET_TMPDIR")).join("mscl_data_tests").join(name);
    let _ = std::fs::remove_dir_all(&d);
    d
}

fn feed() -> Vec<u8> {
    let (amd, intc) = (7u16, 8u16);
    b::frame(&[
        b::system(b'O', SEC),
        b::directory(amd, 2 * SEC, "AMD", 100),
        b::directory(intc, 2 * SEC, "INTC", 100),
        b::add(amd, 14_400 * SEC, 1, b'B', 100, "AMD", 1_000_000, None), // 04:00
        b::add(amd, 18_000 * SEC, 2, b'S', 50, "AMD", 1_001_000, Some("GSCO")),
        b::system(b'Q', 34_200 * SEC),
        b::exec(amd, H10 + SEC, 2, 20, 1),
        b::add(intc, H10 + SEC, 100, b'B', 10, "INTC", 400_000, None),
        b::cancel(amd, H10 + 2 * SEC, 1, 30),
        b::replace(amd, H10 + 3 * SEC, 1, 3, 80, 1_000_100),
        b::exec_price(amd, H10 + 4 * SEC, 3, 10, 2, b'Y', 1_000_200),
        b::trade(amd, H10 + 5 * SEC, 0, b'S', 15, "AMD", 1_000_500, 3),
        b::delete(amd, H10 + 6 * SEC, 2),
        b::trading_action(amd, H10 + 7 * SEC, "AMD", b'H'),
        b::trading_action(amd, H10 + 8 * SEC, "AMD", b'T'),
        b::cross(amd, 57_600 * SEC, 500, "AMD", 1_000_300, 4, b'C'), // exactly 16:00
        b::add(amd, 57_601 * SEC, 4, b'S', 10, "AMD", 1_002_000, None),
        b::system(b'C', 72_000 * SEC),
    ])
}

fn book(asks: &[(i64, i64)], bids: &[(i64, i64)]) -> Book10 {
    let mut r = [0i64; 40];
    for i in 0..10 {
        let j = 4 * i;
        (r[j], r[j + 1]) = asks.get(i).copied().unwrap_or((ASK_DUMMY, 0));
        (r[j + 2], r[j + 3]) = bids.get(i).copied().unwrap_or((BID_DUMMY, 0));
    }
    r
}

/// D-1: ingestion keeps only the symbol's messages (plus system events), with all decoded fields.
#[test]
fn d01_ingest_symbol_table() {
    let out = scratch("d01");
    let mut data = &feed()[..];
    let s = ingest::ingest(&mut data, &["AMD".to_string(), "MSFT".to_string()], &out, 4).unwrap();
    assert_eq!(s.messages, 18);
    assert!(s.length_errors.is_empty() && s.unknown_types == 0 && s.ts_decreases == 0);
    assert_eq!(s.missing_symbols, vec!["MSFT".to_string()]);
    let amd = &s.symbols["AMD"];
    assert_eq!(amd.rows, 16); // 13 AMD messages + 3 system events (INTC's directory and add are not included)
    assert_eq!(amd.directory.as_ref().unwrap().round_lot_size, 100);
    let mut rows: Vec<Row> = Vec::new();
    replay::for_each_row(&out.join("AMD.arrow"), |r| {
        rows.push(r.clone());
        Ok(())
    })
    .unwrap();
    let types: String = rows.iter().map(|r| r.typ as char).collect();
    assert_eq!(types, "SRAFSEXUCPDHHQAS");
    assert_eq!(rows.len() as u64, amd.rows);
    let u = rows.iter().find(|r| r.typ == b'U').unwrap();
    assert_eq!((u.r#ref, u.new_ref, u.shares, u.price), (Some(1), Some(3), Some(80), Some(1_000_100)));
    let c = rows.iter().find(|r| r.typ == b'C').unwrap();
    assert_eq!((c.price, c.printable, c.match_no), (Some(1_000_200), Some(true), Some(2)));
    let q = rows.iter().find(|r| r.typ == b'Q').unwrap();
    assert_eq!((q.shares, q.price, q.code), (Some(500), Some(1_000_300), Some(b'C')));
    // file sequence numbers are global (the INTC rows are skipped, not renumbered)
    assert_eq!(
        rows.iter().map(|r| r.seq).collect::<Vec<_>>(),
        vec![0, 1, 3, 4, 5, 6, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17]
    );
}

/// D-2: replay from the feed start: exact LOBSTER rows and 10-level books (BRACE conventions), clean integrity.
#[test]
fn d02_replay_lobster_rows_and_books() {
    let out = scratch("d02");
    let mut data = &feed()[..];
    ingest::ingest(&mut data, &["AMD".to_string()], &out, 1000).unwrap();
    let mut got: Vec<(LobsterRow, Book10)> = Vec::new();
    let mut cb = |r: &LobsterRow, bk: &Book10| {
        got.push((*r, *bk));
        Ok(())
    };
    let d = replay::replay_day(&out.join("AMD.arrow"), Some(&mut cb), true, true).unwrap();
    let lr = |ts, typ, oid, size, price, dir| LobsterRow { ts, typ, oid, size, price, dir };
    let want = vec![
        (lr(H10 + SEC, 4, 2, 20, 1_001_000, -1), book(&[(1_001_000, 30)], &[(1_000_000, 100)])),
        (lr(H10 + 2 * SEC, 2, 1, 30, 1_000_000, 1), book(&[(1_001_000, 30)], &[(1_000_000, 70)])),
        (lr(H10 + 3 * SEC, 3, 1, 70, 1_000_000, 1), book(&[(1_001_000, 30)], &[])),
        (lr(H10 + 3 * SEC, 1, 3, 80, 1_000_100, 1), book(&[(1_001_000, 30)], &[(1_000_100, 80)])),
        (lr(H10 + 4 * SEC, 4, 3, 10, 1_000_100, 1), book(&[(1_001_000, 30)], &[(1_000_100, 70)])),
        (lr(H10 + 5 * SEC, 5, 0, 15, 1_000_500, -1), book(&[(1_001_000, 30)], &[(1_000_100, 70)])),
        (lr(H10 + 6 * SEC, 3, 2, 30, 1_001_000, -1), book(&[], &[(1_000_100, 70)])),
        (lr(H10 + 7 * SEC, 7, 0, 0, -1, 0), book(&[], &[(1_000_100, 70)])),
        (lr(H10 + 8 * SEC, 7, 0, 0, 1, 0), book(&[], &[(1_000_100, 70)])),
        (lr(57_600 * SEC, 6, 0, 500, 1_000_300, 0), book(&[], &[(1_000_100, 70)])),
    ];
    assert_eq!(got, want);
    let ig = &d.integrity;
    assert!(ig.clean(), "{ig:?}");
    assert_eq!((ig.seed_orders, ig.fifo_oldest, ig.fifo_not_oldest, ig.exec_off_best), (0, 2, 0, 0));
    assert_eq!(ig.resting_at_end, 2);
    assert_eq!(ig.lobster_rows, 10);
    assert_eq!(ig.halts.get("H"), Some(&1));
    // trades: E (aggressor buys), C (aggressor sells, at its execution price), P (hidden: its side field is ignored,
    // AS-30; 100.05 is below the mid 100.055, so the aggressor is inferred to sell), cross
    let t: Vec<(&str, Option<&str>, u64, u64, i64)> =
        d.trades.iter().map(|x| (x.kind, x.aggressor, x.visible_qty, x.hidden_qty, x.notional)).collect();
    assert_eq!(
        t,
        vec![
            ("continuous", Some("B"), 20, 0, 20 * 1_001_000),
            ("continuous", Some("S"), 10, 0, 10 * 1_000_200),
            ("continuous", Some("S"), 0, 15, 15 * 1_000_500),
            ("cross", None, 500, 0, 500 * 1_000_300),
        ]
    );
    let g1: &TradeRow = &d.trades[0];
    assert_eq!(
        (g1.pre_bid, g1.pre_ask, g1.post_ask),
        (Some((1_000_000, 100)), Some((1_001_000, 50)), Some((1_001_000, 30)))
    );
}

/// D-3: an execution of an order the book does not know is an integrity failure, never a seed.
#[test]
fn d03_unknown_reference_is_counted_not_seeded() {
    let out = scratch("d03");
    let data = b::frame(&[
        b::directory(7, SEC, "AMD", 100),
        b::exec(7, H10, 999, 10, 1),
        b::cancel(7, H10, 998, 5),
        b::add(7, H10, 1, b'B', 10, "AMD", 1_000_000, None),
        b::add(7, H10, 1, b'B', 10, "AMD", 1_000_000, None),
    ]);
    let mut d = &data[..];
    ingest::ingest(&mut d, &["AMD".to_string()], &out, 1000).unwrap();
    let r = replay::replay_day(&out.join("AMD.arrow"), None, false, true).unwrap();
    assert_eq!(r.integrity.unknown_ref.get("E"), Some(&1));
    assert_eq!(r.integrity.unknown_ref.get("X"), Some(&1));
    assert_eq!(r.integrity.duplicate_add, 1);
    assert_eq!(r.integrity.seed_orders, 0);
    assert!(!r.integrity.clean());
}
