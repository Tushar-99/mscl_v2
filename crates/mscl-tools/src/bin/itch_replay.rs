//! Pipeline steps 2–5 for one ingested symbol-day: replay from the feed start; integrity report; trades table;
//! optional LOBSTER CSV export; optional row-by-row comparison with a BRACE rebuild (`<SYM>_<date>_lob10.npz`).
//!
//! Usage: itch-replay DAY_DIR SYM [--brace NPZ] [--lobster-csv DIR] [--no-trades] [--m2-check]
//! `--m2-check` also replays through `Engine::replay_m2` and counts any difference from pure replay.
//! Writes DAY_DIR/<SYM>.integrity.json and DAY_DIR/<SYM>.trades.arrow; prints one JSON line.
//! Exit status 1 when integrity is not clean or the BRACE comparison finds a difference.

use mscl_data::export::{write_trades, LobsterCsv};
use mscl_data::replay::{replay_day, Book10, LobsterRow};
use mscl_tools::npz::read_npz;
use std::path::{Path, PathBuf};
use std::time::Instant;

struct Brace {
    time: Vec<f64>,
    typ: Vec<i64>,
    oid: Vec<i64>,
    size: Vec<i64>,
    price: Vec<i64>,
    dir: Vec<i64>,
    ob: Vec<u8>,
    k: usize,
    mismatches: u64,
    first: Option<String>,
}

impl Brace {
    fn load(p: &Path) -> Self {
        let mut z =
            read_npz(p, &["time", "type", "oid", "size", "price", "dir", "ob"]).unwrap_or_else(|e| panic!("{e}"));
        let ob = z.remove("ob").unwrap();
        assert_eq!(ob.descr, "<i8");
        Brace {
            time: z["time"].to_f64().unwrap(),
            typ: z["type"].to_i64().unwrap(),
            oid: z["oid"].to_i64().unwrap(),
            size: z["size"].to_i64().unwrap(),
            price: z["price"].to_i64().unwrap(),
            dir: z["dir"].to_i64().unwrap(),
            ob: ob.data,
            k: 0,
            mismatches: 0,
            first: None,
        }
    }
    fn check(&mut self, r: &LobsterRow, b: &Book10) {
        let k = self.k;
        self.k += 1;
        if k >= self.time.len() {
            self.mismatches += 1;
            self.first.get_or_insert_with(|| format!("extra row {k}: {r:?}"));
            return;
        }
        let ob: Vec<i64> =
            self.ob[k * 320..(k + 1) * 320].as_chunks::<8>().0.iter().map(|c| i64::from_le_bytes(*c)).collect();
        let mine = (r.ts as f64 / 1e9, r.typ as i64, r.oid, r.size, r.price, r.dir as i64);
        let theirs = (self.time[k], self.typ[k], self.oid[k], self.size[k], self.price[k], self.dir[k]);
        if mine != theirs || ob[..] != b[..] {
            self.mismatches += 1;
            self.first.get_or_insert_with(|| {
                format!("row {k}: mine {mine:?} book {:?} vs BRACE {theirs:?} book {:?}", &b[..8], &ob[..8])
            });
        }
    }
}

fn main() {
    let a: Vec<String> = std::env::args().skip(1).collect();
    if a.len() < 2 {
        eprintln!("usage: itch-replay DAY_DIR SYM [--brace NPZ] [--lobster-csv DIR] [--no-trades]");
        std::process::exit(2);
    }
    let (day, sym) = (PathBuf::from(&a[0]), a[1].clone());
    let opt = |k: &str| a.iter().position(|x| x == k).map(|i| a[i + 1].clone());
    let date = day.file_name().unwrap().to_string_lossy().into_owned();
    let mut brace = opt("--brace").map(|p| Brace::load(Path::new(&p)));
    let mut csv = opt("--lobster-csv").map(|d| LobsterCsv::create(Path::new(&d), &sym, &date).unwrap());
    let want_trades = !a.iter().any(|x| x == "--no-trades");
    let m2_check = a.iter().any(|x| x == "--m2-check");
    let t = Instant::now();
    let mut sink = |r: &LobsterRow, b: &Book10| -> Result<(), String> {
        if let Some(br) = brace.as_mut() {
            br.check(r, b);
        }
        if let Some(c) = csv.as_mut() {
            c.write(r, b)?;
        }
        Ok(())
    };
    let need_rows = a.iter().any(|x| x == "--brace" || x == "--lobster-csv");
    let d = replay_day(
        &day.join(format!("{sym}.arrow")),
        if need_rows { Some(&mut sink) } else { None },
        want_trades,
        m2_check,
    )
    .unwrap_or_else(|e| panic!("{e}"));
    if want_trades {
        write_trades(&day.join(format!("{sym}.trades.arrow")), &d.trades).unwrap();
    }
    let csv_rows = csv.map(|c| c.finish().unwrap());
    let cmp = brace.map(|b| {
        let missing = b.time.len().saturating_sub(b.k) as u64;
        serde_json::json!({"brace_rows": b.time.len(), "compared": b.k, "mismatches": b.mismatches + missing,
            "missing_rows": missing, "first_mismatch": b.first})
    });
    let ok_cmp = cmp.as_ref().is_none_or(|c| c["mismatches"] == 0);
    let out = serde_json::json!({
        "symbol": sym, "date": date, "integrity": d.integrity, "clean": d.integrity.clean(),
        "trades": d.trades.len(), "engine": d.engine, "brace": cmp, "lobster_csv_rows": csv_rows,
        "seconds": t.elapsed().as_secs_f64(),
    });
    std::fs::write(day.join(format!("{sym}.integrity.json")), serde_json::to_string_pretty(&out).unwrap() + "\n")
        .unwrap();
    println!("{out}");
    if !(d.integrity.clean() && ok_cmp) {
        std::process::exit(1);
    }
}
