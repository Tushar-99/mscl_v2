//! Information firewall (Stage 8 increment 2): T-19 perturbation audit, leak canaries, no future information.
//!
//! A probe wraps a strategy and records every input it receives (local time, feed sequence and content). The same run
//! is repeated with engine-only information perturbed: hidden orders that never trade, with distinctive "canary"
//! sizes; an extra participant that only listens; another participant whose hidden orders consume engine order ids.
//! What every original strategy receives and does must be identical; for the last perturbation, identical up to a
//! renaming of order ids, and the renaming must not encode the number of orders the strategy did not see.

use mscl_core::*;
use mscl_kernel::latency::LatencyProfile;
use mscl_kernel::rng::streams;
use mscl_kernel::testkit::{ChaosAgent, PoissonNoise};
use mscl_kernel::*;
use mscl_profile::Profile;
use std::cell::RefCell;
use std::rc::Rc;

const T0: TsNs = 34_200_000_000_000;
const SEC: TsNs = 1_000_000_000;
const CENTER: Price = 1_000_000;
/// Distinctive sizes of the planted hidden orders.
const CANARIES: [Qty; 4] = [7_717, 31_337, 4_242, 9_901];

type Log = Rc<RefCell<Vec<String>>>;

/// Records every input of the wrapped agent; actions are recorded by the kernel recorder.
struct Probe<A: Agent> {
    inner: A,
    log: Log,
}
impl<A: Agent> Probe<A> {
    fn note(&self, cx: &Ctx, what: String) {
        self.log.borrow_mut().push(format!("{} f{} {what}", cx.now(), cx.book().feed_seq));
    }
}
impl<A: Agent> Agent for Probe<A> {
    fn on_start(&mut self, cx: &mut Ctx) {
        self.note(cx, "start".into());
        self.inner.on_start(cx)
    }
    fn on_md(&mut self, cx: &mut Ctx, m: &MdMsg) {
        self.note(cx, format!("md {m:?}"));
        self.inner.on_md(cx, m)
    }
    fn batch_callbacks(&self) -> bool {
        self.inner.batch_callbacks()
    }
    fn on_md_batch(&mut self, cx: &mut Ctx, ms: &[MdMsg]) {
        self.note(cx, format!("batch {ms:?}"));
        self.inner.on_md_batch(cx, ms)
    }
    fn on_report(&mut self, cx: &mut Ctx, r: &ExecReport) {
        self.note(cx, format!("report {r:?}"));
        self.inner.on_report(cx, r)
    }
    fn on_timer(&mut self, cx: &mut Ctx, tag: u64) {
        self.note(cx, format!("timer {tag}"));
        self.inner.on_timer(cx, tag)
    }
}

/// Every action of every agent with its local, sent and arrival times; executions of canary orders.
#[derive(Default)]
struct Actions(Rc<RefCell<Vec<String>>>, Rc<RefCell<usize>>);
impl Recorder for Actions {
    fn action(&mut self, owner: OwnerId, t_local: TsNs, t_sent: TsNs, t_arrive: TsNs, a: &Action) {
        self.0.borrow_mut().push(format!("{owner} {t_local} {t_sent} {t_arrive} {a:?}"));
    }
    fn engine(&mut self, evs: &[Envelope]) {
        for e in evs {
            if let Event::Fill { id: 10..=17, owner: BACKGROUND_OWNER, .. } = e.ev {
                *self.1.borrow_mut() += 1;
            }
        }
    }
}

/// Price band (LULD) from the open: sells below `BAND.0` and buys above `BAND.1` are rejected, and market orders stop
/// at the band, so nothing beyond it can ever trade.
const BAND: (Price, Price) = (700_000, 1_300_000);

fn order(ts: TsNs, id: OrderId, side: Side, price: Price, qty: Qty, hidden: bool) -> TimedInbound {
    TimedInbound {
        ts,
        msg: Inbound::New(NewOrder {
            id,
            owner: BACKGROUND_OWNER,
            side,
            ord_type: OrdType::Limit,
            price: Some(price),
            qty,
            display: None,
            tif: Tif::Day,
            post_only: false,
            non_displayed: hidden,
            elo: false,
            stp: None,
        }),
    }
}

