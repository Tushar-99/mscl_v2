//! Behavioural tests of the agent layers (A-1 … A-4): the market maker's GLFT quotes, inventory limit and withdrawal,
//! the executor's schedules, determinism. The market around them is the kernel's chaos agent (random limit, market
//! and cancel orders around a centre price), so the tests need no data.

use mscl_agents::*;
use mscl_core::*;
use mscl_kernel::latency::LatencyProfile;
use mscl_kernel::testkit::ChaosAgent;
use mscl_kernel::*;
use mscl_profile::Profile;

const MID: Price = 1_000_000;
const T0: TsNs = 34_200_000_000_000;
const TICK: Price = 100;

fn mm_params() -> MarketMakerParams {
    MarketMakerParams {
        gamma: 0.1,
        kappa: 5.0,
        a: 1.0,
        sigma: 0.4,
        adverse: 0.0,
        lot: 100,
        q_max: 5,
        requote_ticks: 1.0,
        min_life_s: 0.01,
        max_life_s: 2.0,
        withdraw_q: 100,
        withdraw_vol: 1e9,
        vol_window_s: 5.0,
        recover_s: 10.0,
        tick: TICK,
    }
}

fn exec_params() -> ExecutorParams {
    ExecutorParams {
        rate: 0.05,
        size_min: 500.0,
        tail: 1.5,
        size_cap: 5_000.0,
        participation: 0.1,
        participation_sd: 0.0,
        check_s: 1.0,
        child_min: 100,
        passive_prob: 0.5,
        passive_s: 3.0,
        after_s: vec![10.0],
    }
}

/// A chaos market plus the configured agents for `secs` seconds; returns the installed handles.
fn run(cfg: &AgentsConfig, seed: u64, secs: i64) -> Installed {
    let mut sim = Sim::new(Profile::nasdaq_equity(), SimConfig { seed, run: 0, start_ns: T0, first_order_id: 1 });
    for _ in 0..3 {
        let chaos = ChaosAgent::new(20_000_000.0, MID, 100, 0.05, false);
        sim.add_agent(
            Box::new(chaos),
            AgentCfg { latency: LatencyProfile::builtin("colo_typical").unwrap(), sub: Subscription::Mbo },
        );
    }
    let h = install(cfg, &mut sim).unwrap();
    sim.run_until(T0 + secs * 1_000_000_000);
    sim.finish();
    sim.engine().check_invariants().unwrap();
    h
}

#[test]
fn a01_glft_quotes() {
    let mm = MarketMaker::new(mm_params());
    let (b0, a0) = mm.half_spreads(0);
    assert!((b0 - a0).abs() < 1e-12, "symmetric at zero inventory");
    let (b1, a1) = mm.half_spreads(2);
    assert!(b1 > b0 && a1 < a0, "long inventory: bid further, ask closer");
    let (bm, am) = mm.half_spreads(-2);
    assert!(bm < b0 && am > a0, "short inventory: the reverse");
    let wide = MarketMaker::new(MarketMakerParams { sigma: 1.6, ..mm_params() });
    let (bw, _) = wide.half_spreads(2);
    assert!(bw - wide.half_spreads(0).0 > b1 - b0, "skew grows with volatility");
    let adv = MarketMaker::new(MarketMakerParams { adverse: 1.5, ..mm_params() });
    for q in [-2, 0, 2] {
        let (b, a) = mm.half_spreads(q);
        let (ba, aa) = adv.half_spreads(q);
        assert!((ba - b - 1.5).abs() < 1e-12 && (aa - a - 1.5).abs() < 1e-12, "the premium shifts both half-spreads");
    }
}

#[test]
fn a02_market_maker_limits_and_withdrawal() {
    let cfg = AgentsConfig {
        market_makers: vec![Group { count: 1, latency: "colo_fast".into(), params: mm_params() }],
        executors: vec![],
        probes: vec![],
    };
    let h = run(&cfg, 7, 600);
    let s = h.market_makers[0].borrow().clone();
    eprintln!("a02: {s:?}");
    assert!(s.requotes > 50 && s.fills > 10, "the market maker quotes and trades");
    // one lot of overshoot is possible: both sides can fill before the next requote
    assert!(s.max_abs_inventory_lots <= mm_params().q_max + 1, "inventory limit");
    // withdrawal: a threshold of two lots (limit five) makes it pull quotes, flatten and re-enter now and then
    let cfg = AgentsConfig {
        market_makers: vec![Group {
            count: 1,
            latency: "colo_fast".into(),
            params: MarketMakerParams { withdraw_q: 2, recover_s: 1.0, ..mm_params() },
        }],
        executors: vec![],
        probes: vec![],
    };
    let h = run(&cfg, 7, 600);
    let w = h.market_makers[0].borrow().clone();
    eprintln!("a02 withdraw: {w:?}");
    assert!(w.withdrawals > 0 && w.withdrawn_s > 0.0, "withdraws when the inventory threshold is crossed");
    assert!(w.flattened > 0, "flattens the excess inventory");
    assert!(w.withdrawn_s < 0.9 * 600.0, "re-enters once flat (not withdrawn for good)");
    assert!(w.fills < s.fills, "fewer fills while withdrawn");
}

