//! Test traffic for the kernel: **not** a calibrated model (Stage 7 replaces it).
//!
//! * `PoissonNoise`: a background component with Poisson arrival times. It sends adds near the best quotes,
//!   cancels and marketable IOC orders. Its arrival times depend only on its own stream, never on the book, and the
//!   marks of wake-up k come from block k of the marks stream. Both are therefore identical with or without
//!   strategies (common random numbers); only the state-dependent mapping of those draws to an order differs.
//! * `ChaosAgent`: a strategy that submits, cancels, replaces, modifies, mass-cancels and snipes at random,
//!   on timers and in reaction to market data. It checks its own execution-report stream for impossible
//!   sequences and records its local view for the firewall test (T-19).

use crate::rng::Stream;
use crate::{Agent, Background, BgView, ClOrdId, Ctx, ExecReport, IdAlloc, OrderSpec, Report};
use mscl_core::*;
use mscl_md::{LevelQ, LocalBook, MdMsg, PublicBook, Subscription};
use rustc_hash::{FxHashMap, FxHashSet};
use std::cell::RefCell;
use std::rc::Rc;

// ===================================================================================================== background

/// (wake time, mark block, message sent if any).
pub type WakeRecord = (TsNs, [u64; 4], Option<Inbound>);

pub struct PoissonNoise {
    rate_per_s: f64,
    center: Price,
    arrivals: Stream,
    marks: Stream,
    next_t: Option<TsNs>,
    n_wakes: u64,
    mine: FxHashSet<OrderId>,
    live: Vec<OrderId>,
    pos: FxHashMap<OrderId, usize>,
    /// Every wake-up, when recording is on (CRN test).
    pub sent: Option<Rc<RefCell<Vec<WakeRecord>>>>,
}

impl PoissonNoise {
    /// `rate_per_s`: messages per second; `center`: price used while a side of the book is empty.
    pub fn new(arrivals: Stream, marks: Stream, rate_per_s: f64, center: Price) -> Self {
        PoissonNoise {
            rate_per_s,
            center,
            arrivals,
            marks,
            next_t: None,
            n_wakes: 0,
            mine: FxHashSet::default(),
            live: Vec::new(),
            pos: FxHashMap::default(),
            sent: None,
        }
    }

    fn gap(&mut self) -> TsNs {
        (self.arrivals.exponential(self.rate_per_s) * 1e9).ceil() as TsNs
    }

    fn drop_live(&mut self, id: OrderId) {
        if let Some(i) = self.pos.remove(&id) {
            let last = self.live.pop().unwrap();
            if last != id {
                self.live[i] = last;
                self.pos.insert(last, i);
            }
        }
    }