/// In every run: the band from the open and, once the market has formed (1.5 s), one displayed order each side
/// beyond the band ($65 bid, $135 ask) that can never trade. A background model reads the true book (AS-05), so a
/// canary that became the best price would legitimately change the background flow; the floor keeps every canary
/// behind it.
fn setting() -> Vec<TimedInbound> {
    vec![
        TimedInbound { ts: T0, msg: Inbound::SetBand { lo: Some(BAND.0), hi: Some(BAND.1) } },
        order(T0 + 1_500_000_000, 1, Side::Buy, BAND.0 - 50_000, 100, false),
        order(T0 + 1_500_000_000, 2, Side::Sell, BAND.1 + 50_000, 100, false),
    ]
}

/// Hidden orders with canary sizes behind the floor (4 levels each side), resting from 2 s to 12 s: by construction
/// they can never trade nor be the best price.
fn canaries() -> Vec<TimedInbound> {
    let mut v = Vec::new();
    for (k, &q) in CANARIES.iter().enumerate() {
        let off = 100_000 + 100 * k as Price;
        let t = T0 + 2 * SEC + (k as TsNs) * 10_000_000;
        v.push(order(t, 10 + 2 * k as OrderId, Side::Buy, BAND.0 - off, q, true));
        v.push(order(t, 11 + 2 * k as OrderId, Side::Sell, BAND.1 + off, q, true));
    }
    // a hidden cancel publishes nothing either
    for id in 10..10 + 2 * CANARIES.len() as OrderId {
        v.push(TimedInbound { ts: T0 + 12 * SEC, msg: Inbound::Cancel { owner: BACKGROUND_OWNER, id } });
    }
    v
}

struct Run {
    inputs: Vec<Vec<String>>,
    actions: Vec<String>,
    /// Executions of canary orders (must be 0).
    canary_fills: usize,
}

/// Noise background and three probed ChaosAgents (MBO, MBP-5 batched by the kernel per message, L1).
/// `perturb`: bit 1 plants the canaries, bit 2 adds a listening agent (owner 4), bit 4 adds a participant placing
/// hidden orders behind the floor every 5 ms from 2 s on (owner 5; they consume engine order ids). `extra_after`: from this time on, also inject visible
/// background orders (future information that must not influence earlier actions).
fn run(seed: u64, perturb: u8, extra_after: Option<TsNs>, seconds: TsNs) -> Run {
    let mut sim = Sim::new(Profile::nasdaq_equity(), SimConfig { seed, run: 0, start_ns: T0, first_order_id: 1_000 });
    let k = sim.key();
    sim.add_background(Box::new(PoissonNoise::new(
        k.stream(streams::LA_ARRIVALS, 0),
        k.stream(streams::LA_MARKS, 0),
        4_000.0,
        CENTER,
    )));
    let subs = [Subscription::Mbo, Subscription::Mbp { depth: 5 }, Subscription::L1];
    let lats = ["colo_fast", "colo_typical", "remote"];
    let mut logs = Vec::new();
    for (sub, lat) in subs.into_iter().zip(lats) {
        let log: Log = Rc::default();
        let a = Probe { inner: ChaosAgent::new(1_000_000.0, CENTER, 100, 0.3, false), log: log.clone() };
        sim.add_agent(Box::new(a), AgentCfg { latency: LatencyProfile::builtin(lat).unwrap(), sub });
        logs.push(log);
    }
    sim.add_script(setting());
    if perturb & 1 != 0 {
        sim.add_script(canaries());
    }
    if perturb & 2 != 0 {
        // a participant that listens to everything and never acts (owner 4: the others' streams are unchanged)
        let quiet = Probe { inner: Quiet, log: Rc::default() };
        sim.add_agent(
            Box::new(quiet),
            AgentCfg { latency: LatencyProfile::builtin("colo_fast").unwrap(), sub: Subscription::Mbo },
        );
    }
    if perturb & 4 != 0 {
        if perturb & 2 == 0 {
            let quiet = Probe { inner: Quiet, log: Rc::default() };
            sim.add_agent(
                Box::new(quiet),
                AgentCfg { latency: LatencyProfile::builtin("colo_fast").unwrap(), sub: Subscription::Mbo },
            );
        }
        sim.add_agent(
            Box::new(HiddenPlacer { open: Vec::new() }),
            AgentCfg { latency: LatencyProfile::builtin("colo_fast").unwrap(), sub: Subscription::None },
        );
    }
    if let Some(t) = extra_after {
        let v = (0..200)
            .map(|j| TimedInbound {
                ts: t + j * 1_000_000,
                msg: Inbound::New(NewOrder {
                    id: 100 + j as OrderId,
                    owner: BACKGROUND_OWNER,
                    side: if j % 2 == 0 { Side::Buy } else { Side::Sell },
                    ord_type: OrdType::Limit,
                    price: Some(if j % 2 == 0 { CENTER - 300 } else { CENTER + 300 }),
                    qty: 500,
                    display: None,
                    tif: Tif::Day,
                    post_only: false,
                    non_displayed: false,
                    elo: false,
                    stp: None,
                }),
            })
            .collect();
        sim.add_script(v);
    }
    let acts = Rc::new(RefCell::new(Vec::new()));
    let cf = Rc::new(RefCell::new(0));
    sim.set_recorder(Box::new(Actions(acts.clone(), cf.clone())));
    sim.run_until(T0 + seconds * SEC);
    let actions = acts.borrow().iter().filter(|a| !a.starts_with("4 ") && !a.starts_with("5 ")).cloned().collect();
    let canary_fills = *cf.borrow();
    Run { inputs: logs.iter().map(|l| l.borrow().clone()).collect(), actions, canary_fills }
}

