//! Write a deterministic random inbound stream (JSONL) for differential testing.
//!
//! Usage: mscl-gen SEED N [center] [width_ticks] [--no-edge] [--no-sessions] [--profile P.json] > stream.jsonl

use mscl_engine::testgen::{GenCfg, StreamGen};
use mscl_profile::Profile;
use std::io::{BufWriter, Write};

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let pos: Vec<&String> = args.iter().skip(1).filter(|a| !a.starts_with("--")).collect();
    let seed: u64 = pos.first().map(|s| s.parse().expect("seed")).unwrap_or(1);
    let n: usize = pos.get(1).map(|s| s.parse().expect("n")).unwrap_or(10_000);
    let mut cfg = GenCfg::default();
    if let Some(c) = pos.get(2) {
        cfg.center = c.parse().expect("center");
    }
    if let Some(w) = pos.get(3) {
        cfg.width_ticks = w.parse().expect("width_ticks");
    }
    cfg.edge_cases = !args.iter().any(|a| a == "--no-edge");
    cfg.sessions = !args.iter().any(|a| a == "--no-sessions");
    let profile = match args.iter().position(|a| a == "--profile") {
        Some(i) => Profile::from_json(&std::fs::read_to_string(&args[i + 1]).expect("read profile")).expect("profile"),
        None => Profile::nasdaq_equity(),
    };
    let mut g = StreamGen::new(seed, profile, cfg);
    let mut out = BufWriter::new(std::io::stdout().lock());
    for _ in 0..n {
        serde_json::to_writer(&mut out, &g.next_msg()).unwrap();
        out.write_all(b"\n").unwrap();
    }
    out.flush().unwrap();
}
