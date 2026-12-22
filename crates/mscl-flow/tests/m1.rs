//! M1 generator tests. Every intensity of the simulation is checked against its exact compensator computed from the
//! flow observer's tables, i.e. the same sufficient statistics the estimator (`calib/m1.py`) uses.
//! * M1-1: parameter validation.
//! * M1-2: free run (1 h, two season bins). ADD and MKT counts by side equal ∫ μ(x_t) s(t) dt over the observed
//!   states; cancels of the population equal Σ h_P × (age-bin exposure) + Σ h_R × (drift exposure); planned and
//!   reactive counts match their own compensators; the replace share matches its probability; ADD offsets follow the
//!   truncated law; no background cancel is rejected; the run is deterministic.
//! * M1-3: common random numbers and ownership: a silent subscriber leaves the flow identical; with a trading strategy
//!   it is identical until the strategy's first order, and the background never cancels a strategy order.
//! * M1-4: hidden adds arrive at their rate, rest behind or inside the displayed quotes and execute as hidden trades.
//! * M1-5: warm start on a real day (PEP, 30 Dec 2019; skipped if absent): resting real orders of the population are
//!   adopted, deep quotes are left alone, real orders are cancelled, the feed stays clean.
//! * M1-6: the planned-lifetime inversion reproduces the survival function exp(−H(a)), also from a given age.
//! * M1-13: refill of cleared levels, the level-formation burst and its hits (EV-19, EV-20, EV-21).

use mscl_core::*;
use mscl_flow::m0::Pmf;
use mscl_flow::m1::*;
use mscl_flow::observe::*;
use mscl_kernel::latency::LatencyProfile;
use mscl_kernel::rng::{streams, u01, Key};
use mscl_kernel::testkit::ChaosAgent;
use mscl_kernel::*;
use mscl_profile::Profile;
use std::cell::RefCell;
use std::path::Path;
use std::rc::Rc;

const MID: Price = 1_000_000;
const T0: TsNs = 34_200_000_000_000;
const SEED_OWNER: OwnerId = 77;
const NS: f64 = 1e-9;

fn params() -> M1Params {
    let queue_edges = vec![100, 300, 600, 1000];
    let nc = (PROPOSAL_SPREAD_EDGES.len() + 2) * 25;
    let (mut add, mut mkt) = ([vec![0.0; nc], vec![0.0; nc]], [vec![0.0; nc], vec![0.0; nc]]);
    for c in 0..nc {
        let (sb, qb, qa) = ((c / 25) as f64, ((c / 5) % 5) as f64, (c % 5) as f64);
        add[0][c] = 12.0 * (1.0 + 0.3 * sb) / (1.0 + 0.5 * qb);
        add[1][c] = 12.0 * (1.0 + 0.3 * sb) / (1.0 + 0.5 * qa);
        mkt[0][c] = 0.4 + 0.3 * qa;
        mkt[1][c] = 0.4 + 0.3 * qb;
    }
    let base = [30.0, 5.0, 1.0, 0.3, 0.1, 0.03, 0.02];
    let nb = 5;
    let planned: Vec<Vec<f64>> = (0..2 * nb)
        .map(|cls| {
            let f = (1.0 + 0.2 * (cls % nb) as f64) * if cls >= nb { 2.0 } else { 1.0 };
            base.iter().map(|h| h * f).collect()
        })
        .collect();
    M1Params {
        provenance: serde_json::json!({"test": true}),
        queue_edges,
        spread_edges: PROPOSAL_SPREAD_EDGES.to_vec(),
        season: Season {
            from: T0,
            step: 1800 * 1_000_000_000,
            add: [vec![0.8, 1.2], vec![0.8, 1.2]],
            mkt: [vec![1.2, 0.8], vec![1.2, 0.8]],
            hadd: [vec![1.0, 1.0], vec![1.0, 1.0]],
        },
        add_rate: add,
        mkt_rate: mkt,
        off_lo: -3,
        off_probs: [
            vec![0.05, 0.08, 0.12, 0.3, 0.15, 0.08, 0.06, 0.05, 0.04, 0.03, 0.02, 0.01, 0.005, 0.005],
            vec![0.03, 0.07, 0.15, 0.3, 0.15, 0.08, 0.06, 0.05, 0.04, 0.03, 0.02, 0.01, 0.005, 0.005],
        ],
        add_size: Pmf { values: vec![1, 50, 100, 300], probs: vec![0.1, 0.2, 0.6, 0.1] },
        mkt_size: Pmf { values: vec![10, 100, 400], probs: vec![0.4, 0.5, 0.1] },
        mkt_walk: vec![0.9, 0.08, 0.02],
        hidden: Hidden { rate: [0.0, 0.0], placement: vec![1.0], size: Pmf { values: vec![100], probs: vec![1.0] } },
        cancel: Cancel {
            age_edges: vec![0.0, 1e-3, 1e-2, 0.1, 1.0, 10.0, 100.0],
            birth_edges: vec![0, 1, 2, 5],
            planned: [planned.clone(), planned],
            drift_edges: vec![-1, 0, 1, 2, 4],
            reactive: [vec![0.4, 0.2, 0.0, 0.6, 1.0, 1.6], vec![0.5, 0.2, 0.0, 0.6, 0.8, 1.8]],
            best: None,
            away: None,
        },
        replace: Replace {
            prob: [0.3, 0.3],
            dprice_lo: -2,
            dprice_probs: vec![0.1, 0.2, 0.1, 0.4, 0.2],
            same_size: [0.9, 0.9],
            loc_prob: None,
            loc_dprice_probs: None,
        },
        ref_rate: vec![],
        max_dist: 200,
        off_cond: None,
        hawkes: None,
        mkt_templates: None,
        scale: None,
        follow: None,
        refill: None,
        refill_cancel: None,
        burst: None,
        level_age: None,
        mkt_queue: None,
        mkt_take: None,
        pop_slide: false,
        wide: None,
        anchor: None,
    }
}

#[test]
fn m1_01_validation() {
    let p = params();
    assert!(p.validate().is_ok());
    let mut q = p.clone();
    q.add_rate[0].pop();
    assert!(q.validate().is_err());
    let mut q = p.clone();
    q.cancel.reactive[1][2] = 0.1; // the bucket of drift 0 must have no reactive hazard
    assert!(q.validate().is_err());
    let mut q = p.clone();
    q.cancel.age_edges[0] = 1e-6;
    assert!(q.validate().is_err());
    let mut q = p.clone();
    q.off_probs[0][0] += 0.1;
    assert!(q.validate().is_err());
    let mut q = p.clone();
    q.spread_edges = vec![1, 3];
    assert!(q.validate().is_err());
    let mut q = p.clone();
    q.replace.prob[0] = 1.5;
    assert!(q.validate().is_err());
    let mut q = p.clone();
    q.cancel.planned[0].pop();
    assert!(q.validate().is_err());
    let mut q = p;
    q.season.hadd[1].push(1.0);
    assert!(q.validate().is_err());
}

#[derive(Default)]
struct Watch {
    bg_rejects: u64,
    bg_cancels_of_foreign: u64,
    owners: rustc_hash::FxHashMap<OrderId, OwnerId>,
    bg_events: Vec<(TsNs, Event)>,
    first_foreign: Option<TsNs>,
    hidden_trades: u64,
}

