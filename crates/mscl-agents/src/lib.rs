//! Background agent layers (Stage 7; `background_agents.md` §2.2–2.3): L-B, a population of metaorders executed by
//! participation-of-volume schedules, and L-C, strategic market makers with inventory skew and withdrawal. Both act
//! through the engine like any strategy: their own latency profile, the public MBO feed through their local book,
//! submit / cancel / replace. The statistical background (L-A) is rescaled so that the layers together reproduce the
//! observed totals (`M1Params::scale`; joint calibration, `calibration_methodology.md` §4).
//!
//! Units: prices in engine price units, quantities in shares, times in ns; rules stated in ticks and seconds are
//! converted. Every random draw comes from the agent's own stream (`Ctx::rng`), so runs are reproducible and common
//! random numbers hold across configurations. Transcendental functions come from `libm` (portable results, K-D11).

use mscl_core::*;
use mscl_kernel::rng::u01;
use mscl_kernel::{Agent, ClOrdId, Ctx, ExecReport, OrderSpec, Report};
use mscl_md::MdMsg;
use rustc_hash::FxHashMap;
use serde::{Deserialize, Serialize};
use std::cell::RefCell;
use std::rc::Rc;

const NS: f64 = 1e9;

/// Exp(rate) delay in ns (rate in 1/s), at least 1 ns.
fn exp_ns(w: u64, rate: f64) -> TsNs {
    let d = -libm::log(u01(w)) / rate.max(1e-12) * NS;
    d.clamp(1.0, 1e15) as TsNs
}

fn mid(cx: &Ctx) -> Option<f64> {
    match (cx.book().best(Side::Buy), cx.book().best(Side::Sell)) {
        (Some((b, _)), Some((a, _))) => Some((a + b) as f64 / 2.0),
        _ => None,
    }
}

/// Open orders of one agent by client id: (side, price, leaves).
#[derive(Default)]
struct Orders {
    open: FxHashMap<ClOrdId, (Side, Price, Qty)>,
}

impl Orders {
    fn add(&mut self, cl: ClOrdId, side: Side, price: Price, qty: Qty) {
        self.open.insert(cl, (side, price, qty));
    }
    /// Apply a report; returns the fill (side, price, qty) if it was one.
    fn report(&mut self, r: &Report) -> Option<(Side, Price, Qty)> {
        match *r {
            Report::Fill { cl, price, qty, leaves, .. } => {
                let side = self.open.get(&cl).map(|o| o.0);
                if leaves == 0 {
                    self.open.remove(&cl);
                } else if let Some(o) = self.open.get_mut(&cl) {
                    o.2 = leaves;
                }
                side.map(|s| (s, price, qty))
            }
            Report::CancelAck { cl, qty, .. } => {
                if let Some(o) = self.open.get_mut(&cl) {
                    if qty >= o.2 {
                        self.open.remove(&cl);
                    } else {
                        o.2 -= qty;
                    }
                }
                None
            }
            Report::Expired { cl, .. } | Report::Reject { cl, .. } => {
                self.open.remove(&cl);
                None
            }
            Report::ReplaceAck { cl, new_cl, .. } => {
                if let Some(o) = self.open.remove(&cl) {
                    self.open.entry(new_cl).or_insert(o);
                }
                None
            }
            Report::CancelReject { new_cl: Some(n), .. } => {
                self.open.remove(&n);
                None
            }
            _ => None,
        }
    }
    /// Client ids on a side, ascending (deterministic iteration).
    fn on_side(&self, side: Side) -> Vec<ClOrdId> {
        let mut v: Vec<ClOrdId> = self.open.iter().filter(|(_, o)| o.0 == side).map(|(c, _)| *c).collect();
        v.sort_unstable();
        v
    }
    fn all(&self) -> Vec<ClOrdId> {
        let mut v: Vec<ClOrdId> = self.open.keys().copied().collect();
        v.sort_unstable();
        v
    }
    fn leaves(&self) -> Qty {
        self.open.values().map(|o| o.2).sum()
    }
}

