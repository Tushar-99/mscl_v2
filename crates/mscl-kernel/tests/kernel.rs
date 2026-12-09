//! Kernel tests K-1…K-12 (`reports/stage6_increment2.md` §2).

use mscl_core::*;
use mscl_engine::testgen::{GenCfg, StreamGen};
use mscl_engine::Engine;
use mscl_kernel::latency::{LatencyProfile, LatencySpec};
use mscl_kernel::rng::streams;
use mscl_kernel::testkit::{digest_expected, ChaosAgent, ChaosLog, PoissonNoise, ViewDigest};
use mscl_kernel::*;
use mscl_profile::Profile;
use rustc_hash::FxHashMap;
use std::cell::RefCell;
use std::hash::{Hash, Hasher};
use std::rc::Rc;

const T0: TsNs = 34_200_000_000_000; // 09:30
const SEC: TsNs = 1_000_000_000;
const CENTER: Price = 1_000_000; // $100.00

fn h(d: &ViewDigest) -> u64 {
    let mut s = rustc_hash::FxHasher::default();
    d.hash(&mut s);
    s.finish()
}

// ------------------------------------------------------------------------------------------------ recorders

/// Collects engine envelopes and arrivals.
#[derive(Default)]
struct Tape {
    envs: Vec<Envelope>,
    arrivals: Vec<(TsNs, u32, Inbound)>,
}
struct TapeRec(Rc<RefCell<Tape>>);
impl Recorder for TapeRec {
    fn arrival(&mut self, t: TsNs, src: u32, msg: &Inbound) {
        self.0.borrow_mut().arrivals.push((t, src, msg.clone()));
    }
    fn engine(&mut self, evs: &[Envelope]) {
        self.0.borrow_mut().envs.extend_from_slice(evs);
    }
}

/// Checks channel causality / FIFO and stores expected view digests per feed batch for the given subscriptions.
struct CheckRec {
    subs: Vec<Subscription>,
    /// (subscription index, batch id) → digest hash
    expected: FxHashMap<(usize, u64), u64>,
    min_lat: FxHashMap<OwnerId, [TsNs; 5]>,
    last_delivery: FxHashMap<(OwnerId, u8), TsNs>,
    last_arrival: FxHashMap<u32, TsNs>,
    pending_actions: FxHashMap<OwnerId, std::collections::VecDeque<TsNs>>,
    errors: Vec<String>,
    deliveries: Vec<(OwnerId, TsNs, TsNs, DeliveryKind)>,
    new_ids: Vec<OrderId>,
}
impl CheckRec {
    fn new(subs: Vec<Subscription>, min_lat: FxHashMap<OwnerId, [TsNs; 5]>) -> Self {
        let mut r = CheckRec {
            subs,
            expected: FxHashMap::default(),
            min_lat,
            last_delivery: FxHashMap::default(),
            last_arrival: FxHashMap::default(),
            pending_actions: FxHashMap::default(),
            errors: Vec::new(),
            deliveries: Vec::new(),
            new_ids: Vec::new(),
        };
        let empty = PublicBook::new();
        for (i, s) in r.subs.clone().iter().enumerate() {
            r.expected.insert((i, 0), h(&digest_expected(s, &empty)));
        }
        r
    }
}
struct SharedCheck(Rc<RefCell<CheckRec>>);
impl Recorder for SharedCheck {
    fn arrival(&mut self, t: TsNs, src: u32, msg: &Inbound) {
        let mut c = self.0.borrow_mut();
        if let Some(&l) = c.last_arrival.get(&src) {
            if t < l {
                c.errors.push(format!("arrivals of source {src} out of order: {t} < {l}"));
            }
        }
        c.last_arrival.insert(src, t);
        if (src as usize) < BG_SRC_BASE as usize {
            // agent message: must match the next action it sent, at the promised arrival time
            match c.pending_actions.get_mut(&src).and_then(|q| q.pop_front()) {
                Some(ta) if ta == t => {}
                other => c.errors.push(format!("agent {src} arrival at {t} does not match sent action {other:?}")),
            }
        }
        match msg {
            Inbound::New(o) => c.new_ids.push(o.id),
            Inbound::Replace { new_id, .. } => c.new_ids.push(*new_id),
            _ => {}
        }
    }
    fn md_batch(&mut self, b: &Batch, book: &PublicBook) {
        let mut c = self.0.borrow_mut();
        for i in 0..c.subs.len() {
            let d = h(&digest_expected(&c.subs[i], book));
            c.expected.insert((i, b.id), d);
        }
    }
    fn delivery(&mut self, owner: OwnerId, t: TsNs, engine_ts: TsNs, kind: DeliveryKind, _n: usize) {
        let mut c = self.0.borrow_mut();
        let (ch, layer) = match kind {
            DeliveryKind::Reports => (0u8, 2usize),
            _ => (1u8, 3usize),
        };
        let min = c.min_lat[&owner][layer];
        if t < engine_ts + min {
            c.errors.push(format!("owner {owner} delivery at {t} earlier than engine {engine_ts} + min {min}"));
        }
        if let Some(&l) = c.last_delivery.get(&(owner, ch)) {
            if t < l {
                c.errors.push(format!("owner {owner} channel {ch} not FIFO: {t} < {l}"));
            }
        }
        c.last_delivery.insert((owner, ch), t);
        c.deliveries.push((owner, t, engine_ts, kind));
    }
    fn action(&mut self, owner: OwnerId, t_local: TsNs, t_sent: TsNs, t_arrive: TsNs, a: &Action) {
        let mut c = self.0.borrow_mut();
        let layer = if a.is_cancel_type() { 1 } else { 0 };
        let m = c.min_lat[&owner];
        if t_sent < t_local + m[4] || t_arrive < t_sent + m[layer] {
            c.errors.push(format!("owner {owner} action timing {t_local}/{t_sent}/{t_arrive} below minimum latency"));
        }
        c.pending_actions.entry(owner).or_default().push_back(t_arrive);
    }
}