struct Quiet;
impl Agent for Quiet {}

/// Hidden orders beyond the band behind the floor (they can never trade nor be the best price), alternating sides,
/// each cancelled 50 ms later.
struct HiddenPlacer {
    open: Vec<ClOrdId>,
}
impl Agent for HiddenPlacer {
    fn on_start(&mut self, cx: &mut Ctx) {
        cx.set_timer(2 * SEC - (cx.now() - T0), 0);
    }
    fn on_timer(&mut self, cx: &mut Ctx, n: u64) {
        let (side, px) =
            if n.is_multiple_of(2) { (Side::Buy, BAND.0 - 150_000) } else { (Side::Sell, BAND.1 + 150_000) };
        self.open.push(cx.submit(OrderSpec::limit(side, px, 100 + n % 50).hidden()));
        if self.open.len() > 10 {
            cx.cancel(self.open.remove(0));
        }
        cx.set_timer(5_000_000, n + 1);
    }
}

/// Order ids renamed by first appearance (`#0`, `#1`, …), and the ids in order of first appearance.
fn canon(lines: &[String]) -> (Vec<String>, Vec<u64>) {
    let mut names: std::collections::HashMap<u64, usize> = Default::default();
    let mut order = Vec::new();
    let out = lines
        .iter()
        .map(|l| {
            let mut o = String::with_capacity(l.len());
            let mut rest = l.as_str();
            while let Some(i) = rest.find("id: ") {
                o.push_str(&rest[..i + 4]);
                rest = &rest[i + 4..];
                let n = rest.bytes().take_while(u8::is_ascii_digit).count();
                if n == 0 {
                    continue;
                }
                let id: u64 = rest[..n].parse().unwrap();
                let k = *names.entry(id).or_insert_with(|| {
                    order.push(id);
                    order.len() - 1
                });
                o.push_str(&format!("#{k}"));
                rest = &rest[n..];
            }
            o.push_str(rest);
            o
        })
        .collect();
    (out, order)
}

fn first_diff(a: &[String], b: &[String]) -> Option<(usize, String, String)> {
    let n = a.len().max(b.len());
    (0..n).find_map(|i| {
        let (x, y) = (a.get(i).cloned().unwrap_or_default(), b.get(i).cloned().unwrap_or_default());
        (x != y).then_some((i, x, y))
    })
}

