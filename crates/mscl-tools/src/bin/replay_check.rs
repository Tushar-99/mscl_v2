//! Replay conformance RC-1 / RC-2 (`matching_engine_specification.md` §9) and replay throughput (EXP-13).
//!
//! For each LOBSTER-format rebuild (`<SYM>_<date>_lob10.npz`, BRACE converter), every message is applied to the
//! engine in replay mode and the engine's top 10 displayed levels per side are compared with the converter's
//! published 10-level snapshot after that message.
//!
//! * **Pre-data volume.** The files start at 09:30 while the converter built its book from the start of the day,
//!   so orders resting before 09:30 are unknown. Their volume is *discovered* the first time a price appears in
//!   the published window: the shortfall at that price becomes a seed ahead of all known orders. A shortfall at a
//!   price already seen, any excess volume, or any price mismatch is a **mismatch**.
//! * **RC-2.** For each execution of a known order: was it the oldest known order at its price (first non-seed in
//!   its queue)? This recomputes EV-07 with an independent implementation (EV-07 window: 10:00–15:30).
//! * **Throughput.** A second pass replays the same messages with no checks (pure engine time).
//!
//! Usage: replay-check FILE.npz [FILE.npz ...] > results.jsonl     (one JSON object per file on stdout)

#![allow(clippy::chunks_exact_to_as_chunks)]

use mscl_core::{Price, Qty, Side};
use mscl_engine::{Engine, ReplayMsg};
use mscl_profile::Profile;
use mscl_tools::npz::read_npz;
use serde_json::json;
use std::collections::HashSet as FxHashSet;
use std::path::PathBuf;
use std::time::Instant;

const ASK_D: i64 = 9_999_999_999;
const BID_D: i64 = -9_999_999_999;
const WIN: (f64, f64) = (36_000.0, 55_800.0);

fn msg_of(typ: i64, oid: i64, size: i64, price: i64, dir: i64) -> ReplayMsg {
    let side = if dir == 1 { Side::Buy } else { Side::Sell };
    let (id, qty) = (oid as u64, size.max(0) as Qty);
    match typ {
        1 => ReplayMsg::Add { id, side, price, qty },
        2 => ReplayMsg::Reduce { id, side, price, qty },
        3 => ReplayMsg::Delete { id, side, price, qty },
        4 => ReplayMsg::Execute { id, side, price, qty },
        5 => ReplayMsg::HiddenTrade { side, price, qty },
        _ => ReplayMsg::Nop,
    }
}

fn published(ob: &[i64], side: Side, out: &mut Vec<(Price, Qty)>) {
    out.clear();
    for j in 0..10 {
        let (p, s) = match side {
            Side::Sell => (ob[4 * j], ob[4 * j + 1]),
            Side::Buy => (ob[4 * j + 2], ob[4 * j + 3]),
        };
        if p != ASK_D && p != BID_D && s > 0 {
            out.push((p, s as Qty));
        }
    }
}