// ============================================================================================ L-C: market makers

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct MarketMakerParams {
    /// GLFT constants [gueant2013dealing]: risk aversion γ (1 / (tick · lot)), decay κ of fill intensity with distance
    /// (1/tick), intensity scale A (1/s), mid volatility σ (ticks / √s).
    pub gamma: f64,
    pub kappa: f64,
    pub a: f64,
    pub sigma: f64,
    /// Adverse-selection premium ξ (ticks) added to both half-spreads: the mean move of the mid in the direction of a
    /// market order shortly after it, which a quote hit by it loses (effective = realised half-spread + price impact
    /// [glosten1985bid; cartea2015algorithmic]). 0 for the plain GLFT quotes.
    #[serde(default)]
    pub adverse: f64,
    /// Quote size (shares, one lot) and inventory limit (lots): the side that would exceed it is not quoted.
    pub lot: Qty,
    pub q_max: i64,
    /// Requote when the mid moved this many ticks from the quoted mid, after a fill, or after `max_life_s`; never
    /// faster than `min_life_s`.
    pub requote_ticks: f64,
    pub min_life_s: f64,
    pub max_life_s: f64,
    /// Withdrawal (`background_agents.md` §2.3): pull all quotes when |inventory| > `withdraw_q` lots (and flatten the
    /// inventory with a marketable order) or when the realised volatility of the mid over `vol_window_s` exceeds
    /// `withdraw_vol` ticks/√s; re-enter after `recover_s`.
    pub withdraw_q: i64,
    pub withdraw_vol: f64,
    pub vol_window_s: f64,
    pub recover_s: f64,
    pub tick: Price,
}

#[derive(Clone, Debug, Default, Serialize)]
pub struct MarketMakerStats {
    pub requotes: u64,
    pub fills: u64,
    pub bought: Qty,
    pub sold: Qty,
    /// Cash in price units × shares (sold − bought); with the final inventory valued at the last mid this gives PnL.
    pub cash: f64,
    pub inventory_lots: i64,
    pub max_abs_inventory_lots: i64,
    pub withdrawals: u64,
    pub withdrawn_s: f64,
    /// Shares sent to flatten the inventory on withdrawal.
    pub flattened: Qty,
}

/// Inventory-aware market maker (L-C): bid and ask around the mid at the GLFT half-spreads
/// δ_bid = ξ + c1 + (2q + 1) ω / 2 and δ_ask = ξ + c1 − (2q − 1) ω / 2 (ticks), c1 = ln(1 + γ/κ) / γ, ξ the adverse-selection premium,
/// ω = √(σ² γ / (2 A κ) · (1 + γ/κ)^(1 + κ/γ)), q the inventory in lots [avellaneda2008high; gueant2013dealing];
/// post-only, rounded away from the mid and never through the opposite best; withdraws under one-sided pressure or
/// volatility.
pub struct MarketMaker {
    p: MarketMakerParams,
    orders: Orders,
    q: i64,
    quoted_mid: Option<f64>,
    last_quote: TsNs,
    timer_at: Option<TsNs>,
    /// (time, mid) samples for the realised volatility.
    mids: std::collections::VecDeque<(TsNs, f64)>,
    withdrawn_until: Option<TsNs>,
    pub stats: Rc<RefCell<MarketMakerStats>>,
}

const T_QUOTE: u64 = 1;

impl MarketMaker {
    pub fn new(p: MarketMakerParams) -> Self {
        MarketMaker {
            p,
            orders: Orders::default(),
            q: 0,
            quoted_mid: None,
            last_quote: TsNs::MIN / 2,
            timer_at: None,
            mids: Default::default(),
            withdrawn_until: None,
            stats: Default::default(),
        }
    }

    /// GLFT half-spreads (bid, ask) in ticks for inventory q lots.
    pub fn half_spreads(&self, q: i64) -> (f64, f64) {
        let p = &self.p;
        let c1 = libm::log(1.0 + p.gamma / p.kappa) / p.gamma;
        let w = libm::sqrt(
            p.sigma * p.sigma * p.gamma / (2.0 * p.a * p.kappa)
                * libm::pow(1.0 + p.gamma / p.kappa, 1.0 + p.kappa / p.gamma),
        );
        let q = q as f64;
        (p.adverse + c1 + (2.0 * q + 1.0) * w / 2.0, p.adverse + c1 - (2.0 * q - 1.0) * w / 2.0)
    }

    /// Realised volatility of the mid (ticks / √s) over the window: √(Σ Δmid² / window).
    fn realised_vol(&self) -> f64 {
        let t = self.p.tick as f64;
        let s: f64 = self.mids.iter().zip(self.mids.iter().skip(1)).map(|(a, b)| ((b.1 - a.1) / t).powi(2)).sum();
        libm::sqrt(s / self.p.vol_window_s.max(1e-9))
    }