    fn mark(&mut self, b: [u64; 4], v: &BgView, ids: &mut IdAlloc) -> Option<Inbound> {
        // one block per wake-up: w0 side, w1 type, w2 size, w3 price offset / cancel target
        let below = |w: u64, n: u64| ((w as u128 * n as u128) >> 64) as u64;
        let p = v.profile;
        let bid = v.book.best_any(Side::Buy);
        let ask = v.book.best_any(Side::Sell);
        let side = if b[0] >> 63 == 0 { Side::Buy } else { Side::Sell };
        let u = crate::rng::u01(b[1]);
        let qty = if b[2] % 10 < 3 { 1 + below(b[2], 99) } else { 100 * (1 + below(b[2], 4)) };
        let new = |id, price: Option<Price>, tif, ord_type| {
            Inbound::New(NewOrder {
                id,
                owner: BACKGROUND_OWNER,
                side,
                ord_type,
                price,
                qty,
                display: None,
                tif,
                post_only: false,
                non_displayed: false,
                elo: false,
                stp: None,
            })
        };
        if u < 0.50 {
            // passive add: k ticks behind the same-side best (k = −1 improves inside the spread)
            let k = below(b[3], 7) as i64 - 1;
            let mut px = match side {
                Side::Buy => bid.map_or(self.center - 5 * p.tick_at(self.center), |b| b - k * p.tick_at(b)),
                Side::Sell => ask.map_or(self.center + 5 * p.tick_at(self.center), |a| a + k * p.tick_at(a)),
            };
            match side {
                Side::Buy => {
                    if let Some(a) = ask {
                        px = px.min(p.tick_below(a));
                    }
                    px = p.floor_to_tick(px.max(p.tick_at(1)));
                }
                Side::Sell => {
                    if let Some(b) = bid {
                        px = px.max(p.tick_above(b));
                    }
                    px = p.ceil_to_tick(px.max(p.tick_at(1)));
                }
            }
            let id = ids.next_id();
            self.mine.insert(id);
            Some(new(id, Some(px), Tif::Day, OrdType::Limit))
        } else if u < 0.85 {
            if self.live.is_empty() {
                return None;
            }
            let id = self.live[below(b[3], self.live.len() as u64) as usize];
            Some(Inbound::Cancel { owner: BACKGROUND_OWNER, id })
        } else {
            // marketable IOC up to two ticks through the opposite best
            let opp = match side {
                Side::Buy => ask?,
                Side::Sell => bid?,
            };
            let px = match side {
                Side::Buy => p.tick_above(p.tick_above(opp)),
                Side::Sell => p.tick_below(p.tick_below(opp)),
            };
            let id = ids.next_id();
            self.mine.insert(id);
            Some(new(id, Some(px), Tif::Ioc, OrdType::Limit))
        }
    }
}

impl Background for PoissonNoise {
    fn next_wake(&mut self, now: TsNs, _v: &BgView) -> Option<TsNs> {
        if self.next_t.is_none() {
            let g = self.gap();
            self.next_t = Some(now + g);
        }
        self.next_t
    }

    fn wake(&mut self, t: TsNs, v: &BgView, ids: &mut IdAlloc, out: &mut Vec<Inbound>) {
        let g = self.gap();
        self.next_t = Some(t + g);
        let b = self.marks.block(self.n_wakes);
        self.n_wakes += 1;
        let m = if v.session == SessionState::Continuous { self.mark(b, v, ids) } else { None };
        if let Some(s) = &self.sent {
            s.borrow_mut().push((t, b, m.clone()));
        }
        out.extend(m);
    }

    fn on_events(&mut self, evs: &[Envelope]) {
        for e in evs {
            match e.ev {
                Event::Ack { id, owner } if owner == BACKGROUND_OWNER && self.mine.contains(&id) => {
                    self.pos.insert(id, self.live.len());
                    self.live.push(id);
                }
                Event::Fill { id, owner, leaves: 0, .. }
                | Event::CancelAck { id, owner, .. }
                | Event::Expired { id, owner, .. }
                | Event::Reject { id, owner, .. }
                    if owner == BACKGROUND_OWNER && self.mine.contains(&id) =>
                {
                    self.drop_live(id);
                    self.mine.remove(&id);
                }
                _ => {}
            }
        }
    }
}

// ===================================================================================================== chaos agent