// ------------------------------------------------------------------------------------------------ helpers

fn noise(sim: &Sim, comp: u64, rate: f64) -> PoissonNoise {
    let k = sim.key();
    PoissonNoise::new(k.stream(streams::LA_ARRIVALS, comp), k.stream(streams::LA_MARKS, comp), rate, CENTER)
}

fn custom_profiles() -> Vec<LatencyProfile> {
    let cubic = LatencySpec::Cubic { min_ns: 2_000, a_ns: 3_000.0, clip: 0.1 };
    let emp = LatencySpec::Empirical { samples_ns: vec![40_000, 55_000, 61_000, 90_000, 250_000, 1_200_000] };
    let load = LatencySpec::Load {
        base: Box::new(LatencySpec::Lognormal { min_ns: 20_000, median_ns: 80_000, p99_ns: 900_000, max_ns: None }),
        kappa: 1.0,
        rate_ref_per_s: 5_000.0,
        cong_ns: 200_000.0,
    };
    vec![
        LatencyProfile::builtin("colo_fast").unwrap(),
        LatencyProfile::builtin("colo_typical").unwrap(),
        LatencyProfile::builtin("remote").unwrap(),
        LatencyProfile {
            name: "mixed".into(),
            entry: cubic.clone(),
            cancel: LatencySpec::Constant { ns: 1_000 }, // cancels faster than entries: FIFO must still hold
            ack: emp,
            feed: load,
            compute: LatencySpec::Lognormal { min_ns: 500, median_ns: 2_000, p99_ns: 30_000, max_ns: None },
            note: "test".into(),
        },
    ]
}

struct ChaosRun {
    logs: Vec<(Subscription, Rc<RefCell<ChaosLog>>)>,
    check: Rc<RefCell<CheckRec>>,
    sim: Sim,
}

/// PoissonNoise background plus four ChaosAgents with different subscriptions and latency profiles.
fn chaos_run(seed: u64, seconds: TsNs, bg_rate: f64, step_checks: bool) -> ChaosRun {
    let profile = Profile::nasdaq_equity();
    let mut sim = Sim::new(profile, SimConfig { seed, run: 1, start_ns: T0, first_order_id: 1 });
    let nz = noise(&sim, 0, bg_rate);
    sim.add_background(Box::new(nz));
    let subs = [
        Subscription::Mbo,
        Subscription::Mbp { depth: 5 },
        Subscription::L1,
        Subscription::Snapshot { depth: 3, every_ns: 1_000_000 },
    ];
    let lats = custom_profiles();
    let mut logs = Vec::new();
    let mut min_lat = FxHashMap::default();
    for (k, sub) in subs.iter().enumerate() {
        let a = ChaosAgent::new(2_000_000.0, CENTER, 100, 0.3, true);
        logs.push((*sub, a.log.clone()));
        let lp = lats[k].clone();
        let m = lp.build().unwrap().map(|l| l.min_ns());
        let owner = sim.add_agent(Box::new(a), AgentCfg { latency: lp, sub: *sub });
        min_lat.insert(owner, m);
    }
    let check = Rc::new(RefCell::new(CheckRec::new(subs.to_vec(), min_lat)));
    sim.set_recorder(Box::new(SharedCheck(check.clone())));
    sim.start();
    let end = T0 + seconds * SEC;
    let mut steps = 0u64;
    while sim.peek_time().is_some_and(|t| t <= end) {
        sim.step();
        steps += 1;
        if step_checks {
            publisher_matches_engine(&sim, steps.is_multiple_of(1000));
        }
    }
    sim.finish();
    ChaosRun { logs, check, sim }
}

