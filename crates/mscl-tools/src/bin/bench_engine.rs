//! Matching-mode throughput (EXP-13, engine only): pre-generate a random stream in memory, then time
//! `Engine::process` over it. Reports inbound messages/s and outbound events/s per core.
//!
//! Usage: bench-engine [N] [width_ticks]

use mscl_engine::testgen::{GenCfg, StreamGen};
use mscl_engine::Engine;
use mscl_profile::Profile;
use std::time::Instant;

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let n: usize = args.get(1).map(|s| s.parse().unwrap()).unwrap_or(5_000_000);
    let width: i64 = args.get(2).map(|s| s.parse().unwrap()).unwrap_or(10);
    for (name, cfg) in [
        (
            "clean (no edge cases, no sessions)",
            GenCfg { edge_cases: false, sessions: false, width_ticks: width, ..GenCfg::default() },
        ),
        ("fuzz mix (edge cases, sessions)", GenCfg { width_ticks: width, ..GenCfg::default() }),
    ] {
        let p = Profile::nasdaq_equity();
        let mut g = StreamGen::new(2026, p.clone(), cfg);
        let msgs: Vec<_> = (0..n).map(|_| g.next_msg()).collect();
        let mut best = f64::INFINITY;
        let (mut events, mut trades, mut resting) = (0u64, 0u64, 0usize);
        for _ in 0..3 {
            let mut e = Engine::new(p.clone());
            let t = Instant::now();
            let mut ev = 0u64;
            for m in &msgs {
                ev += e.process(m.ts, &m.msg).len() as u64;
            }
            let dt = t.elapsed().as_secs_f64();
            if dt < best {
                best = dt;
                events = ev;
                trades = e.stats.trades;
                resting = e.book().len();
            }
        }
        println!(
            "{name}: {n} msgs in {best:.3} s -> {:.2} M msg/s, {:.2} M events/s; trades {trades}, resting at end {resting}",
            n as f64 / best / 1e6,
            events as f64 / best / 1e6
        );
    }
}