/// What a ChaosAgent saw and checked.
#[derive(Debug, Default)]
pub struct ChaosLog {
    /// (feed_seq, packet carried a snapshot, local view digest) after each delivered packet.
    pub views: Vec<(u64, bool, ViewDigest)>,
    /// Impossible report sequences (must stay empty).
    pub violations: Vec<String>,
    pub fills: u64,
    pub fills_while_cancel_pending: u64,
    pub too_late: u64,
    pub unknown: u64,
    /// `Unknown` answers by the agent's state of the order: [pending new, live, done, never sent].
    pub unknown_by_state: [u64; 4],
    pub rejects: u64,
    pub post_only_rejects: u64,
    pub acks: u64,
    pub local_time_regressions: u64,
    pub last_now: TsNs,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum St {
    PendingNew,
    Live,
    Done,
}

#[derive(Clone, Copy, Debug)]
struct Mine {
    st: St,
    cancel_pending: bool,
    side: Side,
    price: Price,
    leaves: Qty,
}

pub struct ChaosAgent {
    pub log: Rc<RefCell<ChaosLog>>,
    mean_gap_ns: f64,
    center: Price,
    tick: Price,
    snipe_p: f64,
    record_views: bool,
    orders: FxHashMap<ClOrdId, Mine>,
    open: Vec<ClOrdId>,
    /// replacement client id → replaced client id
    replaced: FxHashMap<ClOrdId, ClOrdId>,
}

impl ChaosAgent {
    pub fn new(mean_gap_ns: f64, center: Price, tick: Price, snipe_p: f64, record_views: bool) -> Self {
        ChaosAgent {
            log: Rc::default(),
            mean_gap_ns,
            center,
            tick,
            snipe_p,
            record_views,
            orders: FxHashMap::default(),
            open: Vec::new(),
            replaced: FxHashMap::default(),
        }
    }

    fn reference(&self, cx: &Ctx, side: Side) -> Price {
        cx.book()
            .best(side)
            .map(|x| x.0)
            .or_else(|| cx.book().best(side.opposite()).map(|x| x.0))
            .unwrap_or(self.center)
    }

    fn track(&mut self, cl: ClOrdId, side: Side, price: Price, qty: Qty) {
        self.orders.insert(cl, Mine { st: St::PendingNew, cancel_pending: false, side, price, leaves: qty });
        self.open.push(cl);
    }

    fn pick_open(&mut self, cx: &mut Ctx) -> Option<ClOrdId> {
        self.open.retain(|c| self.orders[c].st != St::Done);
        if self.open.is_empty() {
            return None;
        }
        Some(self.open[cx.rng().below(self.open.len() as u64) as usize])
    }

    fn act(&mut self, cx: &mut Ctx) {
        let u = cx.rng().uniform();
        let side = if cx.rng().chance(0.5) { Side::Buy } else { Side::Sell };
        let qty = 1 + cx.rng().below(300);
        if u < 0.40 {
            let k = cx.rng().below(5) as i64 - 1;
            let r = self.reference(cx, side);
            let px = match side {
                Side::Buy => r - k * self.tick,
                Side::Sell => r + k * self.tick,
            }
            .max(self.tick);
            let mut spec = OrderSpec::limit(side, px, qty);
            match cx.rng().below(10) {
                0 => spec = spec.post_only(),
                1 => spec = spec.hidden(),
                2 if qty > 20 => spec = spec.reserve(qty / 4),
                3 => spec = spec.stp(),
                _ => {}
            }
            let cl = cx.submit(spec);
            self.track(cl, side, px, qty);
        } else if u < 0.50 {
            let r = self.reference(cx, side.opposite());
            let px = match side {
                Side::Buy => r + self.tick,
                Side::Sell => (r - self.tick).max(self.tick),
            };
            let spec =
                if cx.rng().chance(0.2) { OrderSpec::market(side, qty) } else { OrderSpec::limit(side, px, qty).ioc() };
            let cl = cx.submit(spec);
            self.track(cl, side, px, qty);
        } else if u < 0.75 {
            if let Some(cl) = self.pick_open(cx) {
                self.orders.get_mut(&cl).unwrap().cancel_pending = true;
                cx.cancel(cl);
            } else if cx.rng().chance(0.1) {
                cx.cancel(999_999_999); // unknown client id
            }
        } else if u < 0.87 {
            if let Some(cl) = self.pick_open(cx) {
                let m = self.orders[&cl];
                let px = (m.price + (cx.rng().below(3) as i64 - 1) * self.tick).max(self.tick);
                let new_cl = cx.replace(cl, px, qty);
                self.orders.get_mut(&cl).unwrap().cancel_pending = true;
                self.track(new_cl, m.side, px, qty);
                self.replaced.insert(new_cl, cl);
            }
        } else if u < 0.97 {
            if let Some(cl) = self.pick_open(cx) {
                let l = self.orders[&cl].leaves;
                cx.modify_qty_down(cl, l / 2);
            }
        } else {
            let which = if cx.rng().chance(0.5) { None } else { Some(side) };
            cx.mass_cancel(which);
            for m in self.orders.values_mut() {
                if m.st != St::Done {
                    m.cancel_pending = true;
                }
            }
        }
    }