/// The publisher's visible book equals the engine's displayed book (levels; optionally every order).
fn publisher_matches_engine(sim: &Sim, orders: bool) {
    let eb = sim.engine().book();
    let pb = sim.publisher().book();
    for side in [Side::Buy, Side::Sell] {
        let want: Vec<(Price, Qty, u32)> = eb
            .levels_from_best(side)
            .filter(|(_, l)| l.disp > 0)
            .map(|(p, l)| (*p, l.disp, l.classes[0].len + l.classes[1].len))
            .collect();
        assert_eq!(pb.all_levels(side), want, "visible levels differ on {side:?}");
        if orders {
            for (p, _, _) in &want {
                for (id, q) in pb.orders_at(side, *p) {
                    // the feed carries public ids (a keyed permutation of the engine's)
                    let eid = sim.publisher().public_ids().unmap(id);
                    let n = eb.node(eb.get(eid).expect("published order is resting"));
                    assert_eq!((n.disp, n.price, n.side), (q, *p, side), "order {id}");
                }
            }
        }
    }
    assert_eq!(pb.anomalies, 0);
}

// ------------------------------------------------------------------------------------------------ K-4

/// K-4: with no agents, a scripted stream through the kernel gives exactly the engine's direct output.
#[test]
fn k04_script_through_kernel_equals_direct_engine() {
    for (seed, cfg) in [
        (11, GenCfg::default()),
        (12, GenCfg { edge_cases: false, sessions: false, ..GenCfg::default() }),
        (13, GenCfg { width_ticks: 3, ..GenCfg::default() }),
    ] {
        let p = Profile::nasdaq_equity();
        let mut g = StreamGen::new(seed, p.clone(), cfg);
        let msgs: Vec<TimedInbound> = (0..100_000).map(|_| g.next_msg()).collect();
        let mut direct = Engine::new(p.clone());
        let mut want = Vec::new();
        for m in &msgs {
            want.extend_from_slice(direct.process(m.ts, &m.msg));
        }
        let tape = Rc::new(RefCell::new(Tape::default()));
        let mut sim = Sim::new(p, SimConfig { seed, first_order_id: 1 << 40, ..SimConfig::default() });
        sim.add_script(msgs.clone());
        sim.set_recorder(Box::new(TapeRec(tape.clone())));
        sim.run_until(TsNs::MAX);
        let t = tape.borrow();
        assert_eq!(t.arrivals.len(), msgs.len());
        assert!(t.arrivals.iter().zip(&msgs).all(|(a, m)| a.0 == m.ts && a.2 == m.msg), "arrival order changed");
        assert_eq!(t.envs, want, "seed {seed}: kernel output differs from the direct engine");
    }
}

// ------------------------------------------------------------------------------------------------ K-5, K-6, K-10