fn check_file(path: &std::path::Path) -> Result<serde_json::Value, String> {
    let t_load = Instant::now();
    let mut z = read_npz(path, &["time", "type", "oid", "size", "price", "dir", "ob"])?;
    let time = z["time"].to_f64()?;
    let typ = z["type"].to_i64()?;
    let oid = z["oid"].to_i64()?;
    let size = z["size"].to_i64()?;
    let price = z["price"].to_i64()?;
    let dir = z["dir"].to_i64()?;
    let n = time.len();
    // the 40-column snapshot array stays as raw little-endian bytes (halves peak memory on 16 M-row days)
    let ob_arr = z.remove("ob").unwrap();
    drop(z);
    if ob_arr.shape != vec![n, 40] || ob_arr.descr != "<i8" {
        return Err(format!("unexpected ob array {:?} {}", ob_arr.shape, ob_arr.descr));
    }
    let ob_bytes = ob_arr.data;
    let load_secs = t_load.elapsed().as_secs_f64();
    let ts: Vec<i64> = time.iter().map(|t| (t * 1e9).round() as i64).collect();
    let msgs: Vec<ReplayMsg> = (0..n).map(|i| msg_of(typ[i], oid[i], size[i], price[i], dir[i])).collect();

    // ---------------------------------------------------------------- pass 1: conformance
    let mut e = Engine::new(Profile::nasdaq_equity());
    let mut seen: [FxHashSet<Price>; 2] = [FxHashSet::default(), FxHashSet::default()];
    let (mut ours, mut pub_) = (Vec::with_capacity(10), Vec::with_capacity(10));
    let (mut mismatch_rows, mut discover_rows, mut discover_qty, mut late_seed_rows) = (0u64, 0u64, 0u64, 0u64);
    let mut first_mismatches = Vec::new();
    let mut fifo = [[0u64; 3]; 2]; // [all, window] x [head, not head, unknown]
    let mut type_counts = [0u64; 8];
    let t1 = Instant::now();
    for i in 0..n {
        type_counts[(typ[i].clamp(0, 7)) as usize] += 1;
        let in_win = time[i] >= WIN.0 && time[i] < WIN.1;
        if let ReplayMsg::Execute { id, side, price, .. } = msgs[i] {
            let k = match e.book().get(id) {
                Some(idx) => {
                    let class = e.book().node(idx).class;
                    if e.book().first_nonseed(side, price, class) == Some(idx) {
                        0
                    } else {
                        1
                    }
                }
                None => 2,
            };
            fifo[0][k] += 1;
            if in_win {
                fifo[1][k] += 1;
            }
        }
        // unknown-id message at a price already seen: the seed must already hold the volume
        if let ReplayMsg::Reduce { id, side, price, qty }
        | ReplayMsg::Delete { id, side, price, qty }
        | ReplayMsg::Execute { id, side, price, qty } = msgs[i]
        {
            if e.book().get(id).is_none() && seen[side.idx()].contains(&price) {
                let have = e.seed_at(side, price).map_or(0, |s| e.book().node(s).disp);
                if have < qty {
                    late_seed_rows += 1;
                }
            }
        }
        e.replay(ts[i], &msgs[i]);
        let mut row = [0i64; 40];
        for (j, c) in ob_bytes[320 * i..320 * i + 320].chunks_exact(8).enumerate() {
            row[j] = i64::from_le_bytes(c.try_into().unwrap());
        }
        let row = &row[..];
        let mut ok = true;
        for side in [Side::Sell, Side::Buy] {
            e.book().top_displayed(side, 10, &mut ours);
            published(row, side, &mut pub_);
            if ours != pub_ {
                ok = false;
            }
        }
        if !ok {
            // discovery: shortfall at prices never seen before in the published window
            let mut discovered = false;
            for side in [Side::Sell, Side::Buy] {
                published(row, side, &mut pub_);
                for &(p, s) in &pub_ {
                    if seen[side.idx()].contains(&p) {
                        continue;
                    }
                    let have = e.book().level(side, p).map_or(0, |l| l.disp);
                    if s > have {
                        e.seed_front(side, p, s - have);
                        discover_qty += s - have;
                        discovered = true;
                    }
                }
            }
            ok = true;
            for side in [Side::Sell, Side::Buy] {
                e.book().top_displayed(side, 10, &mut ours);
                published(row, side, &mut pub_);
                if ours != pub_ {
                    ok = false;
                    if first_mismatches.len() < 5 {
                        first_mismatches.push(json!({
                            "row": i, "time": time[i], "type": typ[i], "oid": oid[i], "side": format!("{side:?}"),
                            "ours": ours.clone(), "published": pub_.clone()
                        }));
                    }
                }
            }
            if ok && discovered {
                discover_rows += 1;
            } else if !ok {
                mismatch_rows += 1;
            }
        }
        for side in [Side::Sell, Side::Buy] {
            published(row, side, &mut pub_);
            for &(p, _) in &pub_ {
                seen[side.idx()].insert(p);
            }
        }
        if i % 500_000 == 0 {
            e.book().check_invariants().map_err(|err| format!("row {i}: {err}"))?;
        }
    }
    e.book().check_invariants().map_err(|err| format!("end: {err}"))?;
    let check_secs = t1.elapsed().as_secs_f64();
    let stats = e.stats.clone();

    // ---------------------------------------------------------------- pass 2: replay throughput (no checks)
    let mut best = f64::INFINITY;
    for _ in 0..3 {
        let mut e2 = Engine::new(Profile::nasdaq_equity());
        let t2 = Instant::now();
        let mut ev = 0usize;
        for i in 0..n {
            ev += e2.replay(ts[i], &msgs[i]).len();
        }
        std::hint::black_box(ev);
        best = best.min(t2.elapsed().as_secs_f64());
    }

    let fifo_json = |f: [u64; 3]| {
        json!({"exec_head_of_known_queue": f[0], "exec_not_head": f[1], "exec_unknown_order": f[2],
               "share_fifo_consistent": f[0] as f64 / ((f[0] + f[1]).max(1)) as f64})
    };
    Ok(json!({
        "file": path.file_name().unwrap().to_string_lossy(),
        "rows": n,
        "rc1_mismatch_rows": mismatch_rows,
        "rc1_discovery_rows": discover_rows,
        "rc1_discovered_qty": discover_qty,
        "late_seed_rows": late_seed_rows,
        "replay_anomalies": stats.replay_anomalies,
        "seed_orders": stats.seed_orders,
        "seeded_qty_total": stats.seeded_qty,
        "first_mismatches": first_mismatches,
        "rc2_fifo_all": fifo_json(fifo[0]),
        "rc2_fifo_window_10_1530": fifo_json(fifo[1]),
        "type_counts": type_counts,
        "load_secs": load_secs,
        "check_secs": check_secs,
        "replay_secs": best,
        "replay_msgs_per_sec": n as f64 / best,
    }))
}

fn main() {
    let files: Vec<PathBuf> = std::env::args().skip(1).map(PathBuf::from).collect();
    if files.is_empty() {
        eprintln!("usage: replay-check FILE.npz [FILE.npz ...]");
        std::process::exit(2);
    }
    let mut failed = 0;
    for f in &files {
        match check_file(f) {
            Ok(v) => {
                eprintln!(
                    "{}: rows {} mismatch {} discovery {} late-seed {} anomalies {} FIFO(win) {:.4} replay {:.2} M msg/s",
                    v["file"].as_str().unwrap_or(""),
                    v["rows"],
                    v["rc1_mismatch_rows"],
                    v["rc1_discovery_rows"],
                    v["late_seed_rows"],
                    v["replay_anomalies"],
                    v["rc2_fifo_window_10_1530"]["share_fifo_consistent"].as_f64().unwrap_or(f64::NAN),
                    v["replay_msgs_per_sec"].as_f64().unwrap_or(0.0) / 1e6
                );
                println!("{v}");
            }
            Err(err) => {
                failed += 1;
                eprintln!("{}: ERROR {err}", f.display());
                println!("{}", json!({"file": f.file_name().unwrap().to_string_lossy(), "error": err}));
            }
        }
    }
    if failed > 0 {
        std::process::exit(1);
    }
}