#[test]
fn a03_executor_schedules() {
    let cfg = AgentsConfig {
        market_makers: vec![],
        executors: vec![Group { count: 2, latency: "colo_typical".into(), params: exec_params() }],
        probes: vec![],
    };
    let h = run(&cfg, 11, 1800);
    let all: Vec<MetaRecord> = h.metaorders.iter().flat_map(|l| l.borrow().clone()).collect();
    let done: Vec<&MetaRecord> = all.iter().filter(|m| m.end.is_some()).collect();
    eprintln!("a03: {} metaorders, {} completed", all.len(), done.len());
    assert!(done.len() >= 10, "metaorders complete");
    for m in &done {
        assert_eq!(m.executed, m.size, "a completed metaorder executed exactly its size");
        assert!(m.children >= 1);
    }
    // participation: executed / market volume over the metaorder close to the target (children are at least 100
    // shares and wait for the next check, so the realised rate is near, not at, the target)
    let r: Vec<f64> = done
        .iter()
        .filter(|m| m.market_volume > 0)
        .map(|m| m.executed as f64 / m.market_volume as f64 / m.participation)
        .collect();
    let med = {
        let mut v = r.clone();
        v.sort_by(|a, b| a.partial_cmp(b).unwrap());
        v[v.len() / 2]
    };
    eprintln!("a03: realised / target participation, median {med:.2}");
    assert!((0.5..2.0).contains(&med), "participation near its target: {med}");
}

#[test]
fn a04_determinism() {
    let cfg = AgentsConfig {
        market_makers: vec![Group { count: 2, latency: "colo_fast".into(), params: mm_params() }],
        executors: vec![Group { count: 2, latency: "colo_typical".into(), params: exec_params() }],
        probes: vec![],
    };
    let a = run(&cfg, 5, 300).summary();
    let b = run(&cfg, 5, 300).summary();
    assert_eq!(a, b, "same seed, same agents' history");
    let c = run(&cfg, 6, 300).summary();
    assert_ne!(a, c, "another seed, another history");
}

fn probe(dry: bool, buy: bool) -> ProbeParams {
    ProbeParams {
        start_s: 60.0,
        buy,
        size: 3_000,
        horizon_s: 120.0,
        check_s: 2.0,
        child_min: 100,
        record_s: 10.0,
        record_n: 30,
        dry,
    }
}

/// A-5: the impact probe. The dry twin submits nothing, and a run with it equals the run without probes up to the
/// probe's own records (the pairing of protocol 3); the live probe executes its size on schedule and moves the mid
/// its way relative to the paired dry run, which coincides with it before the start.
#[test]
fn a05_impact_probe_pairing() {
    let base = AgentsConfig {
        market_makers: vec![Group { count: 1, latency: "colo_fast".into(), params: mm_params() }],
        executors: vec![Group { count: 1, latency: "colo_typical".into(), params: exec_params() }],
        probes: vec![],
    };
    let none = run(&base, 21, 400).summary();
    let mut sum = [0.0f64; 2];
    for (k, buy) in [true, false].into_iter().enumerate() {
        for seed in 21..27u64 {
            let dry = run(&AgentsConfig { probes: vec![probe(true, buy)], ..base.clone() }, seed, 400);
            let live = run(&AgentsConfig { probes: vec![probe(false, buy)], ..base.clone() }, seed, 400);
            let (d, l) = (dry.probes[0].borrow().clone(), live.probes[0].borrow().clone());
            if seed == 21 {
                let mut s = dry.summary();
                s.as_object_mut().unwrap().insert("probes".into(), serde_json::json!([]));
                assert_eq!(s, none, "the dry probe does not change the run");
            }
            assert_eq!(d.executed, 0);
            assert_eq!(d.children, 0);
            assert_eq!(l.executed, l.size, "the live probe completes");
            assert!(l.end.unwrap() - l.start <= 200 * 1_000_000_000, "on schedule");
            assert_eq!(d.start, l.start);
            assert_eq!(d.mids[0], l.mids[0], "same state at the start");
            assert_eq!(l.mids.len(), 30);
            let e = if buy { 1.0 } else { -1.0 };
            let v: Vec<f64> = (12..30).filter_map(|i| Some(e * (l.mids[i]? - d.mids[i]?))).collect();
            sum[k] += v.iter().sum::<f64>() / v.len().max(1) as f64;
        }
    }
    eprintln!("a05: mean signed impact 120–290 s, buys {:.1} sells {:.1} (price units)", sum[0] / 6.0, sum[1] / 6.0);
    assert!(sum[0] > 0.0 && sum[1] > 0.0, "the probe pushes the mid its way");
}