/// K-5 causality and FIFO, K-6 firewall view check (T-19 core), K-10 anonymous ids, plus report-stream sanity.
#[test]
fn k05_k06_k10_chaos_run() {
    let r = chaos_run(2026, 20, 8_000.0, true);
    let c = r.check.borrow();
    assert!(
        c.errors.is_empty(),
        "{} kernel check errors, first: {:?}",
        c.errors.len(),
        &c.errors[..c.errors.len().min(5)]
    );
    // K-10: exchange ids are one increasing sequence in arrival order
    assert!(c.new_ids.windows(2).all(|w| w[0] < w[1]), "order ids not assigned in arrival order");
    let mut totals = ChaosLog::default();
    for (k, (sub, log)) in r.logs.iter().enumerate() {
        let l = log.borrow();
        assert!(l.violations.is_empty(), "{sub:?}: {:?}", &l.violations[..l.violations.len().min(5)]);
        assert_eq!(l.local_time_regressions, 0, "{sub:?}");
        // K-6: every recorded view equals the publisher's state after the same feed batch. Snapshot subscribers'
        // books change only on snapshot packets, so only those are compared for them.
        let snapshot_sub = matches!(sub, Subscription::Snapshot { .. });
        let mut checked = 0;
        for (seq, has_snap, d) in &l.views {
            if snapshot_sub && !has_snap {
                continue;
            }
            assert_eq!(c.expected.get(&(k, *seq)).copied(), Some(h(d)), "{sub:?}: view after feed batch {seq} differs");
            checked += 1;
        }
        assert!(checked > 1000, "{sub:?}: only {checked} views checked");
        totals.fills += l.fills;
        totals.too_late += l.too_late;
        totals.fills_while_cancel_pending += l.fills_while_cancel_pending;
        totals.unknown += l.unknown;
        for j in 0..4 {
            totals.unknown_by_state[j] += l.unknown_by_state[j];
        }
        totals.rejects += l.rejects;
        totals.post_only_rejects += l.post_only_rejects;
        totals.acks += l.acks;
    }
    // coverage: the races of strategy_interface.md §5 actually happened
    assert!(totals.fills > 1000, "{totals:?}");
    assert!(totals.too_late > 10, "{totals:?}");
    assert!(totals.fills_while_cancel_pending > 10, "{totals:?}");
    assert!(totals.unknown > 0 && totals.post_only_rejects > 0, "{totals:?}");
    eprintln!("chaos totals: {totals:?}; kernel {:?}", r.sim.stats);
}

/// K-6 for snapshot subscribers: each snapshot equals the publisher's top-N at the snapshot's batch, and snapshots
/// arrive on the configured cadence (K-12).
#[test]
fn k06_k12_snapshot_content_and_cadence() {
    let r = chaos_run(7, 5, 5_000.0, false);
    let c = r.check.borrow();
    let (k, (sub, log)) =
        r.logs.iter().enumerate().find(|(_, (s, _))| matches!(s, Subscription::Snapshot { .. })).unwrap();
    let Subscription::Snapshot { every_ns, .. } = *sub else { unreachable!() };
    let owner = k as OwnerId + 1;
    let snaps: Vec<TsNs> = c
        .deliveries
        .iter()
        .filter(|d| d.0 == owner && matches!(d.3, DeliveryKind::Snapshot { .. }))
        .map(|d| d.2)
        .collect();
    // the last tick is at the end time; its delivery (after feed latency) can fall after the run ends
    let ticks = 5 * SEC / every_ns;
    assert!(snaps.len() as TsNs == ticks || snaps.len() as TsNs == ticks - 1, "{} snapshots", snaps.len());
    assert!(snaps.iter().enumerate().all(|(i, &t)| t == T0 + (i as TsNs + 1) * every_ns), "snapshot cadence");
    // every snapshot packet leaves the subscriber's book equal to the publisher's top-N at that feed batch
    let l = log.borrow();
    let snap_views: Vec<_> = l.views.iter().filter(|v| v.1).collect();
    assert_eq!(snap_views.len(), snaps.len());
    for (seq, _, d) in snap_views {
        assert_eq!(c.expected.get(&(k, *seq)), Some(&h(d)), "snapshot at feed batch {seq}");
    }
}

// ------------------------------------------------------------------------------------------------ K-9

fn hash_run(seed: u64, run: u64) -> (String, u64) {
    let mut sim = Sim::new(Profile::nasdaq_equity(), SimConfig { seed, run, start_ns: T0, first_order_id: 1 });
    let nz = noise(&sim, 0, 5_000.0);
    sim.add_background(Box::new(nz));
    for (k, lp) in custom_profiles().into_iter().enumerate() {
        let sub = [Subscription::Mbo, Subscription::Mbp { depth: 3 }, Subscription::L1, Subscription::Mbo][k];
        sim.add_agent(Box::new(ChaosAgent::new(1_000_000.0, CENTER, 100, 0.2, false)), AgentCfg { latency: lp, sub });
    }
    let rec = Rc::new(RefCell::new(None::<String>));
    struct Fin(HashRecorder, Rc<RefCell<Option<String>>>);
    impl Recorder for Fin {
        fn arrival(&mut self, t: TsNs, s: u32, m: &Inbound) {
            self.0.arrival(t, s, m)
        }
        fn engine(&mut self, e: &[Envelope]) {
            self.0.engine(e)
        }
        fn delivery(&mut self, o: OwnerId, t: TsNs, e: TsNs, k: DeliveryKind, n: usize) {
            self.0.delivery(o, t, e, k, n)
        }
        fn action(&mut self, o: OwnerId, a: TsNs, b: TsNs, c: TsNs, x: &Action) {
            self.0.action(o, a, b, c, x);
            *self.1.borrow_mut() = Some(self.0.hex());
        }
    }
    sim.set_recorder(Box::new(Fin(HashRecorder::default(), rec.clone())));
    sim.run_until(T0 + 5 * SEC);
    let ev = sim.stats.events;
    let h = rec.borrow().clone().unwrap();
    (h, ev)
}

