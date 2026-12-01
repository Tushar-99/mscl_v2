//! Run a kernel simulation with test traffic (PoissonNoise background + ChaosAgents) and print one JSON line:
//! event-log SHA-256 (T-13 cross-machine check) and kernel throughput (EXP-13 kernel overhead).
//!
//! Usage: mscl-sim SEED SECONDS [BG_RATE=20000] [N_AGENTS=4] [SUB=mbo|mbp10|l1|none] [LATENCY=colo_typical] [--no-hash]
//!
//! The traffic is a test stand-in, not a calibrated model (Stage 7).

use mscl_core::*;
use mscl_kernel::latency::LatencyProfile;
use mscl_kernel::rng::streams;
use mscl_kernel::testkit::{ChaosAgent, PoissonNoise};
use mscl_kernel::*;
use mscl_profile::Profile;
use std::cell::RefCell;
use std::rc::Rc;
use std::time::Instant;

struct Hasher(Rc<RefCell<HashRecorder>>);
impl Recorder for Hasher {
    fn arrival(&mut self, t: TsNs, s: u32, m: &Inbound) {
        self.0.borrow_mut().arrival(t, s, m)
    }
    fn engine(&mut self, e: &[Envelope]) {
        self.0.borrow_mut().engine(e)
    }
    fn delivery(&mut self, o: OwnerId, t: TsNs, e: TsNs, k: DeliveryKind, n: usize) {
        self.0.borrow_mut().delivery(o, t, e, k, n)
    }
    fn action(&mut self, o: OwnerId, a: TsNs, b: TsNs, c: TsNs, x: &Action) {
        self.0.borrow_mut().action(o, a, b, c, x)
    }
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let no_hash = args.iter().any(|a| a == "--no-hash");
    let pos: Vec<&String> = args.iter().filter(|a| !a.starts_with("--")).collect();
    let seed: u64 = pos.first().map(|s| s.parse().unwrap()).unwrap_or(2026);
    let seconds: i64 = pos.get(1).map(|s| s.parse().unwrap()).unwrap_or(60);
    let rate: f64 = pos.get(2).map(|s| s.parse().unwrap()).unwrap_or(20_000.0);
    let n_agents: usize = pos.get(3).map(|s| s.parse().unwrap()).unwrap_or(4);
    let sub = match pos.get(4).map(|s| s.as_str()).unwrap_or("mbo") {
        "mbo" => Subscription::Mbo,
        "mbp10" => Subscription::Mbp { depth: 10 },
        "l1" => Subscription::L1,
        "none" => Subscription::None,
        s => panic!("unknown subscription {s}"),
    };
    let lat = LatencyProfile::builtin(pos.get(5).map(|s| s.as_str()).unwrap_or("colo_typical")).unwrap();

    const T0: TsNs = 34_200_000_000_000;
    const CENTER: Price = 1_000_000;
    let mut sim = Sim::new(Profile::nasdaq_equity(), SimConfig { seed, run: 0, start_ns: T0, first_order_id: 1 });
    let k = sim.key();
    let nz = PoissonNoise::new(k.stream(streams::LA_ARRIVALS, 0), k.stream(streams::LA_MARKS, 0), rate, CENTER);
    sim.add_background(Box::new(nz));
    for _ in 0..n_agents {
        let a = ChaosAgent::new(1_000_000.0, CENTER, 100, 0.2, false);
        sim.add_agent(Box::new(a), AgentCfg { latency: lat.clone(), sub });
    }
    let hasher = Rc::new(RefCell::new(HashRecorder::default()));
    if !no_hash {
        sim.set_recorder(Box::new(Hasher(hasher.clone())));
    }
    let t = Instant::now();
    sim.run_until(T0 + seconds * 1_000_000_000);
    sim.finish();
    let wall = t.elapsed().as_secs_f64();
    let st = &sim.stats;
    let out = serde_json::json!({
        "seed": seed, "seconds": seconds, "bg_rate": rate, "n_agents": n_agents, "sub": format!("{sub:?}"),
        "latency": lat.name, "hash": if no_hash { serde_json::Value::Null } else { hasher.borrow().hex().into() },
        "records": hasher.borrow().records, "kernel": st, "engine": sim.engine().stats,
        "resting_end": sim.engine().book().len(), "wall_s": wall,
        "kernel_events_per_s": st.events as f64 / wall, "arrivals_per_s": st.arrivals as f64 / wall,
        "sim_seconds_per_wall_second": seconds as f64 / wall,
    });
    println!("{out}");
}