    fn violation(&self, s: String) {
        self.log.borrow_mut().violations.push(s);
    }

    fn check_time(&self, cx: &Ctx) {
        let mut l = self.log.borrow_mut();
        if cx.now() < l.last_now {
            l.local_time_regressions += 1;
        }
        l.last_now = cx.now();
    }
}

impl Agent for ChaosAgent {
    fn on_start(&mut self, cx: &mut Ctx) {
        let g = (cx.rng().exponential(1.0) * self.mean_gap_ns) as TsNs;
        cx.set_timer(g, 0);
    }

    fn on_timer(&mut self, cx: &mut Ctx, _tag: u64) {
        self.check_time(cx);
        self.act(cx);
        let g = (cx.rng().exponential(1.0) * self.mean_gap_ns) as TsNs;
        cx.set_timer(g, 0);
    }

    fn batch_callbacks(&self) -> bool {
        true
    }

    fn on_md_batch(&mut self, cx: &mut Ctx, ms: &[MdMsg]) {
        self.check_time(cx);
        if self.record_views {
            let d = digest_local(cx.book());
            let snap = ms.iter().any(|m| matches!(m, MdMsg::Snapshot { .. }));
            self.log.borrow_mut().views.push((cx.book().feed_seq, snap, d));
        }
        // react to trades: take whatever is left at the opposite best (stale-quote races)
        if ms.iter().any(|m| matches!(m, MdMsg::Trade { .. } | MdMsg::Execute { .. })) && cx.rng().chance(self.snipe_p)
        {
            let side = if cx.rng().chance(0.5) { Side::Buy } else { Side::Sell };
            if let Some((px, q)) = cx.book().best(side.opposite()) {
                let cl = cx.submit(OrderSpec::limit(side, px, q.min(500)).ioc());
                self.track(cl, side, px, q.min(500));
            }
        }
    }