/// K-9: same (seed, run) → identical log hash; another seed or run → different.
#[test]
fn k09_determinism() {
    let a = hash_run(42, 1);
    assert_eq!(a, hash_run(42, 1));
    assert_ne!(a.0, hash_run(43, 1).0);
    assert_ne!(a.0, hash_run(42, 2).0);
}

// ------------------------------------------------------------------------------------------------ K-3

/// K-3 (CRN): the background's wake-up times and per-wake random marks do not depend on whether strategies are
/// present; only what the state-dependent mapping turns them into can differ.
#[test]
fn k03_background_draws_unchanged_by_strategies() {
    type Wakes = Vec<(TsNs, [u64; 4], Option<Inbound>)>;
    let run = |with_agents: bool| -> Wakes {
        let mut sim =
            Sim::new(Profile::nasdaq_equity(), SimConfig { seed: 5, run: 3, start_ns: T0, first_order_id: 1 });
        let mut nz = noise(&sim, 0, 10_000.0);
        let sent = Rc::new(RefCell::new(Vec::new()));
        nz.sent = Some(sent.clone());
        sim.add_background(Box::new(nz));
        if with_agents {
            for lp in custom_profiles() {
                let a = ChaosAgent::new(200_000.0, CENTER, 100, 0.5, false);
                sim.add_agent(Box::new(a), AgentCfg { latency: lp, sub: Subscription::Mbo });
            }
        }
        sim.run_until(T0 + 3 * SEC);
        let v = sent.borrow().clone();
        v
    };
    let (a, b) = (run(false), run(true));
    assert!(a.len() > 25_000);
    assert_eq!(a.len(), b.len(), "number of background wake-ups");
    assert!(a.iter().zip(&b).all(|(x, y)| x.0 == y.0 && x.1 == y.1), "wake times or mark draws differ");
    // the strategies do change what the background ends up sending (impact on its state-dependent choices)
    let differ = a.iter().zip(&b).filter(|(x, y)| x.2 != y.2).count();
    assert!(differ > 0, "strategies had no effect at all");
}

// ------------------------------------------------------------------------------------------------ K-8

/// Sends one IOC buy at the best ask when the first offer appears.
struct Sniper {
    won: Rc<RefCell<Option<bool>>>,
    sent: bool,
}
impl Agent for Sniper {
    fn on_md(&mut self, cx: &mut Ctx, m: &MdMsg) {
        if let (false, MdMsg::Bbo { ask: Some((px, q)), .. }) = (self.sent, m) {
            self.sent = true;
            cx.submit(OrderSpec::limit(Side::Buy, *px, *q).ioc());
        }
    }
    fn on_report(&mut self, _cx: &mut Ctx, r: &ExecReport) {
        match r.r {
            Report::Fill { .. } => *self.won.borrow_mut() = Some(true),
            Report::Expired { .. } => *self.won.borrow_mut() = Some(false),
            _ => {}
        }
    }
}

fn race(seed: u64) -> (bool, bool) {
    let mut sim = Sim::new(Profile::nasdaq_equity(), SimConfig { seed, run: 0, start_ns: T0, first_order_id: 1000 });
    let sell = NewOrder {
        id: 1,
        owner: BACKGROUND_OWNER,
        side: Side::Sell,
        ord_type: OrdType::Limit,
        price: Some(CENTER),
        qty: 100,
        display: None,
        tif: Tif::Day,
        post_only: false,
        non_displayed: false,
        elo: false,
        stp: None,
    };
    sim.add_script(vec![TimedInbound { ts: T0 + 10, msg: Inbound::New(sell) }]);
    let w1 = Rc::new(RefCell::new(None));
    let w2 = Rc::new(RefCell::new(None));
    for w in [&w1, &w2] {
        let cfg = AgentCfg { latency: LatencyProfile::constant(5_000), sub: Subscription::L1 };
        sim.add_agent(Box::new(Sniper { won: w.clone(), sent: false }), cfg);
    }
    sim.run_until(T0 + SEC);
    let (a, b) = (w1.borrow().unwrap(), w2.borrow().unwrap());
    (a, b)
}

