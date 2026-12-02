//! M0 generator tests.
//! * M0-1: parameter validation.
//! * M0-2: free run from a scripted two-sided book with a chaos strategy. Counts of adds by side and distance and
//!   market orders by side are within 5 SD of λT; per-order cancel counts are within 5 SD of θ × exposure (the
//!   observer's exact exposure integral); the background never cancels a strategy order; the run is deterministic.
//! * M0-3: common random numbers. A market-data subscriber that never trades leaves the background flow identical
//!   over the whole run; with a trading strategy, the flow is identical until the strategy's first order reaches
//!   the engine.
//! * M0-4: warm start on a real day (PEP, 30 Dec 2019, skipped if absent): M0 continues from the real 09:45 book,
//!   cancels real resting orders, keeps the book valid, and the observer sees no anomaly.

use mscl_core::*;
use mscl_flow::m0::{M0Params, Pmf, M0};
use mscl_flow::observe::*;
use mscl_kernel::latency::LatencyProfile;
use mscl_kernel::rng::{streams, Key};
use mscl_kernel::testkit::ChaosAgent;
use mscl_kernel::*;
use mscl_profile::Profile;
use std::cell::RefCell;
use std::path::Path;
use std::rc::Rc;

const D: usize = 8;
const MID: Price = 1_000_000;

fn params() -> M0Params {
    let mut add = vec![0.0; D + 1];
    let mut can = vec![0.0; D + 1];
    for i in 1..=D {
        add[i] = 6.0 / i as f64;
        can[i] = 0.4 / i as f64;
    }
    M0Params {
        provenance: serde_json::json!({"test": true}),
        add_rate: [add.clone(), add],
        cancel_rate: [can.clone(), can],
        mkt_rate: [0.5, 0.6],
        add_size: Pmf { values: vec![1, 50, 100, 300], probs: vec![0.1, 0.2, 0.6, 0.1] },
        mkt_size: Pmf { values: vec![10, 100], probs: vec![0.5, 0.5] },
    }
}

#[test]
fn m01_validation() {
    let mut p = params();
    assert!(p.validate().is_ok());
    p.cancel_rate[1].pop();
    assert!(p.validate().is_err());
    let mut p = params();
    p.add_rate[0][3] = -1.0;
    assert!(p.validate().is_err());
    let mut p = params();
    p.add_size.probs[0] = 0.5;
    assert!(p.validate().is_err());
    let mut p = params();
    p.mkt_size.values[0] = 0;
    assert!(p.validate().is_err());
}

#[derive(Default)]
struct Watch {
    bg_cancel_rejects: u64,
    bg_cancels_of_foreign: u64,
    owners: rustc_hash::FxHashMap<OrderId, OwnerId>,
    bg_events: Vec<(TsNs, Event)>,
    first_foreign: Option<TsNs>,
}

impl Recorder for Watch {
    fn engine(&mut self, evs: &[Envelope]) {
        for e in evs {
            match e.ev {
                Event::Ack { id, owner } => {
                    self.owners.insert(id, owner);
                    if owner != BACKGROUND_OWNER && self.first_foreign.is_none() {
                        self.first_foreign = Some(e.ts);
                    }
                }
                Event::CancelReject { owner: BACKGROUND_OWNER, .. } => self.bg_cancel_rejects += 1,
                Event::CancelAck { id, owner: BACKGROUND_OWNER, .. }
                    if self.owners.get(&id).is_some_and(|o| *o != BACKGROUND_OWNER) =>
                {
                    self.bg_cancels_of_foreign += 1;
                }
                _ => {}
            }
            if self.first_foreign.is_none() && e.ev.is_public() {
                self.bg_events.push((e.ts, e.ev.clone()));
            }
        }
    }
}

struct Run {
    obs: FlowObserver<VecSink>,
    watch: Watch,
    stats: mscl_flow::m0::M0Stats,
}

struct Silent;
impl Agent for Silent {}

#[derive(Clone, Copy, PartialEq)]
enum Who {
    Nobody,
    Silent,
    Chaos,
}

fn free_run(seed: u64, with_strategy: bool, secs: i64) -> Run {
    free_run_with(seed, if with_strategy { Who::Chaos } else { Who::Nobody }, secs)
}