    fn timer(&mut self, cx: &mut Ctx, at: TsNs) {
        if self.timer_at.is_none_or(|t| at < t) {
            self.timer_at = Some(at);
            cx.set_timer((at - cx.now()).max(1), T_QUOTE);
        }
    }

    fn pull(&mut self, cx: &mut Ctx) {
        for cl in self.orders.all() {
            cx.cancel(cl);
        }
        self.quoted_mid = None;
    }

    fn requote(&mut self, cx: &mut Ctx) {
        let Some(m) = mid(cx) else { return };
        let t = self.p.tick as f64;
        let (db, da) = self.half_spreads(self.q);
        let mut bid = libm::floor((m - db * t) / t) as Price * self.p.tick;
        let mut ask = libm::ceil((m + da * t) / t) as Price * self.p.tick;
        if let Some((a, _)) = cx.book().best(Side::Sell) {
            bid = bid.min(a - self.p.tick);
        }
        if let Some((b, _)) = cx.book().best(Side::Buy) {
            ask = ask.max(b + self.p.tick);
        }
        for (side, px, ok) in
            [(Side::Buy, bid, self.q < self.p.q_max && bid > 0), (Side::Sell, ask, self.q > -self.p.q_max)]
        {
            let mine = self.orders.on_side(side);
            match (mine.first(), ok) {
                (Some(&cl), true) => {
                    if self.orders.open[&cl].1 != px {
                        let n = cx.replace(cl, px, self.p.lot);
                        self.orders.open.remove(&cl);
                        self.orders.add(n, side, px, self.p.lot);
                    }
                }
                (None, true) => {
                    let cl = cx.submit(OrderSpec::limit(side, px, self.p.lot).post_only());
                    self.orders.add(cl, side, px, self.p.lot);
                }
                (Some(&cl), false) => cx.cancel(cl),
                (None, false) => {}
            }
            for &extra in mine.iter().skip(1) {
                cx.cancel(extra);
            }
        }
        self.quoted_mid = Some(m);
        self.last_quote = cx.now();
        self.stats.borrow_mut().requotes += 1;
    }

    fn step(&mut self, cx: &mut Ctx, force: bool) {
        let now = cx.now();
        if let Some(m) = mid(cx) {
            if self.mids.back().is_none_or(|x| x.1 != m) {
                self.mids.push_back((now, m));
            }
            let lo = now - (self.p.vol_window_s * NS) as TsNs;
            while self.mids.len() > 2 && self.mids.front().is_some_and(|x| x.0 < lo) {
                self.mids.pop_front();
            }
        }
        // withdrawal
        if let Some(u) = self.withdrawn_until {
            if now < u {
                return;
            }
            self.withdrawn_until = None;
            self.stats.borrow_mut().withdrawn_s += (now - u + (self.p.recover_s * NS) as TsNs) as f64 / NS;
            self.mids.clear();
        }
        if self.q.abs() > self.p.withdraw_q || self.realised_vol() > self.p.withdraw_vol {
            self.pull(cx);
            // under one-sided pressure the inventory is flattened with a marketable order (itself impact)
            if self.q.abs() > self.p.withdraw_q {
                let side = if self.q > 0 { Side::Sell } else { Side::Buy };
                if let Some((px, _)) = cx.book().best(side.opposite()) {
                    let qty = self.q.unsigned_abs() * self.p.lot;
                    let cl = cx.submit(OrderSpec::limit(side, px, qty).ioc());
                    self.orders.add(cl, side, px, qty);
                    self.stats.borrow_mut().flattened += qty;
                }
            }
            let until = now + (self.p.recover_s * NS) as TsNs;
            self.withdrawn_until = Some(until);
            self.stats.borrow_mut().withdrawals += 1;
            self.timer(cx, until);
            return;
        }
        let moved = match self.quoted_mid {
            None => true,
            Some(qm) => mid(cx).is_some_and(|m| (m - qm).abs() >= self.p.requote_ticks * self.p.tick as f64),
        };
        let age = (now - self.last_quote) as f64 / NS;
        if !(moved || force || age >= self.p.max_life_s) {
            return;
        }
        if age >= self.p.min_life_s {
            self.requote(cx);
            self.timer(cx, now + (self.p.max_life_s * NS) as TsNs);
        } else {
            self.timer(cx, self.last_quote + (self.p.min_life_s * NS) as TsNs + 1);
        }
    }
}