/// K-8: same-nanosecond arrivals have no systematic winner, and the outcome is reproducible.
#[test]
fn k08_tie_fairness() {
    let n = 4_000;
    let mut first = 0;
    for s in 0..n {
        let (a, b) = race(s);
        assert!(a ^ b, "exactly one sniper must win");
        first += a as u32;
    }
    let p = first as f64 / n as f64;
    let sd = (0.25 / n as f64).sqrt();
    eprintln!("tie races: agent 1 won {first} of {n} ({p:.4}; 4 sd = {:.4})", 4.0 * sd);
    assert!((p - 0.5).abs() < 4.0 * sd, "agent 1 won {p:.3} of identical races (expected 0.5 ± {:.3})", 4.0 * sd);
    assert_eq!(race(17), race(17));
}

// ------------------------------------------------------------------------------------------------ K-7, K-11

#[derive(Default)]
struct Script7 {
    reps: Vec<(TsNs, Report)>,
    md: Vec<(TsNs, MdMsg)>,
}
struct Poster {
    log: Rc<RefCell<Script7>>,
    cl: Option<ClOrdId>,
}
impl Agent for Poster {
    fn on_start(&mut self, cx: &mut Ctx) {
        // rest a sell at $100.00, then try to cancel it 30 µs later
        self.cl = Some(cx.submit(OrderSpec::limit(Side::Sell, CENTER, 100)));
        cx.set_timer(30_000, 1);
    }
    fn on_timer(&mut self, cx: &mut Ctx, _tag: u64) {
        cx.cancel(self.cl.unwrap());
        cx.cancel(424_242); // never submitted
    }
    fn on_report(&mut self, cx: &mut Ctx, r: &ExecReport) {
        self.log.borrow_mut().reps.push((cx.now(), r.r.clone()));
    }
    fn on_md(&mut self, cx: &mut Ctx, m: &MdMsg) {
        self.log.borrow_mut().md.push((cx.now(), m.clone()));
    }
}

/// K-7 (T-17 through the kernel): exact report sequence, client-id translation and timing when a background
/// order fills the strategy's order while its cancel is in flight.
#[test]
fn k07_cancel_fill_race_exact_sequence() {
    let mut sim = Sim::new(Profile::nasdaq_equity(), SimConfig { seed: 1, run: 0, start_ns: T0, first_order_id: 1000 });
    // entry 10 µs, cancel 10 µs, ack 7 µs, feed 4 µs
    let lp = LatencyProfile {
        name: "k07".into(),
        entry: LatencySpec::Constant { ns: 10_000 },
        cancel: LatencySpec::Constant { ns: 10_000 },
        ack: LatencySpec::Constant { ns: 7_000 },
        feed: LatencySpec::Constant { ns: 4_000 },
        compute: LatencySpec::Constant { ns: 0 },
        note: String::new(),
    };
    let log = Rc::new(RefCell::new(Script7::default()));
    sim.add_agent(Box::new(Poster { log: log.clone(), cl: None }), AgentCfg { latency: lp, sub: Subscription::L1 });
    // a background buyer takes 60 shares at T0+35 µs and 40 shares at T0+38 µs; the cancel arrives at T0+40 µs
    let buy = |id, ts, qty| TimedInbound {
        ts,
        msg: Inbound::New(NewOrder {
            id,
            owner: BACKGROUND_OWNER,
            side: Side::Buy,
            ord_type: OrdType::Limit,
            price: Some(CENTER),
            qty,
            display: None,
            tif: Tif::Ioc,
            post_only: false,
            non_displayed: false,
            elo: false,
            stp: None,
        }),
    };
    sim.add_script(vec![buy(1, T0 + 35_000, 60), buy(2, T0 + 38_000, 40)]);
    sim.run_until(T0 + SEC);
    let l = log.borrow();
    let id = sim.publisher().public_ids().map(1000); // reports carry the public id of engine id 1000
    let want = vec![
        (T0 + 17_000, Report::Ack { cl: 1, id }),
        (T0 + 42_000, Report::Fill { cl: 1, id, trade: 1, price: CENTER, qty: 60, leaves: 40, liq: Liquidity::Add }),
        (T0 + 45_000, Report::Fill { cl: 1, id, trade: 2, price: CENTER, qty: 40, leaves: 0, liq: Liquidity::Add }),
        (T0 + 47_000, Report::CancelReject { cl: 1, reason: CancelRejectReason::TooLate, new_cl: None }),
        (T0 + 47_000, Report::CancelReject { cl: 424_242, reason: CancelRejectReason::Unknown, new_cl: None }),
    ];
    assert_eq!(l.reps, want);
    // L1 feed: offer appears 4 µs after the engine accepted it; trades and BBO changes follow with the same lag
    assert_eq!(l.md[0], (T0 + 14_000, MdMsg::Bbo { bid: None, ask: Some((CENTER, 100)) }));
    assert!(l.md.contains(&(T0 + 42_000, MdMsg::Bbo { bid: None, ask: None })));
}