fn free_run_with(seed: u64, who: Who, secs: i64) -> Run {
    let p = Profile::nasdaq_equity();
    let t0: TsNs = 34_200_000_000_000;
    let t1 = t0 + secs * 1_000_000_000;
    let mut sim = Sim::new(p.clone(), SimConfig { seed, run: 0, start_ns: t0, first_order_id: 1000 });
    // seed book: one background bid and ask so the distances have a reference
    let seed_order = |id, side, price| TimedInbound {
        ts: t0,
        msg: Inbound::New(NewOrder {
            id,
            owner: BACKGROUND_OWNER,
            side,
            ord_type: OrdType::Limit,
            price: Some(price),
            qty: 100,
            display: None,
            tif: Tif::Day,
            post_only: false,
            non_displayed: false,
            elo: false,
            stp: None,
        }),
    };
    sim.add_script(vec![seed_order(1, Side::Buy, MID - 100), seed_order(2, Side::Sell, MID + 100)]);
    let key = Key::new(seed, 0);
    let g = M0::new(params(), key.stream(streams::LA_ARRIVALS, 0), key.stream(streams::LA_MARKS, 0)).unwrap();
    let st = g.stats.clone();
    sim.add_background(Box::new(g));
    let lat = || LatencyProfile::builtin("colo_typical").unwrap();
    match who {
        Who::Chaos => {
            let a = ChaosAgent::new(5_000_000.0, MID, 100, 0.05, false);
            sim.add_agent(Box::new(a), AgentCfg { latency: lat(), sub: Subscription::Mbo });
        }
        Who::Silent => {
            sim.add_agent(Box::new(Silent), AgentCfg { latency: lat(), sub: Subscription::Mbo });
        }
        Who::Nobody => {}
    }
    let cfg = ObsConfig {
        grid_from: t0,
        grid_to: t1,
        grid_step: 1_000_000_000,
        acc_from: t0,
        acc_to: t1,
        near_ticks: 5,
        max_dist: 50,
    };
    let obs = Rc::new(RefCell::new(FlowObserver::new(p, cfg, VecSink::default())));
    let watch = Rc::new(RefCell::new(Watch::default()));
    sim.set_recorder(Box::new(Fanout(vec![Box::new(obs.clone()), Box::new(watch.clone())])));
    sim.run_until(t1);
    sim.finish();
    sim.engine().check_invariants().unwrap();
    drop(sim);
    let mut obs = Rc::try_unwrap(obs).ok().unwrap().into_inner();
    obs.finish(t1);
    let stats = st.borrow().clone();
    Run { obs, watch: Rc::try_unwrap(watch).ok().unwrap().into_inner(), stats }
}

#[test]
fn m02_free_run_rates_ownership_determinism() {
    let secs = 3600;
    let r = free_run(11, true, secs);
    let p = params();
    let f = &r.obs.sink.flow;
    assert_eq!(r.obs.counts.anomalies, 0);
    assert_eq!(r.watch.bg_cancel_rejects, 0, "background cancels must target live background orders");
    assert_eq!(r.watch.bg_cancels_of_foreign, 0, "the background never cancels a strategy order");
    assert!(r.watch.first_foreign.is_some(), "the strategy traded");
    // adds by side and distance from the opposite best (background and strategy adds both appear in the feed, so
    // compare the background's own counters with λT, and the observed table with λT + strategy adds below)
    let t = secs as f64;
    let z = |n: f64, mean: f64| (n - mean) / mean.sqrt().max(1.0);
    for s in 0..2 {
        let n = r.stats.adds[s] as f64;
        let lam: f64 = p.add_rate[s].iter().sum();
        assert!(z(n, lam * t).abs() < 5.0, "adds side {s}: {n} vs {}", lam * t);
        let m = r.stats.mkts[s] as f64;
        assert!(z(m, p.mkt_rate[s] * t).abs() < 5.0, "mkts side {s}: {m} vs {}", p.mkt_rate[s] * t);
    }
    // per-distance adds in the observed table (side +1 = bid)
    for (s, sg) in [(0usize, 1i8), (1, -1)] {
        for (i, rate) in p.add_rate[s].iter().enumerate().skip(1) {
            let n = f.iter().filter(|x| x.kind == ADD && x.side == sg && x.dopp == Some(i as i32)).count() as f64;
            let mean = rate * t;
            // the strategy adds a little near the touch; allow it on the high side only
            assert!(z(n, mean) > -5.0, "adds side {s} dist {i}: {n} vs {mean}");
        }
    }
    // cancels: per-order rate × exposure (all orders, strategy orders included in the exposure, so the observed
    // background cancels are compared with θ × exposure as an upper bound and checked without the strategy below)
    let r0 = free_run(12, false, secs);
    let f0 = &r0.obs.sink.flow;
    let x = &r0.obs.exposure;
    for (s, sg) in [(0usize, 1i8), (1, -1)] {
        for i in 1..=D {
            let n = f0.iter().filter(|x| x.kind == CANCEL && x.side == sg && x.dopp == Some(i as i32)).count() as f64;
            let mean = p.cancel_rate[s][i] * x.orders[s][i];
            if mean > 50.0 {
                assert!(z(n, mean).abs() < 5.0, "cancels side {s} dist {i}: {n} vs {mean}");
            }
        }
    }
    // determinism
    let again = free_run(11, true, secs);
    assert_eq!(r.obs.sink.flow, again.obs.sink.flow);
    assert_eq!(r.obs.sink.orders, again.obs.sink.orders);
    eprintln!("m02: {:?}; flow rows {:?}", r.stats, r.obs.counts.rows);
}