    fn on_report(&mut self, cx: &mut Ctx, r: &ExecReport) {
        self.check_time(cx);
        match &r.r {
            // the replacement order is live from the replace ack (the engine sends no separate ack for it)
            Report::ReplaceAck { new_cl, .. } => {
                let seen = self.orders.get(new_cl).map(|n| n.st);
                if seen.is_some_and(|st| st != St::PendingNew) {
                    self.violation(format!("replace ack for a replacement already seen: {r:?}"));
                }
                if let Some(n) = self.orders.get_mut(new_cl) {
                    n.st = St::Live;
                }
            }
            // a refused replace: the replacement was never created
            Report::CancelReject { new_cl: Some(n), .. } => {
                if self.orders.get(n).is_some_and(|m| m.st != St::PendingNew) {
                    self.violation(format!("refused replace for a replacement already seen: {r:?}"));
                }
                if let Some(m) = self.orders.get_mut(n) {
                    m.st = St::Done;
                }
            }
            // a refused replacement leaves the old order live
            Report::Reject { cl, .. } => {
                if let Some(old) = self.replaced.get(cl) {
                    if let Some(o) = self.orders.get_mut(old) {
                        o.cancel_pending = false;
                    }
                }
            }
            _ => {}
        }
        let (cl, terminal_after) = match &r.r {
            Report::Ack { cl, .. } => {
                self.log.borrow_mut().acks += 1;
                (*cl, None)
            }
            Report::Reject { cl, reason } => {
                let mut l = self.log.borrow_mut();
                l.rejects += 1;
                if *reason == RejectReason::PostOnlyWouldTake {
                    l.post_only_rejects += 1;
                }
                (*cl, Some(true))
            }
            Report::Fill { cl, leaves, .. } => {
                let mut l = self.log.borrow_mut();
                l.fills += 1;
                if self.orders.get(cl).is_some_and(|m| m.cancel_pending) {
                    l.fills_while_cancel_pending += 1;
                }
                (*cl, Some(*leaves == 0))
            }
            Report::CancelAck { cl, id: _, qty: _ } => (*cl, None),
            Report::CancelReject { cl, reason, .. } => {
                let mut l = self.log.borrow_mut();
                match reason {
                    CancelRejectReason::TooLate => l.too_late += 1,
                    CancelRejectReason::Unknown => {
                        l.unknown += 1;
                        let k = match self.orders.get(cl).map(|m| m.st) {
                            Some(St::PendingNew) => 0,
                            Some(St::Live) => 1,
                            // FIFO entry and in-order reports: the engine always knows a pending or live order
                            Some(St::Done) => 2,
                            None => 3,
                        };
                        l.unknown_by_state[k] += 1;
                        if k < 2 {
                            drop(l);
                            self.violation(format!("Unknown for an order the agent holds as pending/live: {r:?}"));
                            return;
                        }
                    }
                    CancelRejectReason::InvalidQty => {}
                }
                (*cl, None)
            }
            Report::ReplaceAck { cl, .. } => (*cl, Some(true)),
            Report::Expired { cl, .. } => (*cl, Some(true)),
            Report::RiskReject { cl, .. } => (*cl, Some(true)),
        };
        let Some(m) = self.orders.get_mut(&cl) else {
            if cl != 999_999_999 {
                self.violation(format!("report for an id never sent: {r:?}"));
            }
            return;
        };
        if m.st == St::Done {
            // a cancel that crossed the fill / expiry in flight is answered TooLate (or Unknown for a rejected order)
            if !matches!(r.r, Report::CancelReject { .. }) {
                self.violation(format!("report after the order was finished: {r:?}"));
            }
            return;
        }
        match &r.r {
            Report::Ack { .. } => {
                if m.st != St::PendingNew {
                    return self.violation(format!("second ack: {r:?}"));
                }
                m.st = St::Live;
            }
            Report::Fill { leaves, .. } => {
                if m.st == St::PendingNew {
                    return self.violation(format!("fill before ack: {r:?}"));
                }
                m.leaves = *leaves;
            }
            Report::CancelAck { qty, .. } => {
                if m.st != St::Live {
                    return self.violation(format!("cancel ack for a non-live order: {r:?}"));
                }
                if *qty >= m.leaves {
                    m.st = St::Done;
                } else {
                    m.leaves -= qty;
                }
            }
            _ => {}
        }
        if terminal_after == Some(true) {
            m.st = St::Done;
        }
    }
}

// ===================================================================================================== digests

/// A comparable summary of a market view: (side, price, qty, count, MBO order list) per level.
pub type ViewDigest = Vec<(Side, Price, Qty, u32, Vec<(OrderId, Qty)>)>;

const DIGEST_DEPTH: usize = 1_000_000;

/// What the subscriber holds (levels known to it; MBO: every visible order in queue order).
pub fn digest_local(b: &LocalBook) -> ViewDigest {
    let mut d = Vec::new();
    for side in [Side::Buy, Side::Sell] {
        for (p, q, c) in b.levels(side, DIGEST_DEPTH) {
            d.push((side, p, q, c, b.orders_at(side, p)));
        }
    }
    d
}

/// What the subscriber should hold after the feed's batch `k`, from the publisher's book after that batch.
pub fn digest_expected(sub: &Subscription, b: &PublicBook) -> ViewDigest {
    let mut d = Vec::new();
    for side in [Side::Buy, Side::Sell] {
        let mut v: Vec<LevelQ> = Vec::new();
        match sub {
            Subscription::Mbo => {
                for (p, q, c) in b.all_levels(side) {
                    d.push((side, p, q, c, b.orders_at(side, p)));
                }
                continue;
            }
            Subscription::L1 => v.extend(b.best(side).map(|(p, q)| (p, q, 0))),
            Subscription::Mbp { depth } | Subscription::Snapshot { depth, .. } => b.top(side, *depth as usize, &mut v),
            Subscription::None => {}
        }
        d.extend(v.into_iter().map(|(p, q, c)| (side, p, q, c, Vec::new())));
    }
    d
}

/// Stable 64-bit hash of a view digest (FxHash; used by the audit recorder and the Python `BookView.digest`).
pub fn digest_hash(d: &ViewDigest) -> u64 {
    use std::hash::{Hash, Hasher};
    let mut s = rustc_hash::FxHasher::default();
    d.hash(&mut s);
    s.finish()
}

/// Records, for every feed batch, the digest each subscriber should hold after it (T-19 view check).
pub struct AuditRecorder {
    subs: Vec<(OwnerId, Subscription)>,
    /// Skip the (possibly long) warm phase: only the state at its end is recorded (`warm_end`).
    pub skip_warm: bool,
    warming: bool,
    /// (owner, feed batch) → expected digest hash; batch 0 = before any message.
    pub expected: FxHashMap<(OwnerId, u64), u64>,
}

impl AuditRecorder {
    pub fn new(subs: Vec<(OwnerId, Subscription)>) -> Self {
        let empty = PublicBook::new();
        let expected = subs.iter().map(|(o, s)| ((*o, 0), digest_hash(&digest_expected(s, &empty)))).collect();
        AuditRecorder { subs, expected, skip_warm: false, warming: true }
    }
}

impl crate::Recorder for AuditRecorder {
    fn wants_md(&self) -> bool {
        true
    }
    fn warm_end(&mut self, _t: TsNs, last_batch: u64, book: &PublicBook) {
        self.warming = false;
        for (o, s) in &self.subs {
            self.expected.insert((*o, last_batch), digest_hash(&digest_expected(s, book)));
        }
    }
    fn md_batch(&mut self, b: &mscl_md::Batch, book: &PublicBook) {
        if self.skip_warm && self.warming {
            return;
        }
        for (o, s) in &self.subs {
            self.expected.insert((*o, b.id), digest_hash(&digest_expected(s, book)));
        }
    }
}

// ===================================================================================================== twin quoter

/// A strategy with fixed, fully specified logic, implemented identically in Python
/// (`python/tests/twin_quoter.py`). Rust and Python runs must give bitwise-identical simulation hashes, which checks
/// every translation of the Python bindings (actions, client ids, reports, market data, book view, RNG words).
///
/// Randomness: one word of the strategy stream per decision, read as `next_u64` here and
/// `rng.bit_generator.random_raw()` in Python. `below(w, n) = (w · n) >> 64`.
pub struct TwinQuoter {
    center: Price,
    tick: Price,
    pending: Vec<TwinOrder>,
    open: Vec<TwinOrder>,
}

#[derive(Clone, Copy, Debug)]
struct TwinOrder {
    cl: ClOrdId,
    side: Side,
    price: Price,
    leaves: Qty,
}

fn below(w: u64, n: u64) -> u64 {
    ((w as u128 * n as u128) >> 64) as u64
}

impl TwinQuoter {
    pub fn new(center: Price, tick: Price) -> Self {
        TwinQuoter { center, tick, pending: Vec::new(), open: Vec::new() }
    }
    fn take(v: &mut Vec<TwinOrder>, cl: ClOrdId) -> Option<TwinOrder> {
        v.iter().position(|o| o.cl == cl).map(|i| v.remove(i))
    }
}

impl Agent for TwinQuoter {
    fn on_start(&mut self, cx: &mut Ctx) {
        cx.set_timer(1_000_000, 1);
    }