/// K-11: load-dependent latency grows with the venue message rate (eq. 14).
#[test]
fn k11_load_dependent_latency() {
    let mean_feed_lag = |rate: f64| {
        let mut sim =
            Sim::new(Profile::nasdaq_equity(), SimConfig { seed: 3, run: 0, start_ns: T0, first_order_id: 1 });
        let nz = noise(&sim, 0, rate);
        sim.add_background(Box::new(nz));
        let lp = LatencyProfile {
            feed: LatencySpec::Load {
                base: Box::new(LatencySpec::Constant { ns: 10_000 }),
                kappa: 1.0,
                rate_ref_per_s: 1_000.0,
                cong_ns: 100_000.0,
            },
            ..LatencyProfile::constant(10_000)
        };
        let min = [10_000; 5];
        let check = Rc::new(RefCell::new(CheckRec::new(vec![], [(1, min)].into_iter().collect())));
        sim.add_agent(
            Box::new(ChaosAgent::new(1e12, CENTER, 100, 0.0, false)),
            AgentCfg { latency: lp, sub: Subscription::L1 },
        );
        sim.set_recorder(Box::new(SharedCheck(check.clone())));
        sim.run_until(T0 + 2 * SEC);
        let c = check.borrow();
        assert!(c.errors.is_empty(), "{:?}", &c.errors[..c.errors.len().min(3)]);
        let lags: Vec<f64> = c.deliveries.iter().map(|d| (d.1 - d.2) as f64).collect();
        lags.iter().sum::<f64>() / lags.len() as f64
    };
    let (lo, hi) = (mean_feed_lag(500.0), mean_feed_lag(20_000.0));
    // at 20k msg/s the congestion term is ≈ (20k − 1k)/1k · 100 µs ≈ 1.9 ms; FIFO queueing only adds to it
    assert!(lo < 20_000.0, "low-rate mean lag {lo}");
    assert!(hi > 1_500_000.0, "high-rate mean lag {hi}");
}

/// Sessions reach every agent (even without a data subscription), and orders sent into a halt are rejected.
#[test]
fn session_messages_and_halt_rejects() {
    #[derive(Default)]
    struct S {
        states: Vec<SessionState>,
        rejects: Vec<RejectReason>,
    }
    struct A(Rc<RefCell<S>>);
    impl Agent for A {
        fn on_md(&mut self, cx: &mut Ctx, m: &MdMsg) {
            if let MdMsg::Session { state } = m {
                self.0.borrow_mut().states.push(*state);
                if *state == SessionState::Halted {
                    cx.submit(OrderSpec::limit(Side::Buy, CENTER, 10));
                }
            }
        }
        fn on_report(&mut self, _cx: &mut Ctx, r: &ExecReport) {
            if let Report::Reject { reason, .. } = r.r {
                self.0.borrow_mut().rejects.push(reason);
            }
        }
    }
    let mut sim = Sim::new(Profile::nasdaq_equity(), SimConfig { start_ns: T0, ..SimConfig::default() });
    let s = Rc::new(RefCell::new(S::default()));
    sim.add_agent(
        Box::new(A(s.clone())),
        AgentCfg { latency: LatencyProfile::constant(1_000), sub: Subscription::None },
    );
    let cmd = |ts, cmd| TimedInbound { ts, msg: Inbound::Session { cmd } };
    sim.add_script(vec![cmd(T0 + 100, SessionCmd::Halt), cmd(T0 + 1_000_000, SessionCmd::Resume)]);
    sim.run_until(T0 + SEC);
    let s = s.borrow();
    assert_eq!(s.states, vec![SessionState::Halted, SessionState::Continuous]);
    assert_eq!(s.rejects, vec![RejectReason::Session]);
}