impl Recorder for Watch {
    fn engine(&mut self, evs: &[Envelope]) {
        for e in evs {
            match e.ev {
                Event::Ack { id, owner } => {
                    self.owners.insert(id, owner);
                    if owner != BACKGROUND_OWNER && owner != SEED_OWNER && self.first_foreign.is_none() {
                        self.first_foreign = Some(e.ts);
                    }
                }
                Event::CancelReject { owner: BACKGROUND_OWNER, .. } | Event::Reject { owner: BACKGROUND_OWNER, .. } => {
                    self.bg_rejects += 1
                }
                Event::CancelAck { id, owner: BACKGROUND_OWNER, .. }
                    if self.owners.get(&id).is_some_and(|o| *o != BACKGROUND_OWNER) =>
                {
                    self.bg_cancels_of_foreign += 1;
                }
                Event::MdHiddenTrade { .. } => self.hidden_trades += 1,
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
    stats: M1Stats,
    acc: (TsNs, TsNs),
}

struct Silent;
impl Agent for Silent {}

#[derive(Clone, Copy, PartialEq)]
enum Who {
    Nobody,
    Silent,
    Chaos,
}

fn seed_order(id: OrderId, side: Side, price: Price) -> TimedInbound {
    TimedInbound {
        ts: T0,
        msg: Inbound::New(NewOrder {
            id,
            owner: SEED_OWNER,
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
    }
}

/// Free run from two seed quotes (owner 77, cancelled after 1 s); the observer's window starts at T0 + 2 s.
fn free_run(p: M1Params, seed: u64, who: Who, secs: i64) -> Run {
    let pr = Profile::nasdaq_equity();
    let t1 = T0 + secs * 1_000_000_000;
    let mut sim = Sim::new(pr.clone(), SimConfig { seed, run: 0, start_ns: T0, first_order_id: 1000 });
    let cancel = |id| TimedInbound { ts: T0 + 1_000_000_000, msg: Inbound::Cancel { owner: SEED_OWNER, id } };
    sim.add_script(vec![
        seed_order(1, Side::Buy, MID - 100),
        seed_order(2, Side::Sell, MID + 100),
        cancel(1),
        cancel(2),
    ]);
    let key = Key::new(seed, 0);
    let g = M1::new(
        p,
        pr.clone(),
        key.stream(streams::LA_ARRIVALS, 0),
        key.stream(streams::LA_MARKS, 0),
        key.stream(streams::LA_MARKS, 1),
        key.stream(streams::LA_MARKS, 2),
        [key.stream(streams::LA_MARKS, 3), key.stream(streams::LA_MARKS, 4)],
    )
    .unwrap();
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
    let acc = (T0 + 2_000_000_000, t1);
    let cfg = ObsConfig {
        grid_from: T0,
        grid_to: t1,
        grid_step: 1_000_000_000,
        acc_from: acc.0,
        acc_to: acc.1,
        near_ticks: 5,
        max_dist: 200,
    };
    let obs = Rc::new(RefCell::new(FlowObserver::new(pr, cfg, VecSink::default())));
    let watch = Rc::new(RefCell::new(Watch::default()));
    sim.set_recorder(Box::new(Fanout(vec![Box::new(obs.clone()), Box::new(watch.clone())])));
    sim.run_until(t1);
    sim.finish();
    sim.engine().check_invariants().unwrap();
    drop(sim);
    let mut obs = Rc::try_unwrap(obs).ok().unwrap().into_inner();
    obs.finish(t1);
    let stats = st.borrow().clone();
    Run { obs, watch: Rc::try_unwrap(watch).ok().unwrap().into_inner(), stats, acc }
}

/// ∫ over [lo, hi) of f(season bin), splitting at season edges.
fn season_integral(s: &Season, lo: TsNs, hi: TsNs, f: impl Fn(usize) -> f64) -> f64 {
    let mut a = lo;
    let mut tot = 0.0;
    while a < hi {
        let j = s.bin(a);
        let edge = s.from + (j as i64 + 1) * s.step;
        let b = if j + 1 < s.add[0].len() { hi.min(edge) } else { hi };
        tot += f(j) * (b - a) as f64 * NS;
        a = b;
    }
    tot
}

/// Compensators of ADD and MKT per side over the window from the flow rows (state before row k holds since row k−1).
fn arrival_compensators(r: &Run, p: &M1Params) -> ([f64; 2], [f64; 2]) {
    let (mut ca, mut cm) = ([0.0; 2], [0.0; 2]);
    let mut last: Option<TsNs> = None;
    for row in &r.obs.sink.flow {
        if let Some(l) = last {
            let (lo, hi) = (l.max(r.acc.0), row.ts.min(r.acc.1));
            if hi > lo {
                let st = &row.st;
                let spread = match (st.bid, st.ask) {
                    (Some(b), Some(a)) => Some((a - b) / 100),
                    _ => None,
                };
                let c = cell(spread, st.qb, st.qa, &p.queue_edges, &p.spread_edges);
                for k in 0..2 {
                    ca[k] += season_integral(&p.season, lo, hi, |j| p.add_rate[k][c] * p.season.add[k][j]);
                    cm[k] += season_integral(&p.season, lo, hi, |j| p.mkt_rate[k][c] * p.season.mkt[k][j]);
                }
            }
        }
        last = Some(row.ts);
    }
    (ca, cm)
}

/// Planned-hazard compensator of the population's displayed orders over the window, per side.
fn planned_compensator(r: &Run, p: &M1Params) -> [f64; 2] {
    let c = &p.cancel;
    let mut out = [0.0; 2];
    for o in r.obs.sink.orders.iter().filter(|o| o.pop) {
        let b = o.birth.unwrap();
        let (lo, hi) = (b.max(r.acc.0), o.end_ts.min(r.acc.1));
        if hi <= lo {
            continue;
        }
        let k = if o.side > 0 { 0 } else { 1 };
        let h = &c.planned[k][c.class(o.off, o.repl_born)];
        for (j, e) in c.age_edges.iter().enumerate() {
            let a0 = b + (e * 1e9).round() as TsNs;
            let a1 = c.age_edges.get(j + 1).map_or(TsNs::MAX, |x| b + (x * 1e9).round() as TsNs);
            let (x0, x1) = (a0.max(lo), a1.min(hi));
            if x1 > x0 {
                out[k] += h[j] * (x1 - x0) as f64 * NS;
            }
        }
    }
    out
}

fn reactive_compensator(r: &Run, p: &M1Params) -> [f64; 2] {
    let c = &p.cancel;
    let mut out = [0.0; 2];
    for k in 0..2 {
        for (i, e) in r.obs.exposure.pop_drift[k].iter().enumerate() {
            let d = i as i32 - DRIFT_MAX;
            out[k] += c.reactive[k][bucket(&c.drift_edges, d)] * e;
        }
    }
    out
}

fn z(n: f64, mean: f64) -> f64 {
    (n - mean) / mean.sqrt().max(1.0)
}

#[test]
fn m1_02_free_run_compensators() {
    let p = params();
    let r = free_run(p.clone(), 11, Who::Nobody, 3600);
    let f = &r.obs.sink.flow;
    assert_eq!(r.obs.counts.anomalies, 0);
    assert_eq!(r.watch.bg_rejects, 0, "background cancels and replaces must target live background orders");
    let inw = |t: TsNs| t >= r.acc.0 && t < r.acc.1;
    // drifts in the reactive check: the drift edges are within ±DRIFT_MAX, so the observer's clipped histogram is exact
    assert!(p.cancel.drift_edges.iter().all(|d| d.abs() < DRIFT_MAX));
    // arrivals
    let (ca, cm) = arrival_compensators(&r, &p);
    for (k, sg) in [(0usize, 1i8), (1, -1)] {
        let na = f.iter().filter(|x| x.kind == ADD && !x.repl && x.side == sg && inw(x.ts)).count() as f64;
        let nm = f.iter().filter(|x| x.kind == MKT && x.side == sg && inw(x.ts)).count() as f64;
        eprintln!("m1_02 side {k}: adds {na} vs {:.0}, mkts {nm} vs {:.0}", ca[k], cm[k]);
        assert!(z(na, ca[k]).abs() < 5.0, "adds side {k}: {na} vs {}", ca[k]);
        assert!(z(nm, cm[k]).abs() < 5.0, "mkts side {k}: {nm} vs {}", cm[k]);
    }
    // cancellations of the population (cancel rows include replace legs)
    let cp = planned_compensator(&r, &p);
    let cr = reactive_compensator(&r, &p);
    for (k, sg) in [(0usize, 1i8), (1, -1)] {
        let n = f.iter().filter(|x| x.kind == CANCEL && x.pop && x.side == sg && inw(x.ts)).count() as f64;
        eprintln!("m1_02 side {k}: cancels {n} vs planned {:.0} + reactive {:.0}", cp[k], cr[k]);
        assert!(z(n, cp[k] + cr[k]).abs() < 5.0, "cancels side {k}: {n} vs {}", cp[k] + cr[k]);
        // by cause (generator counters cover the whole run, the compensators the window from T0 + 2 s)
        let (np, nr) = (r.stats.planned[k] as f64, r.stats.reactive[k] as f64);
        assert!((np - cp[k]).abs() < 5.0 * cp[k].sqrt() + 0.003 * cp[k], "planned side {k}: {np} vs {}", cp[k]);
        assert!((nr - cr[k]).abs() < 5.0 * cr[k].sqrt() + 0.003 * cr[k], "reactive side {k}: {nr} vs {}", cr[k]);
        assert!(nr > 1000.0 && np > 10_000.0);
    }
    // replace share
    for k in 0..2 {
        let n = (r.stats.planned[k] + r.stats.reactive[k]) as f64;
        let x = r.stats.replaces[k] as f64;
        let pr = p.replace.prob[k];
        assert!(((x - n * pr) / (n * pr * (1.0 - pr)).sqrt()).abs() < 5.0, "replaces side {k}: {x} of {n}");
    }
    // replaces keep the size with probability `same_size` (a redrawn size is never the old one)
    let pairs: Vec<(Qty, Qty)> = f
        .windows(2)
        .filter(|w| w[0].kind == CANCEL && w[0].repl && w[1].kind == ADD && w[1].repl)
        .map(|w| (w[0].qty, w[1].qty))
        .collect();
    let same = pairs.iter().filter(|(a, b)| a == b).count() as f64;
    let n = pairs.len() as f64;
    let ps = p.replace.same_size[0];
    assert!(n > 5000.0 && ((same - n * ps) / (n * ps * (1.0 - ps)).sqrt()).abs() < 5.0, "same size {same} of {n}");
    // ADD offsets with a one-tick spread follow the law truncated to δ ≥ 0
    for (k, sg) in [(0usize, 1i8), (1, -1)] {
        let adds: Vec<i32> = f
            .iter()
            .filter(|x| x.kind == ADD && !x.repl && x.side == sg && inw(x.ts))
            .filter(|x| matches!((x.st.bid, x.st.ask), (Some(b), Some(a)) if a - b == 100))
            .map(|x| x.off.unwrap())
            .collect();
        let pr = &p.off_probs[k];
        let mass: f64 = pr[3..].iter().sum();
        let n = adds.len() as f64;
        assert!(n > 10_000.0 && adds.iter().all(|d| *d >= 0));
        for d in 0..=10 {
            let obs = adds.iter().filter(|x| **x == d).count() as f64;
            let exp = n * pr[(d + 3) as usize] / mass;
            assert!(z(obs, exp).abs() < 5.0, "side {k} offset {d}: {obs} vs {exp}");
        }
    }
    // determinism
    let again = free_run(p, 11, Who::Nobody, 3600);
    assert_eq!(r.obs.sink.flow, again.obs.sink.flow);
    assert_eq!(r.obs.sink.orders, again.obs.sink.orders);
    eprintln!("m1_02: {:?}; rows {:?}", r.stats, r.obs.counts.rows);
}

#[test]
fn m1_03_common_random_numbers_and_ownership() {
    let a = free_run(params(), 21, Who::Nobody, 600);
    let s = free_run(params(), 21, Who::Silent, 600);
    assert!(a.watch.bg_events.len() > 10_000);
    assert_eq!(a.watch.bg_events, s.watch.bg_events, "a silent subscriber changed the background flow");
    let b = free_run(params(), 21, Who::Chaos, 600);
    let cut = b.watch.first_foreign.expect("the strategy traded");
    let pre = |r: &Run| r.watch.bg_events.iter().filter(|(t, _)| *t < cut).cloned().collect::<Vec<_>>();
    assert_eq!(pre(&a), pre(&b));
    assert_eq!(b.watch.bg_cancels_of_foreign, 0, "the background never cancels a strategy order");
    assert_eq!(b.watch.bg_rejects, 0);
    assert_eq!(b.obs.counts.anomalies, 0);
}

#[test]
fn m1_04_hidden_adds() {
    let mut p = params();
    p.hidden = Hidden {
        rate: [3.0, 2.0],
        placement: vec![0.5, 0.3, 0.2],
        size: Pmf { values: vec![100, 200], probs: vec![0.5, 0.5] },
    };
    // wider spreads, so in-spread placements occur: adds rarely improve the best
    p.off_probs = [
        vec![0.0, 0.0, 0.01, 0.3, 0.2, 0.15, 0.1, 0.08, 0.06, 0.04, 0.03, 0.02, 0.005, 0.005],
        vec![0.0, 0.0, 0.01, 0.3, 0.2, 0.15, 0.1, 0.08, 0.06, 0.04, 0.03, 0.02, 0.005, 0.005],
    ];
    let r = free_run(p.clone(), 31, Who::Nobody, 1800);
    assert_eq!(r.obs.counts.anomalies, 0);
    assert_eq!(r.watch.bg_rejects, 0);
    let secs = 1800.0;
    for k in 0..2 {
        let n = r.stats.hadds[k] as f64;
        assert!(z(n, p.hidden.rate[k] * secs).abs() < 5.0, "hidden adds side {k}: {n}");
    }
    let f = &r.obs.sink.flow;
    let hid_groups = f.iter().filter(|x| x.kind == MKT && x.hid_qty > 0).count();
    let hid_only_inside = f
        .iter()
        .filter(|x| x.kind == MKT && x.vis_qty == 0 && x.side != 0)
        .filter(|x| match (x.side, x.st.bid, x.st.ask) {
            (1, _, Some(a)) => x.price < a,
            (-1, Some(b), _) => x.price > b,
            _ => false,
        })
        .count();
    eprintln!(
        "m1_04: {:?}; hidden trades {}, groups {hid_groups}, hidden-only inside {hid_only_inside}",
        r.stats, r.watch.hidden_trades
    );
    assert!(r.watch.hidden_trades > 100 && hid_groups > 100 && hid_only_inside > 10);
    // hidden orders are cancelled by C2 too (planned + reactive counters cover displayed and hidden orders)
    let visible_cancels = f.iter().filter(|x| x.kind == CANCEL).count() as u64;
    let gen_cancels: u64 = (0..2).map(|k| r.stats.planned[k] + r.stats.reactive[k]).sum();
    assert!(gen_cancels > visible_cancels + 100, "{gen_cancels} vs {visible_cancels}");
}

#[test]
fn m1_05_warm_start_on_real_day() {
    let f = Path::new(env!("CARGO_MANIFEST_DIR")).join("../../data/nasdaq/itch/2019-12-30/PEP.arrow");
    if !f.exists() {
        eprintln!("skipped: {} not found", f.display());
        return;
    }
    let t0: TsNs = T_0945;
    let t1 = t0 + 20 * 60 * 1_000_000_000;
    let pr = Profile::nasdaq_equity();
    let mut sim = Sim::new(pr.clone(), SimConfig { seed: 5, run: 0, start_ns: 0, first_order_id: 1 });
    sim.add_replay(Box::new(mscl_data::source::ItchSource::open(&f, Some(t0 - 1)).unwrap()));
    sim.set_warm_start(t0);
    let key = Key::new(5, 0);
    let mut p = params();
    p.season.from = t0;
    p.add_rate = [p.add_rate[0].iter().map(|x| x / 6.0).collect(), p.add_rate[1].iter().map(|x| x / 6.0).collect()];
    let g = M1::new(
        p,
        pr.clone(),
        key.stream(streams::LA_ARRIVALS, 0),
        key.stream(streams::LA_MARKS, 0),
        key.stream(streams::LA_MARKS, 1),
        key.stream(streams::LA_MARKS, 2),
        [key.stream(streams::LA_MARKS, 3), key.stream(streams::LA_MARKS, 4)],
    )
    .unwrap();
    let st = g.stats.clone();
    sim.add_background(Box::new(g));
    let cfg = ObsConfig { acc_from: t0, acc_to: t1, ..ObsConfig::default() };
    let obs = Rc::new(RefCell::new(FlowObserver::new(pr, cfg, VecSink::default())));
    let watch = Rc::new(RefCell::new(Watch::default()));
    sim.set_recorder(Box::new(Fanout(vec![Box::new(obs.clone()), Box::new(watch.clone())])));
    sim.run_until(t1);
    sim.finish();
    sim.engine().check_invariants().unwrap();
    drop(sim);
    let mut obs = Rc::try_unwrap(obs).ok().unwrap().into_inner();
    obs.finish(t1);
    let watch = Rc::try_unwrap(watch).ok().unwrap().into_inner();
    assert_eq!(obs.counts.anomalies, 0);
    assert_eq!(watch.bg_rejects, 0);
    let st = st.borrow();
    eprintln!("m1_05: {st:?}");
    assert!(st.adopted > 50 && st.adopt_frozen > 10 && st.adopt_unknown == 0, "{st:?}");
    let real_cancelled = obs
        .sink
        .orders
        .iter()
        .filter(|o| matches!(o.end, END_CANCEL | END_REPLACE) && o.end_ts >= t0 && o.birth.is_some_and(|b| b < t0))
        .count();
    assert!(real_cancelled > 30, "{real_cancelled}");
}

#[test]
fn m1_06_planned_lifetime_inversion() {
    let c = params().cancel;
    let h = &c.planned[0][3];
    let cum = |a: f64| -> f64 {
        let mut s = 0.0;
        for (j, e) in c.age_edges.iter().enumerate() {
            let hi = c.age_edges.get(j + 1).copied().unwrap_or(f64::INFINITY);
            if a > *e {
                s += h[j] * (a.min(hi) - e);
            }
        }
        s
    };
    let key = Key::new(3, 0);
    let st = key.stream(streams::LA_MARKS, 9);
    for age in [0.0, 0.05, 3.0] {
        let n = 200_000;
        let draws: Vec<Option<f64>> =
            (0..n).map(|i| c.residual(h, age, -libm::log(u01(st.block(i as u64)[0])))).collect();
        for a in [1e-3, 0.02, 0.5, 5.0, 50.0, 500.0] {
            let emp = draws.iter().filter(|d| d.is_none_or(|x| x > a)).count() as f64 / n as f64;
            let th = (-(cum(age + a) - cum(age))).exp();
            let se = (th * (1.0 - th) / n as f64).sqrt().max(1e-4);
            assert!((emp - th).abs() < 5.0 * se, "age {age} horizon {a}: {emp} vs {th}");
        }
    }
}

/// M1-7: the stratified at-best hazard (M2). Away from the best the planned hazard is `cancel.planned`; at the best it
/// is `best.planned · mult(z)`. Cancels of the population at and away from the best equal their compensators, the
/// at-best one from the observer's joint exposure by class × age × z (aggregated to the model's age bins).
#[test]
fn m1_07_stratified_best_hazard() {
    let mut p = params();
    let nb = p.cancel.n_birth();
    p.cancel.reactive = [vec![0.0; 6], vec![0.0; 6]];
    let mode = std::env::var("M1_07_MODE").unwrap_or_default();
    let best: Vec<Vec<f64>> = if mode == "same" || mode == "mult" || mode == "none" {
        p.cancel.planned[0].clone()
    } else {
        p.cancel.planned[0].iter().map(|h| h.iter().map(|x| 3.0 * x + 0.5).collect()).collect()
    };
    let mult: Vec<f64> = if mode == "same" || mode == "curve" || mode == "none" {
        vec![1.0; N_Z]
    } else {
        (0..N_Z).map(|z| 0.4 + 0.15 * z as f64).collect()
    };
    p.cancel.best =
        Some(BestMult { planned: [best.clone(), best], mult: [mult.clone(), mult.iter().rev().cloned().collect()] });
    let r = if mode == "none" {
        let mut q = p.clone();
        q.cancel.best = None;
        free_run(q, std::env::var("M1_07_SEED").map_or(41, |s| s.parse().unwrap()), Who::Nobody, 1800)
    } else {
        free_run(p.clone(), std::env::var("M1_07_SEED").map_or(41, |s| s.parse().unwrap()), Who::Nobody, 1800)
    };
    assert_eq!(r.obs.counts.anomalies, 0);
    assert_eq!(r.watch.bg_rejects, 0);
    let c = &p.cancel;
    let bm = c.best.as_ref().unwrap();
    let na = AGE_EDGES_NS.len();
    // model age bin of each observer age bin (every model edge is on the observer's grid)
    let medges: Vec<i64> = c.age_edges.iter().map(|e| (e * 1e9).round() as i64).collect();
    assert!(medges.iter().all(|e| AGE_EDGES_NS.contains(e)));
    let mbin: Vec<usize> = AGE_EDGES_NS.iter().map(|e| medges.partition_point(|m| *m <= *e) - 1).collect();
    let inw = |t: TsNs| t >= r.acc.0 && t < r.acc.1;
    for (k, sg) in [(0usize, 1i8), (1, -1)] {
        // exposure of the population by class × model age bin (all) and at the best by class × age × z
        let mut ep = vec![vec![0.0; c.age_edges.len()]; 2 * nb];
        for o in r.obs.sink.orders.iter().filter(|o| o.pop && o.side == sg) {
            let b = o.birth.unwrap();
            let (lo, hi) = (b.max(r.acc.0), o.end_ts.min(r.acc.1));
            for (j, e) in medges.iter().enumerate() {
                let a1 = medges.get(j + 1).map_or(TsNs::MAX, |x| b + x);
                let (x0, x1) = ((b + e).max(lo), a1.min(hi));
                if x1 > x0 {
                    ep[c.class(o.off, o.repl_born)][j] += (x1 - x0) as f64 * NS;
                }
            }
        }
        let x = &r.obs.exposure.pop_best_age[k];
        // the lone part of the at-best exposure (increment 6) is a part of it, cell by cell, and occurs
        let xl = &r.obs.exposure.pop_best_lone[k];
        assert_eq!(xl.len(), x.len());
        assert!(xl.iter().zip(x.iter()).all(|(l, t)| *l <= *t + 1e-9), "lone exposure within the at-best exposure");
        assert!(xl.iter().sum::<f64>() > 0.0, "some lone exposure");
        // the observer keeps the estimator's fixed birth classes (observe::BIRTH_EDGES); the test model's buckets
        // are a prefix of them with the last one open
        let ob = BIRTH_EDGES.len() + 1;
        let mcls = |oc: usize| (oc % ob).min(nb - 1) + nb * (oc / ob);
        let (mut comp_best, mut comp_away) = (0.0, 0.0);
        for oc in 0..N_CLASS {
            let cls = mcls(oc);
            for a in 0..na {
                let mut tot_b = 0.0;
                for z in 0..N_Z {
                    let e = x[(oc * na + a) * N_Z + z];
                    comp_best += bm.planned[k][cls][mbin[a]] * bm.mult[k][z] * e;
                    tot_b += e;
                }
                ep[cls][mbin[a]] -= tot_b;
            }
        }
        for cls in 0..2 * nb {
            for (a, e) in ep[cls].iter().enumerate() {
                comp_away += c.planned[k][cls][a] * e.max(0.0);
            }
        }
        // independent at-best exposure: each population order's time at a price equal to its side's best, from the
        // best-price path of the flow rows (state before row k holds since row k − 1)
        let fl = &r.obs.sink.flow;
        let mut alt = 0.0;
        for o in r.obs.sink.orders.iter().filter(|o| o.pop && o.side == sg) {
            let (lo, hi) = (o.birth.unwrap().max(r.acc.0), o.end_ts.min(r.acc.1));
            if hi <= lo {
                continue;
            }
            let i0 = fl.partition_point(|f| f.ts <= lo);
            let mut t = lo;
            for f in &fl[i0..] {
                let t1 = f.ts.min(hi);
                let best = if sg > 0 { f.st.bid } else { f.st.ask };
                if t1 > t && best == Some(o.price) {
                    alt += (t1 - t) as f64 * NS;
                }
                t = t.max(t1);
                if f.ts >= hi {
                    break;
                }
            }
        }
        let eb: f64 = x.iter().sum();
        let old: Vec<(TsNs, Price, bool)> = r
            .obs
            .sink
            .orders
            .iter()
            .filter(|o| {
                o.side == sg && o.end == END_CENSORED && o.birth.is_some_and(|b| o.end_ts - b > 600_000_000_000)
            })
            .map(|o| ((o.end_ts - o.birth.unwrap()) / 1_000_000_000, o.price, o.pop))
            .collect();
        eprintln!("m1_07 side {k}: censored orders older than 600 s: {} {:?}", old.len(), &old[..old.len().min(8)]);
        eprintln!("m1_07 side {k}: at-best exposure observer {eb:.3} vs from rows {alt:.3}");
        let rows = r.obs.sink.flow.iter().filter(|f| f.kind == CANCEL && f.pop && f.side == sg && inw(f.ts));
        let (n_best, n_away) =
            rows.fold((0.0, 0.0), |(b, a), f| if f.off == Some(0) { (b + 1.0, a) } else { (b, a + 1.0) });
        if std::env::var("M1_07_DEBUG").is_ok() {
            // by class: observed at-best cancels (k-th cancel order ↔ k-th cancel row) vs expected
            let co: Vec<&OrderRow> = r
                .obs
                .sink
                .orders
                .iter()
                .filter(|o| matches!(o.end, END_CANCEL | END_REPLACE) && inw(o.end_ts))
                .collect();
            let cr: Vec<&FlowRow> = r.obs.sink.flow.iter().filter(|f| f.kind == CANCEL && inw(f.ts)).collect();
            assert_eq!(co.len(), cr.len());
            let mut obs_c = vec![0.0; 2 * nb];
            let mut obs_a = [[0.0; 4]; 1];
            for (o, f) in co.iter().zip(&cr) {
                if f.pop && f.side == sg && f.off == Some(0) {
                    obs_c[c.class(o.off, o.repl_born)] += 1.0;
                    let age = (o.end_ts - o.birth.unwrap()) as f64 * NS;
                    obs_a[0][if age < 1e-3 {
                        0
                    } else if age < 0.1 {
                        1
                    } else if age < 10.0 {
                        2
                    } else {
                        3
                    }] += 1.0;
                }
            }
            let mut exp_c = vec![0.0; 2 * nb];
            let mut exp_a = [0.0; 4];
            for oc in 0..N_CLASS {
                let cls = mcls(oc);
                for a in 0..na {
                    let e: f64 = (0..N_Z).map(|z| x[(oc * na + a) * N_Z + z]).sum();
                    let v = bm.planned[k][cls][mbin[a]] * e;
                    exp_c[cls] += v;
                    let age = AGE_EDGES_NS[a] as f64 * NS;
                    exp_a[if age < 1e-3 {
                        0
                    } else if age < 0.1 {
                        1
                    } else if age < 10.0 {
                        2
                    } else {
                        3
                    }] += v;
                }
            }
            eprintln!(
                "   by class obs {obs_c:?}\n   by class exp {:?}",
                exp_c.iter().map(|v| v.round()).collect::<Vec<_>>()
            );
            eprintln!("   by age (<1ms, <0.1s, <10s, ≥10s) obs {:?} exp {:?}", obs_a[0], exp_a.map(|v| v.round()));
        }
        eprintln!(
            "m1_07 side {k}: at best {n_best} vs {comp_best:.0}, away {n_away} vs {comp_away:.0}; {:?}",
            r.stats.rescheduled
        );
        assert!(z(n_best, comp_best).abs() < 5.0, "at best side {k}: {n_best} vs {comp_best}");
        assert!(z(n_away, comp_away).abs() < 5.0, "away side {k}: {n_away} vs {comp_away}");
    }
}

/// M1-8: excitation (M3) by its branching representation. The generator's parents are exactly the observer's
/// population adds and cancels and its market-order groups; children spawned equal Σ_parents α-mass (Poisson); every
/// spawned child fires.
#[test]
fn m1_08_hawkes_branching() {
    let mut p = params();
    let decays = vec![1e4, 1e2, 1.0];
    let alpha: Vec<Vec<Vec<f64>>> = (0..4)
        .map(|c| (0..6).map(|par| decays.iter().map(|_| 0.02 + 0.01 * ((c + par) % 3) as f64).collect()).collect())
        .collect();
    p.hawkes = Some(Hawkes { decays, alpha: alpha.clone(), rho: vec![] });
    // hidden adds, half of them one tick inside the spread: market orders that fill only hidden interest are parents
    // too (the observer counts them, with the side inferred from their price, AS-30)
    p.hidden =
        Hidden { rate: [0.4, 0.4], placement: vec![0.5, 0.5], size: Pmf { values: vec![100], probs: vec![1.0] } };
    let r = free_run(p, 51, Who::Nobody, 600);
    eprintln!("m1_08: hidden-only market-order groups {}", r.obs.counts.hidden_only_groups);
    assert!(r.obs.counts.hidden_only_groups > 20, "the test needs hidden-only groups");
    assert_eq!(r.obs.counts.anomalies, 0);
    assert_eq!(r.watch.bg_rejects, 0);
    let f = &r.obs.sink.flow;
    let mut np = [0f64; 6];
    for x in f {
        let s = if x.side > 0 { 0 } else { 1 };
        match x.kind {
            ADD if x.pop => np[s] += 1.0,
            CANCEL if x.pop => np[2 + s] += 1.0,
            MKT if x.side != 0 => np[4 + s] += 1.0,
            _ => {}
        }
    }
    let total: f64 = np.iter().sum();
    eprintln!(
        "m1_08: parents observer {np:?} = {total}; generator {}; children {} fired {}",
        r.stats.parents, r.stats.children, r.stats.children_fired
    );
    assert_eq!(r.stats.parents as f64, total, "parents seen by the generator ≠ the observer's population events");
    let expect: f64 = (0..6).map(|par| np[par] * alpha.iter().map(|c| c[par].iter().sum::<f64>()).sum::<f64>()).sum();
    assert!(z(r.stats.children as f64, expect).abs() < 5.0, "children {} vs {expect}", r.stats.children);
    assert!(r.stats.children - r.stats.children_fired < 50);
}

/// M1-9: planned cancels beyond the representable horizon never happen. With a planned hazard of 1e-20 /s every
/// residual life is ≈ 10^14 s or more; converting it to a nanosecond time once saturated the cast and wrapped the
/// sum to a negative time, so the order was cancelled at once (increment 3: old deep orders under M2's away curve).
/// Checked on the M1 path (birth draws) and on the M2 path (rescheduling at and away from the best).
#[test]
fn m1_09_planned_cancel_beyond_horizon() {
    for stratified in [false, true] {
        let mut p = params();
        p.cancel.reactive = [vec![0.0; 6], vec![0.0; 6]];
        for side in p.cancel.planned.iter_mut() {
            for h in side.iter_mut() {
                h.iter_mut().for_each(|x| *x = 1e-20);
            }
        }
        if stratified {
            let tiny = p.cancel.planned[0].clone();
            p.cancel.best = Some(BestMult { planned: [tiny.clone(), tiny], mult: [vec![2.0; N_Z], vec![0.5; N_Z]] });
        }
        let r = free_run(p, 43, Who::Nobody, 300);
        assert_eq!(r.obs.counts.anomalies, 0);
        assert_eq!(r.stats.planned, [0, 0], "stratified {stratified}: planned cancels with a 1e-20 /s hazard");
        assert!(r.stats.events > 1000, "the run must generate arrivals");
        if stratified {
            assert!(r.stats.rescheduled > 0, "the M2 path must have been exercised");
        }
    }
}

/// M1-10: the distance covariate (M2 with `cancel.away`). A displayed order d ≥ 1 ticks behind its side's best has
/// planned hazard `planned · g(dist_bin(d))`; the population's cancels behind the best, per distance bin, equal their
/// compensators from the observer's joint exposure behind the best (class × age × distance bin).
#[test]
fn m1_10_distance_covariate() {
    let mut p = params();
    let nb = p.cancel.n_birth();
    p.cancel.reactive = [vec![0.0; 6], vec![0.0; 6]];
    let g: Vec<f64> = vec![3.0, 2.0, 1.5, 1.0, 0.7, 0.5, 0.3];
    assert_eq!(g.len(), N_DIST);
    let best = p.cancel.planned[0].clone();
    p.cancel.best = Some(BestMult { planned: [best.clone(), best], mult: [vec![1.0; N_ZP], vec![1.0; N_ZP]] });
    p.cancel.away = Some([g.clone(), g.iter().rev().cloned().collect()]);
    let r = free_run(p.clone(), std::env::var("M1_10_SEED").map_or(47, |s| s.parse().unwrap()), Who::Nobody, 1800);
    assert_eq!(r.obs.counts.anomalies, 0);
    assert_eq!(r.watch.bg_rejects, 0);
    let c = &p.cancel;
    let am = c.away.as_ref().unwrap();
    let na = AGE_EDGES_NS.len();
    let medges: Vec<i64> = c.age_edges.iter().map(|e| (e * 1e9).round() as i64).collect();
    let mbin: Vec<usize> = AGE_EDGES_NS.iter().map(|e| medges.partition_point(|m| *m <= *e) - 1).collect();
    let ob = BIRTH_EDGES.len() + 1;
    let mcls = |oc: usize| (oc % ob).min(nb - 1) + nb * (oc / ob);
    let inw = |t: TsNs| t >= r.acc.0 && t < r.acc.1;
    let mut bins_tested = 0;
    for (k, sg) in [(0usize, 1i8), (1, -1)] {
        let x = &r.obs.exposure.pop_away_age[k];
        let mut comp = [0.0; N_DIST];
        for oc in 0..N_CLASS {
            for a in 0..na {
                for (db, cp) in comp.iter_mut().enumerate() {
                    *cp += c.planned[k][mcls(oc)][mbin[a]] * am[k][db] * x[(oc * na + a) * N_DIST + db];
                }
            }
        }
        let mut n = [0.0; N_DIST];
        for f in r.obs.sink.flow.iter().filter(|f| f.kind == CANCEL && f.pop && f.side == sg && inw(f.ts)) {
            if let Some(d) = f.off.filter(|d| *d >= 1) {
                n[dist_bin(d)] += 1.0;
            }
        }
        eprintln!(
            "m1_10 side {k}: cancels behind the best by distance bin {n:?} vs {:?}",
            comp.iter().map(|v| v.round()).collect::<Vec<_>>()
        );
        for db in 0..N_DIST {
            if comp[db] > 20.0 {
                bins_tested += 1;
                assert!(z(n[db], comp[db]).abs() < 5.0, "side {k} bin {db}: {} vs {}", n[db], comp[db]);
            }
        }
        let (nt, ct): (f64, f64) = (n.iter().sum(), comp.iter().sum());
        assert!(z(nt, ct).abs() < 5.0, "side {k} total: {nt} vs {ct}");
    }
    assert!(bins_tested >= 6, "distance bins with enough cancels: {bins_tested}");
}

/// M1-11: replace marks by location (`Replace::loc_prob`, `loc_dprice_probs`). The observer's population cancels at
/// the best, one tick behind and further are replaces in the configured proportions, and the Δ law of the location
/// applies (here: replaces one tick behind always move one tick up, onto the best).
#[test]
fn m1_11_replace_by_location() {
    let mut p = params();
    let probs = [0.02, 0.8, 0.3];
    p.replace.loc_prob = Some([probs, probs]);
    // support Δ = −2 … 2: at the best Δ = 0, one behind Δ = +1, further the pooled law
    p.replace.loc_dprice_probs =
        Some([vec![0.0, 0.0, 1.0, 0.0, 0.0], vec![0.0, 0.0, 0.0, 1.0, 0.0], p.replace.dprice_probs.clone()]);
    let r = free_run(p, 53, Who::Nobody, 1800);
    assert_eq!(r.obs.counts.anomalies, 0);
    assert_eq!(r.watch.bg_rejects, 0);
    let inw = |t: TsNs| t >= r.acc.0 && t < r.acc.1;
    let fl = &r.obs.sink.flow;
    let (mut n, mut nr, mut up) = ([0.0f64; 3], [0.0f64; 3], [0.0f64; 3]);
    for (i, f) in fl.iter().enumerate() {
        if f.kind != CANCEL || !f.pop || !inw(f.ts) {
            continue;
        }
        let loc = match f.off {
            Some(0) => 0,
            Some(1) => 1,
            _ => 2,
        };
        n[loc] += 1.0;
        if f.repl {
            nr[loc] += 1.0;
            if let Some(g) = fl.get(i + 1) {
                let d = (g.price - f.price) * f.side as i64;
                if d > 0 {
                    up[loc] += 1.0;
                }
            }
        }
    }
    eprintln!("m1_11: cancels by location {n:?}, replaces {nr:?}, moved up {up:?}");
    for loc in 0..3 {
        assert!(n[loc] > 200.0, "location {loc}: {} cancels", n[loc]);
        let (ph, pt) = (nr[loc] / n[loc], probs[loc]);
        let se = (pt * (1.0 - pt) / n[loc]).sqrt();
        assert!((ph - pt).abs() < 5.0 * se, "location {loc}: replace share {ph} vs {pt}");
    }
    assert!(up[1] >= 0.99 * nr[1], "one tick behind: {} of {} replaces moved up", up[1], nr[1]);
    assert_eq!(up[0], 0.0, "at the best Δ = 0");
}

#[test]
fn m1_12_follow_covariate() {
    // validation
    let mut bad = params();
    bad.follow = Some([[1.0, 1.0], [1.0, -0.1], [1.0, 1.0], [1.0, 1.0]]);
    assert!(bad.validate().is_err());
    // arrivals by the direction of the last mid move: counts against compensators from the observer's state before each
    // row (its mid_dir is the generator's covariate), per intensity and follow / against
    let mut p = params();
    let fl = [[2.0, 0.5], [1.6, 0.7], [1.4, 0.8], [0.6, 1.5]];
    p.follow = Some(fl);
    let r = free_run(p.clone(), 13, Who::Nobody, 3600);
    assert_eq!(r.obs.counts.anomalies, 0);
    let f = &r.obs.sink.flow;
    let inw = |t: TsNs| t >= r.acc.0 && t < r.acc.1;
    let mut comp = [[0.0f64; 2]; 4];
    let mut last: Option<TsNs> = None;
    for row in f {
        if let Some(l) = last {
            let (lo, hi) = (l.max(r.acc.0), row.ts.min(r.acc.1));
            let st = &row.st;
            if hi > lo && st.mid_dir != 0 {
                let spread = match (st.bid, st.ask) {
                    (Some(b), Some(a)) => Some((a - b) / 100),
                    _ => None,
                };
                let c = cell(spread, st.qb, st.qa, &p.queue_edges, &p.spread_edges);
                for (i, ci) in comp.iter_mut().enumerate() {
                    let j = if (i % 2 == 0) == (st.mid_dir > 0) { 0 } else { 1 };
                    let k = i % 2;
                    ci[j] += season_integral(&p.season, lo, hi, |b| {
                        if i < 2 {
                            p.add_rate[k][c] * p.season.add[k][b]
                        } else {
                            p.mkt_rate[k][c] * p.season.mkt[k][b]
                        }
                    }) * fl[i][j];
                }
            }
        }
        last = Some(row.ts);
    }
    for (i, ci) in comp.iter().enumerate() {
        let (kind, sg) = (if i < 2 { ADD } else { MKT }, if i % 2 == 0 { 1i8 } else { -1 });
        for (j, cij) in ci.iter().enumerate() {
            let n = f
                .iter()
                .filter(|x| x.kind == kind && !x.repl && x.side == sg && inw(x.ts) && x.st.mid_dir != 0)
                .filter(|x| ((x.side > 0) == (x.st.mid_dir > 0)) == (j == 0))
                .count() as f64;
            eprintln!("m1_12 intensity {i} {}: {n} vs {:.0}", if j == 0 { "follow" } else { "against" }, cij);
            assert!(n > 1000.0 && z(n, *cij).abs() < 5.0, "intensity {i} follow {j}: {n} vs {cij}");
        }
    }
    // determinism with the covariate
    let again = free_run(p, 13, Who::Nobody, 3600);
    assert_eq!(r.obs.sink.flow, again.obs.sink.flow);
}

/// M1-13: refill of cleared levels (EV-19) and the level-formation burst (EV-20). Validation; every trade-opened gap
/// (a market order that clears the opposite best level and leaves ≥ 2 ticks) is refilled at the cleared price on the
/// aggressor's side within the delay support unless the quote changed first; a new best level draws its expected
/// number of joiners; determinism.
#[test]
#[allow(clippy::needless_range_loop)]
fn m1_13_refill_and_burst() {
    let mut p = params();
    // the feed mirror without excitation
    p.hawkes = Some(Hawkes { decays: vec![1e3], alpha: vec![vec![vec![0.0]; 6]; 4], rho: vec![] });
    let na = p.cancel.age_edges.len();
    let one = |q: u64| Pmf { values: vec![q], probs: vec![1.0] };
    let refill = Refill {
        window_s: 5e-3,
        prob: [1.0, 0.0],
        delay_q: [vec![1e-4, 2e-4], vec![1e-4, 2e-4]],
        offset: [vec![1.0], vec![1.0]],
        size: [one(300), one(300)],
        hazard: [vec![0.5; na], vec![0.5; na]],
    };
    let burst = Burst {
        age_edges: vec![0.0, 1e-4, 1e-3],
        rate: [vec![2e4, 0.0], vec![2e4, 0.0]],
        size: one(200),
        hazard: vec![0.5; na],
        // EV-21: 0.45 expected hits per level between 0.1 and 1 ms, each half the level's queue
        hit_rate: [vec![0.0, 500.0], vec![0.0, 500.0]],
        hit_r: vec![0.5, 0.5],
    };
    let mut bad = params();
    bad.refill = Some(refill.clone());
    assert!(bad.validate().is_err(), "refill needs the feed mirror");
    let mut bad = p.clone();
    bad.refill = Some(Refill { prob: [1.5, 0.0], ..refill.clone() });
    assert!(bad.validate().is_err());
    let mut bad = p.clone();
    bad.refill = Some(Refill { delay_q: [vec![2e-4, 1e-4], vec![1e-4, 2e-4]], ..refill.clone() });
    assert!(bad.validate().is_err(), "delay quantiles must not decrease");
    let mut bad = p.clone();
    bad.burst = Some(Burst { age_edges: vec![1e-4, 1e-3], rate: [vec![1.0], vec![1.0]], ..burst.clone() });
    assert!(bad.validate().is_err(), "burst ages start at 0");
    p.refill = Some(refill.clone());
    p.refill_cancel = Some(refill);
    p.burst = Some(burst);
    p.validate().unwrap();
    let r = free_run(p.clone(), 21, Who::Nobody, 1800);
    assert_eq!(r.obs.counts.anomalies, 0);
    assert_eq!(r.watch.bg_rejects, 0);
    let s = &r.stats;
    eprintln!(
        "m1_13: gaps {:?}, refills scheduled {:?} placed {:?} dropped {:?}; levels {}, joiners {} placed {} dropped {}",
        s.refill_gaps,
        s.refill_scheduled,
        s.refill_placed,
        s.refill_dropped,
        s.burst_levels,
        s.burst_scheduled,
        s.burst_placed,
        s.burst_dropped
    );
    let f = &r.obs.sink.flow;
    let q = |k: usize| (f[k].st.bid, f[k].st.ask);
    let (mut gaps, mut refilled, mut censored) = (0, 0, 0);
    let (mut levels, mut joiners) = (0usize, 0usize);
    for k in 0..f.len() - 1 {
        let ((Some(b0), Some(a0)), (Some(b1), Some(a1))) = (q(k), q(k + 1)) else { continue };
        let x = &f[k];
        if x.kind == MKT && x.side != 0 && a1 - b1 >= 200 {
            let pstar = if x.side > 0 && a1 > a0 && b1 == b0 {
                a0
            } else if x.side < 0 && b1 < b0 && a1 == a0 {
                b0
            } else {
                continue;
            };
            gaps += 1;
            for (j, y) in f.iter().enumerate().take(f.len() - 1).skip(k + 1) {
                if y.ts > x.ts + 300_000 {
                    break;
                }
                if y.kind == ADD && y.side == x.side && y.price == pstar {
                    refilled += 1;
                    break;
                }
                if q(j + 1) != q(j) {
                    censored += 1;
                    break;
                }
            }
        }
        // a new best level: an add strictly inside the spread
        let inside = |pr: Price| pr > b0 && pr < a0;
        if x.kind == ADD && inside(x.price) && x.ts + 1_000_000 < r.acc.1 {
            levels += 1;
            for y in f.iter().take(f.len() - 1).skip(k + 1) {
                if y.ts > x.ts + 100_000 {
                    break;
                }
                let own = if x.side > 0 { y.st.bid } else { y.st.ask };
                if own != Some(x.price) {
                    break;
                }
                if y.kind == ADD && y.side == x.side && y.price == x.price {
                    joiners += 1;
                }
            }
        }
    }
    eprintln!("m1_13: trade-opened gaps {gaps}, refilled {refilled}, quote changed first {censored}; new levels {levels}, joiners within 0.1 ms {joiners}");
    assert!(gaps >= 20, "the test needs trade-opened gaps");
    assert!(refilled as f64 >= 0.95 * (gaps - censored) as f64, "refills: {refilled} of {gaps} (censored {censored})");
    assert!(levels >= 50, "the test needs new levels");
    let m = joiners as f64 / levels as f64;
    assert!((1.6..2.6).contains(&m), "joiners per level within 0.1 ms: {m} (expected about 2)");
    // EV-21 hits: scheduled at their rate per level, sent unless the level has gone, not excitation parents
    let h = s.hits_scheduled as f64 / s.burst_levels as f64;
    eprintln!(
        "m1_13: hits scheduled {} sent {} dropped {} ({h:.3} per level)",
        s.hits_scheduled, s.hits_sent, s.hits_dropped
    );
    assert!((0.35..0.55).contains(&h), "hits per level {h} (expected 0.45)");
    assert!(s.hits_sent > 0 && s.hits_sent + s.hits_dropped == s.hits_scheduled);
    let mut np = 0u64;
    for x in f {
        if (x.kind == ADD || x.kind == CANCEL) && x.pop || x.kind == MKT && x.side != 0 {
            np += 1;
        }
    }
    // every population event is a parent except the quiet joiners and the hits
    assert_eq!(
        s.parents + s.burst_placed + s.hits_sent,
        np,
        "parents {} joiners {} hits {}",
        s.parents,
        s.burst_placed,
        s.hits_sent
    );
    let again = free_run(p, 21, Who::Nobody, 1800);
    assert_eq!(r.obs.sink.flow, again.obs.sink.flow, "deterministic");
}

/// M1-14 (M4, level age): validation; the join multiplier g raises the joins at the best per second and the cancel
/// multiplier k the cancels per order-second at the best, both measured with the observer's level-age exposure; the
/// run is deterministic.
#[test]
fn m1_14_level_age() {
    let mut p = params();
    // an age-flat hazard at the best, so that the cancels per order-second at the best are h · k whatever the ages
    let best: Vec<Vec<f64>> = p.cancel.planned[0].iter().map(|c| vec![0.3; c.len()]).collect();
    p.cancel.best = Some(BestMult { planned: [best.clone(), best], mult: [vec![1.0; N_ZP], vec![1.0; N_ZP]] });
    let one = [vec![1.0; N_LA], vec![1.0; N_LA]];
    let mut bad = params();
    bad.level_age = Some(LevelAge { join: one.clone(), cancel: one.clone() });
    assert!(bad.validate().is_err(), "level_age needs cancel.best");
    let mut bad = p.clone();
    bad.level_age = Some(LevelAge { join: [vec![1.0; 3], vec![1.0; N_LA]], cancel: one.clone() });
    assert!(bad.validate().is_err(), "one multiplier per level-age bin");
    let rates = |q: &M1Params, seed: u64| {
        let r = free_run(q.clone(), seed, Who::Nobody, 1200);
        assert_eq!(r.obs.counts.anomalies, 0);
        let x = &r.obs.exposure;
        let (secs, osecs): (f64, f64) = (x.la_secs.iter().flatten().sum(), x.la_osecs.iter().flatten().sum());
        let f = &r.obs.sink.flow;
        let joins = f.iter().filter(|w| w.kind == ADD && w.off == Some(0)).count() as f64;
        let cancels = f.iter().filter(|w| w.kind == CANCEL && w.off == Some(0)).count() as f64;
        (joins / secs, cancels / osecs, r.stats.clone())
    };
    let (j0, c0, _) = rates(&p, 61);
    let mut pg = p.clone();
    pg.level_age = Some(LevelAge { join: [vec![4.0; N_LA], vec![4.0; N_LA]], cancel: one.clone() });
    pg.validate().unwrap();
    let (j1, _, s1) = rates(&pg, 61);
    let mut pk = p.clone();
    pk.level_age = Some(LevelAge { join: one.clone(), cancel: [vec![3.0; N_LA], vec![3.0; N_LA]] });
    let (_, c2, _) = rates(&pk, 61);
    eprintln!("m1_14: joins/s {j0:.2} → {j1:.2} (g 4); cancels per order-second at the best {c0:.3} → {c2:.3} (k 3)");
    assert!((2.0..6.0).contains(&(j1 / j0)), "joins follow g: {}", j1 / j0);
    assert!((2.4..3.8).contains(&(c2 / c0)), "best cancels follow k: {}", c2 / c0);
    let (j1b, _, s1b) = rates(&pg, 61);
    assert_eq!((j1, s1.events), (j1b, s1b.events), "deterministic");
}

/// M1-15 (M5, state-modulated excitation): validation; ρ ≡ 1 reproduces the run without ρ exactly (the thinning
/// draws come from their own blocks); a profile with ρ = 1 in half of the cells and 0.25 in the others thins children
/// only there, about 3/4 of those that fire in such cells; deterministic.
#[test]
fn m1_15_state_modulated_excitation() {
    let mut p = params();
    let decays = vec![1e4, 1e2, 1.0];
    let alpha: Vec<Vec<Vec<f64>>> = (0..4)
        .map(|c| (0..6).map(|par| decays.iter().map(|_| 0.03 + 0.01 * ((c + par) % 3) as f64).collect()).collect())
        .collect();
    p.hawkes = Some(Hawkes { decays: decays.clone(), alpha: alpha.clone(), rho: vec![] });
    let nc = p.n_cells();
    let mut bad = p.clone();
    bad.hawkes = Some(Hawkes { decays: decays.clone(), alpha: alpha.clone(), rho: vec![vec![1.0; nc - 1]; 4] });
    assert!(bad.validate().is_err(), "one ρ per state cell");
    bad.hawkes = Some(Hawkes { decays: decays.clone(), alpha: alpha.clone(), rho: vec![vec![0.0; nc]; 4] });
    assert!(bad.validate().is_err(), "ρ not all zero");
    let plain = free_run(p.clone(), 71, Who::Nobody, 600);
    let mut ones = p.clone();
    ones.hawkes = Some(Hawkes { decays: decays.clone(), alpha: alpha.clone(), rho: vec![vec![1.0; nc]; 4] });
    ones.validate().unwrap();
    let r1 = free_run(ones, 71, Who::Nobody, 600);
    assert_eq!(r1.stats.children_thinned, 0);
    assert_eq!(
        (r1.stats.children, r1.stats.events, r1.obs.sink.flow.len()),
        (plain.stats.children, plain.stats.events, plain.obs.sink.flow.len())
    );
    assert!(
        r1.obs.sink.flow.iter().zip(&plain.obs.sink.flow).all(|(a, b)| a.ts == b.ts && a.kind == b.kind),
        "ρ ≡ 1 is the plain run"
    );
    let mut half = p.clone();
    let prof: Vec<f64> = (0..nc).map(|x| if x % 2 == 0 { 1.0 } else { 0.25 }).collect();
    half.hawkes = Some(Hawkes { decays, alpha, rho: vec![prof; 4] });
    half.validate().unwrap();
    let r2 = free_run(half.clone(), 71, Who::Nobody, 600);
    let s = &r2.stats;
    eprintln!("m1_15: children {} fired {} thinned {}", s.children, s.children_fired, s.children_thinned);
    assert_eq!(r2.obs.counts.anomalies, 0);
    assert!(s.children_thinned > 0 && s.children_thinned < s.children);
    let settled = s.children_fired + s.children_thinned;
    assert!(
        settled <= s.children && s.children - settled < 50,
        "every child fires or is thinned (but those pending at the end)"
    );
    let r3 = free_run(half, 71, Who::Nobody, 600);
    assert_eq!((r3.stats.children_thinned, r3.stats.events), (s.children_thinned, s.events), "deterministic");
}

/// Market orders per second against a thin (< `edge`) and a thick (≥ `edge`) displayed queue at the opposite best,
/// from the flow rows (the state before row k + 1 holds after row k).
fn mkt_rates_by_hit_queue(run: &Run, edge: Qty) -> [f64; 2] {
    let rows = &run.obs.sink.flow;
    let (mut t, mut n) = ([0.0f64; 2], [0.0f64; 2]);
    for w in rows.windows(2) {
        let dt = (w[1].ts - w[0].ts) as f64 * 1e-9;
        for q in [w[1].st.qa, w[1].st.qb] {
            if q > 0 {
                t[usize::from(q >= edge)] += dt;
            }
        }
    }
    for r in rows.iter().filter(|r| r.kind == MKT && r.side != 0) {
        let q = if r.side > 0 { r.st.qa } else { r.st.qb };
        if q > 0 {
            n[usize::from(q >= edge)] += 1.0;
        }
    }
    [n[0] / t[0], n[1] / t[1]]
}

/// M1-16 (M6, hit-queue market-order intensity): validation; multipliers ≡ 1 reproduce the run without them exactly;
/// a multiplier 4 against queues below 200 shares and 1 above raises the market-order rate against thin queues,
/// relative to thick ones, about 4× over the plain run (baseline and thinned excitation alike); deterministic.
#[test]
fn m1_16_hit_queue_market_orders() {
    let mut p = params();
    let decays = vec![1e4, 1e2, 1.0];
    let alpha: Vec<Vec<Vec<f64>>> = (0..4)
        .map(|c| (0..6).map(|par| decays.iter().map(|_| 0.03 + 0.01 * ((c + par) % 3) as f64).collect()).collect())
        .collect();
    p.hawkes = Some(Hawkes { decays, alpha, rho: vec![] });
    let mq = |e: Vec<u64>, m: Vec<f64>| Some(MktQueue { edges: e, mult: [m.clone(), m] });
    let mut bad = p.clone();
    bad.mkt_queue = mq(vec![200], vec![1.0]);
    assert!(bad.validate().is_err(), "one multiplier per bin");
    bad.mkt_queue = mq(vec![200, 100], vec![1.0; 3]);
    assert!(bad.validate().is_err(), "ascending edges");
    bad.mkt_queue = mq(vec![200], vec![0.0, 1.0]);
    assert!(bad.validate().is_err(), "positive multipliers");
    let plain = free_run(p.clone(), 73, Who::Nobody, 1800);
    let mut ones = p.clone();
    ones.mkt_queue = mq(vec![200], vec![1.0, 1.0]);
    ones.validate().unwrap();
    let r1 = free_run(ones, 73, Who::Nobody, 1800);
    assert_eq!(r1.stats.children_thinned, 0);
    assert!(
        r1.obs.sink.flow.len() == plain.obs.sink.flow.len()
            && r1.obs.sink.flow.iter().zip(&plain.obs.sink.flow).all(|(a, b)| a.ts == b.ts && a.kind == b.kind),
        "multipliers ≡ 1 are the plain run"
    );
    let mut boost = p.clone();
    boost.mkt_queue = mq(vec![200], vec![4.0, 1.0]);
    boost.validate().unwrap();
    let r2 = free_run(boost.clone(), 73, Who::Nobody, 1800);
    assert_eq!(r2.obs.counts.anomalies, 0);
    assert!(r2.stats.children_thinned > 0, "excited market orders against thick queues are thinned");
    let (a, b) = (mkt_rates_by_hit_queue(&plain, 200), mkt_rates_by_hit_queue(&r2, 200));
    let gain = (b[0] / b[1]) / (a[0] / a[1]);
    eprintln!("m1_16: plain thin/thick {:.3}/{:.3}, boosted {:.3}/{:.3}, gain {gain:.2}", a[0], a[1], b[0], b[1]);
    assert!((3.0..5.3).contains(&gain), "gain {gain}");
    let r3 = free_run(boost, 73, Who::Nobody, 1800);
    assert_eq!((r3.stats.children_thinned, r3.stats.events), (r2.stats.children_thinned, r2.stats.events), "deterministic");
}

/// M1-17 (M7, market-order size by the queue hit): validation; templates that take the whole queue clear the opposite
/// best exactly (visible executed = displayed queue before, one level) on every market order; a template of half the
/// queue above 200 shares executes round(q / 2) there and the whole queue below; deterministic.
#[test]
fn m1_17_market_order_size_by_queue_hit() {
    let p = params();
    let take = |e: Vec<u64>, cells: Vec<Vec<[f64; 3]>>| Some(MktTake { edges: e, tpl: [cells.clone(), cells] });
    let mut bad = p.clone();
    bad.mkt_take = take(vec![200], vec![vec![[1.0, 1.0, 0.0]]]);
    assert!(bad.validate().is_err(), "one template list per bin");
    bad.mkt_take = take(vec![200], vec![vec![[1.0, 1.0, 0.0]], vec![]]);
    assert!(bad.validate().is_err(), "non-empty lists");
    bad.mkt_take = take(vec![0], vec![vec![[1.0, 1.0, 0.0]]; 2]);
    assert!(bad.validate().is_err(), "positive edges");
    bad.mkt_take = take(vec![200], vec![vec![[-0.5, 1.0, 0.0]]; 2]);
    assert!(bad.validate().is_err(), "non-negative templates");
    // (queue before, visible executed, levels) of every market order against a non-empty opposite side
    let hits = |r: &Run| -> Vec<(Qty, Qty, u32)> {
        r.obs
            .sink
            .flow
            .iter()
            .filter(|x| x.kind == MKT && x.side != 0)
            .map(|x| (if x.side > 0 { x.st.qa } else { x.st.qb }, x.vis_qty, x.levels))
            .filter(|h| h.0 > 0)
            .collect()
    };
    let mut all = p.clone();
    all.mkt_take = take(vec![200], vec![vec![[1.0, 1.0, 0.0]]; 2]);
    all.validate().unwrap();
    let r1 = free_run(all, 79, Who::Nobody, 1800);
    assert_eq!(r1.obs.counts.anomalies, 0);
    let h1 = hits(&r1);
    assert!(h1.len() > 200, "{} market orders", h1.len());
    assert!(h1.iter().all(|&(q, x, l)| x == q && l == 1), "take-all clears exactly the displayed queue");
    let mut half = p.clone();
    half.mkt_take = take(vec![200], vec![vec![[1.0, 1.0, 0.0]], vec![[0.5, 1.0, 0.0]]]);
    half.validate().unwrap();
    let r2 = free_run(half.clone(), 79, Who::Nobody, 1800);
    let h2 = hits(&r2);
    let thick: Vec<_> = h2.iter().filter(|h| h.0 >= 200).collect();
    assert!(thick.len() > 50, "{} thick hits", thick.len());
    assert!(thick.iter().all(|&&(q, x, _)| x == (q as f64 * 0.5).round() as Qty), "half the queue above 200");
    assert!(h2.iter().filter(|h| h.0 < 200).all(|&(q, x, _)| x == q), "whole queue below 200");
    let r3 = free_run(half, 79, Who::Nobody, 1800);
    assert_eq!(hits(&r3), h2, "deterministic");
    let plain = free_run(p, 79, Who::Nobody, 1800);
    let hp = hits(&plain);
    eprintln!("m1_17: market orders plain {}, take-all {}, half {}", hp.len(), h1.len(), h2.len());
}