impl Agent for MarketMaker {
    fn on_start(&mut self, cx: &mut Ctx) {
        let w = cx.rng().next_u64();
        let at = cx.now() + exp_ns(w, 1.0 / self.p.min_life_s.max(1e-3));
        self.timer(cx, at);
    }
    fn on_md(&mut self, cx: &mut Ctx, _m: &MdMsg) {
        self.step(cx, false);
    }
    fn on_timer(&mut self, cx: &mut Ctx, _tag: u64) {
        if self.timer_at.is_some_and(|t| cx.now() >= t) {
            self.timer_at = None;
        }
        self.step(cx, true);
        if self.timer_at.is_none() {
            let at = cx.now() + (self.p.max_life_s * NS) as TsNs;
            self.timer(cx, at);
        }
    }
    fn on_report(&mut self, cx: &mut Ctx, r: &ExecReport) {
        let Some((side, price, qty)) = self.orders.report(&r.r) else { return };
        {
            let mut s = self.stats.borrow_mut();
            s.fills += 1;
            match side {
                Side::Buy => {
                    s.bought += qty;
                    s.cash -= price as f64 * qty as f64;
                }
                Side::Sell => {
                    s.sold += qty;
                    s.cash += price as f64 * qty as f64;
                }
            }
            self.q = (s.bought as i64 - s.sold as i64) / self.p.lot.max(1) as i64;
            s.inventory_lots = self.q;
            s.max_abs_inventory_lots = s.max_abs_inventory_lots.max(self.q.abs());
        }
        self.step(cx, true);
    }
}

// ============================================================================================ L-B: metaorders

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct ExecutorParams {
    /// Metaorder arrival rate (1/s) of this executor (one active metaorder at a time; arrivals while busy are lost).
    pub rate: f64,
    /// Size L ~ Pareto: P(L > x) = (x / size_min)^(−tail), capped at `size_cap` shares; tail α = γ + 1 from the
    /// trade-sign ACF exponent γ [lillo2005theory].
    pub size_min: f64,
    pub tail: f64,
    pub size_cap: f64,
    /// Participation rate of the market volume, lognormal around `participation` with log-sd `participation_sd`
    /// (drawn per metaorder), capped at 0.5.
    pub participation: f64,
    pub participation_sd: f64,
    /// Schedule check interval (s) and minimum child (shares).
    pub check_s: f64,
    pub child_min: Qty,
    /// Probability that a child is passive (at the own best, cancelled and re-sent as marketable after `passive_s`
    /// if not filled) rather than marketable.
    pub passive_prob: f64,
    pub passive_s: f64,
    /// Mids recorded this many seconds after each metaorder ends (impact decay, M-LQ-07).
    #[serde(default)]
    pub after_s: Vec<f64>,
}

/// One metaorder, for the impact diagnostics.
#[derive(Clone, Debug, Default, Serialize)]
pub struct MetaRecord {
    pub start: TsNs,
    pub end: Option<TsNs>,
    pub buy: bool,
    pub size: Qty,
    pub participation: f64,
    pub executed: Qty,
    pub notional: f64,
    pub children: u64,
    pub mid_start: f64,
    pub mid_end: Option<f64>,
    pub mid_after: Vec<f64>,
    pub market_volume: Qty,
}

/// Metaorder executor (L-B): metaorders arrive at Poisson times with Pareto sizes and a random side and are executed
/// by a participation-of-volume schedule; children are marketable, or passive with a deadline. Order splitting is what
/// makes trade signs long-memory and impact concave [lillo2005theory; toth2015why; toth2011anomalous].
pub struct MetaorderExecutor {
    p: ExecutorParams,
    orders: Orders,
    active: Option<usize>,
    volume: Qty,
    pub log: Rc<RefCell<Vec<MetaRecord>>>,
}

const T_ARRIVE: u64 = 1;
const T_CHECK: u64 = 2;
const T_PASSIVE: u64 = 3;
const T_AFTER: u64 = 1_000_000;

impl MetaorderExecutor {
    pub fn new(p: ExecutorParams) -> Self {
        MetaorderExecutor { p, orders: Orders::default(), active: None, volume: 0, log: Default::default() }
    }

    fn finish(&mut self, cx: &mut Ctx, i: usize) {
        for cl in self.orders.all() {
            cx.cancel(cl);
        }
        {
            let mut log = self.log.borrow_mut();
            log[i].end = Some(cx.now());
            log[i].mid_end = mid(cx);
            log[i].market_volume = self.volume;
        }
        self.active = None;
        for s in self.p.after_s.clone() {
            cx.set_timer((s * NS) as TsNs + 1, T_AFTER + i as u64);
        }
    }
}