    fn on_md(&mut self, cx: &mut Ctx, m: &MdMsg) {
        if !matches!(m, MdMsg::Trade { .. } | MdMsg::Execute { .. }) {
            return;
        }
        let w = cx.rng().next_u64();
        if below(w, 100) < 30 {
            let side = if w >> 63 == 0 { Side::Buy } else { Side::Sell };
            if let Some((px, q)) = cx.book().best(side.opposite()) {
                let qty = q.min(300);
                let cl = cx.submit(OrderSpec::limit(side, px, qty).ioc());
                self.pending.push(TwinOrder { cl, side, price: px, leaves: qty });
            }
        }
    }

    fn on_timer(&mut self, cx: &mut Ctx, _tag: u64) {
        let w = cx.rng().next_u64();
        let side = if w >> 63 == 0 { Side::Buy } else { Side::Sell };
        match w % 8 {
            0..=2 => {
                let k = below(w, 5) as i64 - 1;
                let r = cx.book().best(side).or(cx.book().best(side.opposite())).map_or(self.center, |x| x.0);
                let px = match side {
                    Side::Buy => r - k * self.tick,
                    Side::Sell => r + k * self.tick,
                }
                .max(self.tick);
                let qty = 1 + (w >> 8) % 300;
                let cl = cx.submit(OrderSpec::limit(side, px, qty));
                self.pending.push(TwinOrder { cl, side, price: px, leaves: qty });
            }
            3 => {
                if let Some(o) = self.open.first() {
                    cx.cancel(o.cl);
                }
            }
            4 => {
                if let Some(o) = self.open.last().copied() {
                    let qty = 1 + (w >> 16) % 300;
                    let n = cx.replace(o.cl, o.price, qty);
                    self.pending.push(TwinOrder { cl: n, side: o.side, price: o.price, leaves: qty });
                }
            }
            5 => {
                if let Some(o) = self.open.last() {
                    cx.modify_qty_down(o.cl, o.leaves / 2);
                }
            }
            6 => cx.mass_cancel(None),
            _ => {
                let qty = 1 + (w >> 8) % 100;
                let cl = cx.submit(OrderSpec::market(side, qty));
                self.pending.push(TwinOrder { cl, side, price: 0, leaves: qty });
            }
        }
        cx.set_timer(100_000 + ((w >> 20) % 2_000_000) as i64, 1);
    }

