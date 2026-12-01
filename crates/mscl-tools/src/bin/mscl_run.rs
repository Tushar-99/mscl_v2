//! Run the engine over a JSONL stream of timed inbound messages and write the outbound envelopes as JSONL.
//! Used for differential testing against the Python reference engine (same input → identical output).
//!
//! Usage: mscl-run [--profile PROFILE.json] < stream.jsonl > events.jsonl

use mscl_core::TimedInbound;
use mscl_engine::Engine;
use mscl_profile::Profile;
use std::io::{BufRead, BufWriter, Write};

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let profile = match args.iter().position(|a| a == "--profile") {
        Some(i) => {
            let s = std::fs::read_to_string(&args[i + 1]).expect("read profile");
            Profile::from_json(&s).expect("valid profile")
        }
        None => Profile::nasdaq_equity(),
    };
    let mut e = Engine::new(profile);
    let stdin = std::io::stdin();
    let mut out = BufWriter::new(std::io::stdout().lock());
    for (k, line) in stdin.lock().lines().enumerate() {
        let line = line.expect("read line");
        if line.trim().is_empty() {
            continue;
        }
        let m: TimedInbound = serde_json::from_str(&line).unwrap_or_else(|err| panic!("line {}: {err}", k + 1));
        for env in e.process(m.ts, &m.msg) {
            serde_json::to_writer(&mut out, env).unwrap();
            out.write_all(b"\n").unwrap();
        }
    }
    out.flush().unwrap();
}