impl Agent for MetaorderExecutor {
    fn on_start(&mut self, cx: &mut Ctx) {
        let w = cx.rng().next_u64();
        cx.set_timer(exp_ns(w, self.p.rate), T_ARRIVE);
    }
    fn on_md(&mut self, _cx: &mut Ctx, m: &MdMsg) {
        if self.active.is_some() {
            if let MdMsg::Execute { qty, .. } | MdMsg::Trade { qty, .. } = *m {
                self.volume += qty;
            }
        }
    }
    fn on_timer(&mut self, cx: &mut Ctx, tag: u64) {
        if tag >= T_AFTER {
            let i = (tag - T_AFTER) as usize;
            if let Some(m) = mid(cx) {
                if let Some(r) = self.log.borrow_mut().get_mut(i) {
                    r.mid_after.push(m);
                }
            }
            return;
        }
        match tag {
            T_ARRIVE => {
                let w = cx.rng().next_u64();
                cx.set_timer(exp_ns(w, self.p.rate), T_ARRIVE);
                if self.active.is_some() {
                    return;
                }
                let Some(m) = mid(cx) else { return };
                let (w1, w2, w3, w4) =
                    (cx.rng().next_u64(), cx.rng().next_u64(), cx.rng().next_u64(), cx.rng().next_u64());
                let size = (self.p.size_min * libm::pow(u01(w1), -1.0 / self.p.tail)).min(self.p.size_cap);
                let size = (libm::round(size / 100.0).max(1.0) * 100.0) as Qty;
                let z = libm::sqrt(-2.0 * libm::log(u01(w2))) * libm::cos(std::f64::consts::TAU * u01(w3));
                let part = (self.p.participation * libm::exp(self.p.participation_sd * z)).clamp(1e-4, 0.5);
                let mut log = self.log.borrow_mut();
                log.push(MetaRecord {
                    start: cx.now(),
                    buy: w4 >> 63 == 0,
                    size,
                    participation: part,
                    mid_start: m,
                    ..Default::default()
                });
                self.active = Some(log.len() - 1);
                self.volume = 0;
                drop(log);
                cx.set_timer((self.p.check_s * NS) as TsNs, T_CHECK);
            }
            T_PASSIVE => {
                // unfilled passive children become marketable at the next check
                for cl in self.orders.all() {
                    cx.cancel(cl);
                }
            }
            _ => {
                let Some(i) = self.active else { return };
                let (buy, size, executed, part) = {
                    let log = self.log.borrow();
                    (log[i].buy, log[i].size, log[i].executed, log[i].participation)
                };
                let target = ((part * self.volume as f64) as Qty).min(size);
                let deficit = target.saturating_sub(executed + self.orders.leaves());
                let left = size - executed - self.orders.leaves().min(size - executed);
                let qty = deficit.min(left);
                if qty >= self.p.child_min.min(left).max(1) {
                    let side = if buy { Side::Buy } else { Side::Sell };
                    let passive = u01(cx.rng().next_u64()) < self.p.passive_prob;
                    let px = if passive { cx.book().best(side) } else { cx.book().best(side.opposite()) }.map(|x| x.0);
                    if let Some(px) = px {
                        let spec = if passive {
                            OrderSpec::limit(side, px, qty).post_only()
                        } else {
                            OrderSpec::limit(side, px, qty).ioc()
                        };
                        let cl = cx.submit(spec);
                        self.orders.add(cl, side, px, qty);
                        self.log.borrow_mut()[i].children += 1;
                        if passive {
                            cx.set_timer((self.p.passive_s * NS) as TsNs + 1, T_PASSIVE);
                        }
                    }
                }
                cx.set_timer((self.p.check_s * NS) as TsNs, T_CHECK);
            }
        }
    }
    fn on_report(&mut self, cx: &mut Ctx, r: &ExecReport) {
        let Some((_, price, qty)) = self.orders.report(&r.r) else { return };
        let Some(i) = self.active else { return };
        let done = {
            let mut log = self.log.borrow_mut();
            let rec = &mut log[i];
            rec.executed += qty;
            rec.notional += price as f64 * qty as f64;
            rec.executed >= rec.size
        };
        if done {
            self.finish(cx, i);
        }
    }
}

// ============================================================================================ impact probe (protocol 3)