    fn on_report(&mut self, _cx: &mut Ctx, r: &ExecReport) {
        match r.r {
            Report::Ack { cl, .. } => {
                if let Some(o) = Self::take(&mut self.pending, cl) {
                    self.open.push(o);
                }
            }
            Report::Fill { cl, leaves, .. } => {
                if let Some(i) = self.open.iter().position(|o| o.cl == cl) {
                    if leaves == 0 {
                        self.open.remove(i);
                    } else {
                        self.open[i].leaves = leaves;
                    }
                }
            }
            Report::CancelAck { cl, qty, .. } => {
                if let Some(i) = self.open.iter().position(|o| o.cl == cl) {
                    if qty >= self.open[i].leaves {
                        self.open.remove(i);
                    } else {
                        self.open[i].leaves -= qty;
                    }
                }
            }
            Report::Expired { cl, .. } | Report::Reject { cl, .. } | Report::RiskReject { cl, .. } => {
                Self::take(&mut self.open, cl);
                Self::take(&mut self.pending, cl);
            }
            Report::ReplaceAck { cl, new_cl, .. } => {
                Self::take(&mut self.open, cl);
                if let Some(o) = Self::take(&mut self.pending, new_cl) {
                    self.open.push(o);
                }
            }
            Report::CancelReject { new_cl: Some(n), .. } => {
                Self::take(&mut self.pending, n);
            }
            Report::CancelReject { .. } => {}
        }
    }
}