#[test]
fn m03_common_random_numbers() {
    let a = free_run(21, false, 600);
    let s = free_run_with(21, Who::Silent, 600);
    assert!(a.watch.bg_events.len() > 10_000);
    assert_eq!(a.watch.bg_events, s.watch.bg_events, "a silent subscriber changed the background flow");
    assert_eq!(a.obs.sink.flow, s.obs.sink.flow);
    let b = free_run(21, true, 600);
    let cut = b.watch.first_foreign.unwrap();
    let pre_a: Vec<_> = a.watch.bg_events.iter().filter(|(t, _)| *t < cut).collect();
    let pre_b: Vec<_> = b.watch.bg_events.iter().filter(|(t, _)| *t < cut).collect();
    assert_eq!(pre_a, pre_b);
    // the background's event count over the run differs only through the state (cancel intensity), so the add and
    // market-order counts stay close
    let (na, nb) = (a.stats.adds[0] + a.stats.adds[1], b.stats.adds[0] + b.stats.adds[1]);
    assert!((na as f64 - nb as f64).abs() < 0.05 * na as f64, "{na} vs {nb}");
}

#[test]
fn m04_warm_start_on_real_day() {
    let f = Path::new(env!("CARGO_MANIFEST_DIR")).join("../../data/nasdaq/itch/2019-12-30/PEP.arrow");
    if !f.exists() {
        eprintln!("skipped: {} not found", f.display());
        return;
    }
    let t0: TsNs = T_0945;
    let t1 = t0 + 20 * 60 * 1_000_000_000;
    let p = Profile::nasdaq_equity();
    let mut sim = Sim::new(p.clone(), SimConfig { seed: 5, run: 0, start_ns: 0, first_order_id: 1 });
    sim.add_replay(Box::new(mscl_data::source::ItchSource::open(&f, Some(t0 - 1)).unwrap()));
    sim.set_warm_start(t0);
    let key = Key::new(5, 0);
    let mut pr = params();
    pr.add_rate =
        [pr.add_rate[0].iter().map(|x| x / 10.0).collect(), pr.add_rate[1].iter().map(|x| x / 10.0).collect()];
    let g = M0::new(pr, key.stream(streams::LA_ARRIVALS, 0), key.stream(streams::LA_MARKS, 0)).unwrap();
    let st = g.stats.clone();
    sim.add_background(Box::new(g));
    let cfg = ObsConfig { acc_from: t0, acc_to: t1, ..ObsConfig::default() };
    let obs = Rc::new(RefCell::new(FlowObserver::new(p, cfg, VecSink::default())));
    sim.set_recorder(Box::new(obs.clone()));
    sim.run_until(t1);
    sim.finish();
    sim.engine().check_invariants().unwrap();
    drop(sim);
    let mut obs = Rc::try_unwrap(obs).ok().unwrap().into_inner();
    obs.finish(t1);
    assert_eq!(obs.counts.anomalies, 0);
    let st = st.borrow();
    assert!(st.cancels[0] + st.cancels[1] > 100 && st.adds[0] + st.adds[1] > 100, "{st:?}");
    // real orders (born before the observer's window, ids far below the kernel's) are cancelled by M0 too
    let real_cancelled = obs
        .sink
        .orders
        .iter()
        .filter(|o| o.end == END_CANCEL && o.end_ts >= t0 && o.birth.is_some_and(|b| b < t0))
        .count();
    assert!(real_cancelled > 10, "{real_cancelled}");
}