/// A synthetic metaorder for the paired impact protocol (`price_formation.md` §5, protocol 3): `size` shares bought or
/// sold by marketable children on a TWAP schedule over `horizon_s`, starting `start_s` after the run starts. The mid
/// is recorded every `record_s` seconds from the start, `record_n` times. With `dry` the probe submits nothing and only
/// records: a run with the dry twin is the counterfactual of the same run with the live probe, because the probe's
/// stream is its own (installed after all other agents) and the background draws do not depend on it (DR-16).
#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct ProbeParams {
    pub start_s: f64,
    pub buy: bool,
    pub size: Qty,
    pub horizon_s: f64,
    pub check_s: f64,
    pub child_min: Qty,
    pub record_s: f64,
    pub record_n: usize,
    #[serde(default)]
    pub dry: bool,
    /// Square-root impact overlay of the live twin (none: the simulator's own impact only).
    #[serde(default)]
    pub impact: Option<ImpactOverlay>,
}

/// Square-root impact overlay of the live twin (`reports/live_twin.md`, step 5). The probe's own flow enters a
/// propagator [bouchaud2004fluctuations; gatheral2010no]: I(t) = k Σ_i √(q_i Δt) (1 + (t − t_i)/τ0)^(−1/2), with q_i
/// the shares executed in check interval i (length Δt = `check_s`) and k = Y σ / (2 √(τ0 V)), so that an execution of
/// Q shares at a constant rate moves the price by Y σ √(Q/V) at its end (σ the day's volatility in price units, V the
/// day's volume in shares; both estimated from the live session by the caller). The shift applies to every price the
/// probe sees and trades at, which is a shift of the whole book as in the earlier simulator's layer: queues and the
/// background flow are unchanged. With `refill` the volume a child takes from the best level without clearing it is
/// put back at once at the same price by a latent-liquidity agent, so the background's queue reaction to the child
/// does not add to the overlay. Calibrated, not validated: public data hold no metaorders.
#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct ImpactOverlay {
    pub y: f64,
    pub sigma: f64,
    pub vday: f64,
    pub tau0_s: f64,
    pub refill: bool,
    /// Refill also the volume of children that cleared the level (put back at the cleared price, post-only): the
    /// strategy's own trades then never move the book and the overlay alone carries the impact.
    #[serde(default)]
    pub refill_all: bool,
}

/// What one probe saw: mids on its grid (None while a side is empty), its execution, and the market volume traded
/// by others from its start to the end of its grid.
#[derive(Clone, Debug, Default, Serialize)]
pub struct ProbeRecord {
    pub start: TsNs,
    pub end: Option<TsNs>,
    pub buy: bool,
    pub size: Qty,
    pub executed: Qty,
    pub notional: f64,
    pub children: u64,
    pub mids: Vec<Option<f64>>,
    pub market_volume: Qty,
    /// Overlay shift (price units, signed by the probe's side) at each mid record; volume put back by the refill.
    pub shift: Vec<f64>,
    pub refilled: Qty,
}

pub struct Probe {
    p: ProbeParams,
    orders: Orders,
    t0: TsNs,
    started: bool,
    pub rec: Rc<RefCell<ProbeRecord>>,
    /// Overlay: (time, √(q Δt)) per check interval with fills, shares filled since the last interval.
    kern: Vec<(TsNs, f64)>,
    pending: Qty,
    refill: Option<Rc<RefCell<std::collections::VecDeque<(Side, Price, Qty)>>>>,
}

const P_START: u64 = 1;
const P_CHECK: u64 = 2;
const P_REC: u64 = 3;

impl Probe {
    pub fn new(p: ProbeParams) -> Self {
        let rec = ProbeRecord { buy: p.buy, size: p.size, ..Default::default() };
        Probe {
            p,
            orders: Orders::default(),
            t0: 0,
            started: false,
            rec: Rc::new(RefCell::new(rec)),
            kern: Vec::new(),
            pending: 0,
            refill: None,
        }
    }

    /// Overlay shift at `now` in price units, signed by the side (+ for a buy).
    pub fn shift(&self, now: TsNs) -> f64 {
        let Some(o) = &self.p.impact else { return 0.0 };
        let k = o.y * o.sigma / (2.0 * libm::sqrt(o.tau0_s * o.vday).max(1e-12));
        let s: f64 = self
            .kern
            .iter()
            .map(|&(t, w)| w / libm::sqrt(1.0 + ((now - t).max(0) as f64 / NS) / o.tau0_s))
            .sum();
        if self.p.buy {
            k * s
        } else {
            -k * s
        }
    }