/// FIFO order entry: a cancel with a much smaller latency than the order never overtakes it.
#[test]
fn fifo_cancel_never_overtakes_its_order() {
    struct A {
        n: u32,
        log: Rc<RefCell<Vec<Report>>>,
    }
    impl Agent for A {
        fn on_start(&mut self, cx: &mut Ctx) {
            cx.set_timer(1_000, 0);
        }
        fn on_timer(&mut self, cx: &mut Ctx, _t: u64) {
            let px = CENTER - 100 * (1 + cx.rng().below(20) as i64);
            let cl = cx.submit(OrderSpec::limit(Side::Buy, px, 100));
            cx.cancel(cl);
            self.n += 1;
            if self.n < 2_000 {
                cx.set_timer(5_000, 0);
            }
        }
        fn on_report(&mut self, _cx: &mut Ctx, r: &ExecReport) {
            self.log.borrow_mut().push(r.r.clone());
        }
    }
    let lp = LatencyProfile {
        name: "slow entry, fast cancel".into(),
        entry: LatencySpec::Lognormal { min_ns: 10_000, median_ns: 200_000, p99_ns: 5_000_000, max_ns: None },
        cancel: LatencySpec::Constant { ns: 100 },
        ack: LatencySpec::Constant { ns: 100 },
        feed: LatencySpec::Constant { ns: 100 },
        compute: LatencySpec::Constant { ns: 0 },
        note: String::new(),
    };
    let mut sim = Sim::new(Profile::nasdaq_equity(), SimConfig { seed: 9, start_ns: T0, ..SimConfig::default() });
    let log = Rc::new(RefCell::new(Vec::new()));
    sim.add_agent(Box::new(A { n: 0, log: log.clone() }), AgentCfg { latency: lp, sub: Subscription::None });
    sim.run_until(T0 + 60 * SEC);
    let l = log.borrow();
    let acks = l.iter().filter(|r| matches!(r, Report::CancelAck { .. })).count();
    let unknown = l.iter().filter(|r| matches!(r, Report::CancelReject { .. })).count();
    assert_eq!((acks, unknown), (2_000, 0));
}

/// Long soak of the K-5 / K-6 / K-10 checks over many seeds (MSCL_SOAK_SEEDS, MSCL_SOAK_SECONDS,
/// MSCL_SOAK_THREADS), with the publisher-vs-engine check after every kernel event.
#[test]
#[ignore]
fn k05_soak_many_seeds() {
    let env = |k: &str, d: u64| std::env::var(k).ok().and_then(|v| v.parse().ok()).unwrap_or(d);
    let (seeds, secs, threads) =
        (env("MSCL_SOAK_SEEDS", 32), env("MSCL_SOAK_SECONDS", 60), env("MSCL_SOAK_THREADS", 8));
    let next = std::sync::atomic::AtomicU64::new(0);
    let done = std::sync::Mutex::new(Vec::new());
    std::thread::scope(|s| {
        for _ in 0..threads {
            s.spawn(|| loop {
                let seed = next.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
                if seed >= seeds {
                    break;
                }
                let r = chaos_run(1000 + seed, secs as TsNs, 8_000.0, true);
                let c = r.check.borrow();
                assert!(c.errors.is_empty(), "seed {seed}: {:?}", &c.errors[..c.errors.len().min(3)]);
                assert!(c.new_ids.windows(2).all(|w| w[0] < w[1]), "seed {seed}: ids");
                let mut views = 0;
                for (k, (sub, log)) in r.logs.iter().enumerate() {
                    let l = log.borrow();
                    assert!(l.violations.is_empty(), "seed {seed} {sub:?}: {:?}", &l.violations[..1]);
                    assert_eq!(l.local_time_regressions, 0);
                    for (seq, has_snap, d) in &l.views {
                        if matches!(sub, Subscription::Snapshot { .. }) && !has_snap {
                            continue;
                        }
                        assert_eq!(c.expected.get(&(k, *seq)).copied(), Some(h(d)), "seed {seed} {sub:?} batch {seq}");
                        views += 1;
                    }
                }
                done.lock().unwrap().push((seed, r.sim.stats.events, r.sim.stats.arrivals, views));
            });
        }
    });
    let d = done.into_inner().unwrap();
    let (ev, arr, views): (u64, u64, u64) = d.iter().fold((0, 0, 0), |a, x| (a.0 + x.1, a.1 + x.2, a.2 + x.3 as u64));
    eprintln!("soak: {} seeds x {secs} s: {ev} kernel events, {arr} engine arrivals, {views} views checked", d.len());
    assert_eq!(d.len() as u64, seeds);
}