/// T-19 audit: engine-only perturbations (hidden orders that never trade, a listening participant) change nothing
/// that any strategy receives, nor anything it does.
#[test]
fn t19_engine_only_perturbation_changes_nothing_delivered() {
    for seed in [1, 2, 3] {
        let a = run(seed, 0, None, 20);
        let b = run(seed, 3, None, 20);
        assert_eq!(b.canary_fills, 0, "seed {seed}: a canary traded; the perturbation is not engine-only");
        for (k, (x, y)) in a.inputs.iter().zip(&b.inputs).enumerate() {
            assert!(x.len() > 1_000, "agent {k}: too few inputs");
            if let Some(d) = first_diff(x, y) {
                panic!("seed {seed} agent {k}: inputs differ at {}:\n  base {}\n  pert {}", d.0, d.1, d.2);
            }
        }
        if let Some(d) = first_diff(&a.actions, &b.actions) {
            panic!("seed {seed}: actions differ at {}:\n  base {}\n  pert {}", d.0, d.1, d.2);
        }
    }
}

/// T-19 audit, id-consuming perturbation: another participant's hidden orders take engine order ids. Everything a
/// strategy receives is identical up to a renaming of order ids, and the public ids of the same orders differ by
/// amounts unrelated to the number of hidden orders (with the engine ids, every difference would be that count).
#[test]
fn t19_hidden_orders_of_others_leave_no_trace_in_order_ids() {
    let a = run(11, 0, None, 12);
    let b = run(11, 4, None, 12);
    assert_eq!(b.canary_fills, 0);
    for (k, (x, y)) in a.inputs.iter().zip(&b.inputs).enumerate() {
        let ((cx, ix), (cy, iy)) = (canon(x), canon(y));
        if let Some(d) = first_diff(&cx, &cy) {
            panic!("agent {k}: inputs differ beyond ids at {}:\n  base {}\n  pert {}", d.0, d.1, d.2);
        }
        assert_eq!(ix.len(), iy.len());
        // ids of orders that appeared after the hidden orders started (2 s) differ, by no small amount
        let late: Vec<(u64, u64)> = ix.iter().zip(&iy).filter(|(p, q)| p != q).map(|(p, q)| (*p, *q)).collect();
        assert!(late.len() > 1_000, "agent {k}: {} ids changed", late.len());
        let small = late.iter().filter(|(p, q)| p.abs_diff(*q) < 1 << 40).count();
        assert!(small * 100 < late.len(), "agent {k}: {small} of {} id shifts are small", late.len());
    }
    if let Some(d) = first_diff(&a.actions, &b.actions) {
        panic!("actions differ at {}:\n  base {}\n  pert {}", d.0, d.1, d.2);
    }
}

/// `n` as a quantity in `s`: `qty: n` or a (price, size) pair `, n)`; ids and timestamps are not quantities.
fn has_number(s: &str, n: Qty) -> bool {
    s.contains(&format!("qty: {n} ")) || s.contains(&format!("qty: {n},")) || s.contains(&format!(", {n})"))
}

/// Leak canaries: the planted hidden sizes appear in nothing any strategy receives.
#[test]
fn canaries_never_reach_a_strategy() {
    let b = run(7, 3, None, 20);
    assert_eq!(b.canary_fills, 0);
    for (k, log) in b.inputs.iter().enumerate() {
        for line in log {
            for c in CANARIES {
                assert!(!has_number(line, c), "agent {k}: canary {c} in {line}");
            }
        }
    }
}

/// No future information: orders injected from `t*` on change nothing a strategy receives or does before `t*`.
#[test]
fn nothing_from_the_future() {
    let ts = T0 + 7 * SEC;
    let a = run(5, 0, None, 12);
    let b = run(5, 0, Some(ts), 12);
    let before = |v: &[String]| -> Vec<String> {
        v.iter().filter(|l| l.split(' ').next().unwrap().parse::<TsNs>().unwrap() < ts).cloned().collect()
    };
    for (k, (x, y)) in a.inputs.iter().zip(&b.inputs).enumerate() {
        assert_eq!(first_diff(&before(x), &before(y)), None, "agent {k}");
        assert_ne!(x, y, "agent {k}: the injected orders should be visible after t*");
    }
    let local_before = |v: &[String]| -> Vec<String> {
        v.iter().filter(|l| l.split(' ').nth(1).unwrap().parse::<TsNs>().unwrap() < ts).cloned().collect()
    };
    assert_eq!(first_diff(&local_before(&a.actions), &local_before(&b.actions)), None);
}