    /// Close the current check interval of the overlay.
    fn flush(&mut self, now: TsNs) {
        if self.pending > 0 && self.p.impact.is_some() {
            self.kern.push((now, libm::sqrt(self.pending as f64 * self.p.check_s)));
        }
        self.pending = 0;
    }
}

/// Latent liquidity behind a probe with `ImpactOverlay::refill`: the volume a probe child took from the opposite best
/// level is put back at the same price (post-only) when that level is still the best, i.e. the child did not clear it.
pub struct Refill {
    q: Rc<RefCell<std::collections::VecDeque<(Side, Price, Qty)>>>,
    orders: Orders,
    rec: Rc<RefCell<ProbeRecord>>,
    all: bool,
}

impl Agent for Refill {
    fn on_md(&mut self, cx: &mut Ctx, _m: &MdMsg) {
        let items: Vec<(Side, Price, Qty)> = self.q.borrow_mut().drain(..).collect();
        for (side, price, qty) in items {
            let rest = side.opposite();
            if let Some((px, _)) = cx.book().best(rest) {
                // the level is still the best, or (refill_all) it was cleared: the best moved away from the probe
                let cleared = match rest {
                    Side::Sell => px > price,
                    Side::Buy => px < price,
                };
                if px == price || (self.all && cleared) {
                    let cl = cx.submit(OrderSpec::limit(rest, price, qty).post_only());
                    self.orders.add(cl, rest, price, qty);
                    self.rec.borrow_mut().refilled += qty;
                }
            }
        }
    }
    fn on_report(&mut self, _cx: &mut Ctx, r: &ExecReport) {
        self.orders.report(&r.r);
    }
}

impl Agent for Probe {
    fn on_start(&mut self, cx: &mut Ctx) {
        cx.set_timer(((self.p.start_s * NS) as TsNs).max(1), P_START);
    }
    fn on_md(&mut self, _cx: &mut Ctx, m: &MdMsg) {
        let r = &mut *self.rec.borrow_mut();
        if self.started && r.mids.len() < self.p.record_n {
            if let MdMsg::Execute { qty, .. } | MdMsg::Trade { qty, .. } = *m {
                r.market_volume += qty;
            }
        }
    }
    fn on_timer(&mut self, cx: &mut Ctx, tag: u64) {
        match tag {
            P_START => {
                self.started = true;
                self.t0 = cx.now();
                self.rec.borrow_mut().start = self.t0;
                self.on_timer(cx, P_REC);
                if !self.p.dry && self.p.size > 0 {
                    self.on_timer(cx, P_CHECK);
                }
            }
            P_REC => {
                let m = mid(cx);
                let sh = self.shift(cx.now());
                let more = {
                    let mut r = self.rec.borrow_mut();
                    r.mids.push(m.map(|x| x + sh));
                    r.shift.push(sh);
                    r.mids.len() < self.p.record_n
                };
                if more {
                    cx.set_timer(((self.p.record_s * NS) as TsNs).max(1), P_REC);
                }
            }
            _ => {
                self.flush(cx.now());
                let (executed, size) = {
                    let r = self.rec.borrow();
                    (r.executed, r.size)
                };
                if executed >= size {
                    return;
                }
                let el = (cx.now() - self.t0) as f64 / NS;
                let target = ((size as f64 * (el / self.p.horizon_s.max(1e-9)).min(1.0)) as Qty).min(size);
                let left = size - executed - self.orders.leaves().min(size - executed);
                let qty = target.saturating_sub(executed + self.orders.leaves()).min(left);
                if qty >= self.p.child_min.min(left).max(1) {
                    let side = if self.p.buy { Side::Buy } else { Side::Sell };
                    if let Some((px, _)) = cx.book().best(side.opposite()) {
                        let cl = cx.submit(OrderSpec::limit(side, px, qty).ioc());
                        self.orders.add(cl, side, px, qty);
                        self.rec.borrow_mut().children += 1;
                    }
                }
                cx.set_timer(((self.p.check_s * NS) as TsNs).max(1), P_CHECK);
            }
        }
    }
    fn on_report(&mut self, cx: &mut Ctx, r: &ExecReport) {
        let Some((side, price, qty)) = self.orders.report(&r.r) else { return };
        let sh = self.shift(cx.now());
        self.pending += qty;
        if let Some(q) = &self.refill {
            q.borrow_mut().push_back((side, price, qty));
        }
        let done = {
            let mut rec = self.rec.borrow_mut();
            rec.executed += qty;
            rec.notional += (price as f64 + sh) * qty as f64;
            let done = rec.executed >= rec.size && rec.end.is_none();
            if done {
                rec.end = Some(cx.now());
            }
            done
        };
        if done {
            self.flush(cx.now());
        }
    }
}

// ============================================================================================ configuration

/// A group of identical agents: how many, their latency profile (`LatencyProfile::builtin` name), their parameters.
#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Group<P> {
    pub count: usize,
    pub latency: String,
    pub params: P,
}

/// The agent layers of one run (`flow-sim --agents FILE`).
#[derive(Clone, Debug, Default, Serialize, Deserialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct AgentsConfig {
    /// L-C.
    #[serde(default)]
    pub market_makers: Vec<Group<MarketMakerParams>>,
    /// L-B.
    #[serde(default)]
    pub executors: Vec<Group<ExecutorParams>>,
    /// Impact probes (protocol 3), installed last so that the other agents' streams do not depend on them.
    #[serde(default)]
    pub probes: Vec<ProbeParams>,
}

/// Statistics handles of the installed agents.
#[derive(Default)]
pub struct Installed {
    pub market_makers: Vec<Rc<RefCell<MarketMakerStats>>>,
    pub metaorders: Vec<Rc<RefCell<Vec<MetaRecord>>>>,
    pub probes: Vec<Rc<RefCell<ProbeRecord>>>,
}

impl Installed {
    /// Agent statistics as JSON: market makers one by one, metaorders of all executors in start order.
    pub fn summary(&self) -> serde_json::Value {
        let mm: Vec<serde_json::Value> =
            self.market_makers.iter().map(|s| serde_json::to_value(&*s.borrow()).unwrap()).collect();
        let mut meta: Vec<MetaRecord> = self.metaorders.iter().flat_map(|l| l.borrow().clone()).collect();
        meta.sort_by_key(|m| m.start);
        let probes: Vec<ProbeRecord> = self.probes.iter().map(|r| r.borrow().clone()).collect();
        serde_json::json!({"market_makers": mm, "metaorders": meta, "probes": probes})
    }
}

/// Add the configured agents to a simulation (each with the MBO feed and its own latency profile and stream).
pub fn install(cfg: &AgentsConfig, sim: &mut mscl_kernel::Sim) -> Result<Installed, String> {
    use mscl_kernel::latency::LatencyProfile;
    use mscl_kernel::AgentCfg;
    use mscl_md::Subscription;
    let mut out = Installed::default();
    for g in &cfg.market_makers {
        for _ in 0..g.count {
            let a = MarketMaker::new(g.params.clone());
            out.market_makers.push(a.stats.clone());
            sim.add_agent(
                Box::new(a),
                AgentCfg { latency: LatencyProfile::builtin(&g.latency)?, sub: Subscription::Mbo },
            );
        }
    }
    for g in &cfg.executors {
        for _ in 0..g.count {
            let a = MetaorderExecutor::new(g.params.clone());
            out.metaorders.push(a.log.clone());
            sim.add_agent(
                Box::new(a),
                AgentCfg { latency: LatencyProfile::builtin(&g.latency)?, sub: Subscription::Mbo },
            );
        }
    }
    let mut refills = Vec::new();
    for p in &cfg.probes {
        let mut a = Probe::new(p.clone());
        out.probes.push(a.rec.clone());
        if p.impact.as_ref().is_some_and(|o| o.refill) {
            let q = Rc::new(RefCell::new(std::collections::VecDeque::new()));
            a.refill = Some(q.clone());
            let all = p.impact.as_ref().is_some_and(|o| o.refill_all);
            refills.push(Refill { q, orders: Orders::default(), rec: a.rec.clone(), all });
        }
        sim.add_agent(
            Box::new(a),
            AgentCfg { latency: LatencyProfile::builtin("colo_typical")?, sub: Subscription::Mbo },
        );
    }
    // the latent liquidity last, so that no other agent's stream depends on it (a dry probe with the same overlay
    // configuration installs the same agents)
    for r in refills {
        sim.add_agent(Box::new(r), AgentCfg { latency: LatencyProfile::builtin("colo_typical")?, sub: Subscription::Mbo });
    }
    Ok(out)
}
