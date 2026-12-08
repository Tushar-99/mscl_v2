//! M1: the order-level queue-reactive baseline B-QR of the candidate ladder (`order_flow_models.md` §5, "M1 as
//! implemented"), Stage 7 increment 2. Every component is estimated by `python/mscl_v2/calib/m1.py`.
//!
//! **Arrivals.** Displayed limit adds (ADD), marketable orders (MKT) and non-displayed adds (HADD), per side, arrive
//! with intensity μ_e(x) · s_e(τ):
//! * x is the book-state cell: spread bin (`spread_edges`, per stock and era, plus "a side empty") × bin of the
//!   displayed queue at the best bid × bin of the displayed queue at the best ask (`queue_edges`, per stock and era);
//! * s_e(τ) is the seasonality, piecewise constant on bins of `season.step` (5 min) from `season.from`; times outside
//!   the bins use the nearest bin. HADD has a constant rate per side times its own seasonality.
//!
//! **Marks** (unconditional, the M1 rung; state-dependent marks are M2):
//! * ADD offset δ from the same-side best (> 0 behind it, < 0 inside the spread), categorical on
//!   `off_lo …`, **truncated** to prices that do not cross the opposite best (δ ≥ 1 − spread) and renormalised;
//! * sizes from the empirical add / executed-group distributions;
//! * MKT: an immediate-or-cancel limit order k ticks through the opposite best, k from `mkt_walk`;
//! * HADD: placement j ticks inside the same-side best (j = 0: at it, behind the displayed queue), truncated to
//!   j ≤ spread − 1; at tick prices only (midpoint pegs are not modelled, GAP-8).
//!
//! **Cancellation C2** (`order_flow_models.md` §2.3) for every background order, displayed or hidden (AS-09):
//! * hazard h(t) = h_P(age | side, birth class) + h_R(drift bucket | side);
//! * h_P, the *planned* part, is piecewise constant on age bins (`cancel.age_edges`, s) per birth class = offset
//!   bucket at birth (`birth_edges`) × born from a replace; it holds the fleeting and patient components. The planned
//!   cancel time is drawn at birth by inverting the cumulative hazard and scheduled;
//! * h_R, the *reactive* part, depends on the drift: ticks the same-side best has moved away from the order since its
//!   birth (`observe::OrderRow::drift_end`), in buckets (`drift_edges`). It is 0 in the bucket containing drift 0,
//!   which identifies the split. Reactive cancels are a level-free aggregate intensity Σ_b h_R(b) N_b; the order is
//!   chosen uniformly among the background orders in the bucket;
//! * a cancelled displayed order is **replaced** with probability `replace.prob`: the new order (new id, loses
//!   priority) is Δ ticks more aggressive (Δ categorical, truncated to non-crossing prices), with the same size with
//!   probability `replace.same_size`, otherwise a size from the add distribution. The replace leaves the cancel and
//!   the add in the same nanosecond, as the feed shows it (AS-31).
//!
//! **Exact simulation, common random numbers.** Between engine batches, season-bin edges and planned cancels, every
//! Poisson-type intensity is constant, so the next event is found by a time change on one Exp(1) budget (as M0). The
//! k-th Poisson event uses block k of the arrivals and marks streams. Every new order draws its planned lifetime and
//! the marks of its eventual replace from block n of the births stream, n counting the background's births. The same
//! random numbers therefore drive the same events with or without a strategy, up to the state-dependent mapping.
//!
//! **Warm start.** While the real stream builds the book, the generator mirrors the public feed and records each
//! order's birth time, offset, reference best and replace origin. At the first wake it *adopts* the resting real
//! orders of the population (placed 1 … `max_dist` ticks from the opposite best): their planned lifetime is drawn
//! from the conditional law given their exact age, and their drift is measured from their true reference best.
//! Orders outside the population (deep quotes) are left alone, as in M0.
//!
//! **Stability (DR-14).** Generated messages are counted per minute against 5 × the real rate of the time of day
//! (`ref_rate`); windows above it are recorded (`M1Stats::runaway_windows`), never capped.

use crate::m0::{after, sample, Pmf};
use crate::observe;
use mscl_core::*;
use mscl_kernel::rng::{u01, Stream};
use mscl_kernel::{Background, BgView, IdAlloc};
use mscl_md::{mbo_of, MdMsg, PublicBook};
use mscl_profile::Profile;
use rustc_hash::FxHashMap;
use serde::{Deserialize, Serialize};
use std::cell::RefCell;
use std::cmp::Reverse;
use std::collections::{BTreeMap, BinaryHeap};
use std::rc::Rc;

/// The fixed spread bins of the initial proposal (`order_flow_models.md` §3): 1, 2, 3, 4–5, 6–9, ≥ 10 ticks.
pub const PROPOSAL_SPREAD_EDGES: [i64; 5] = [2, 3, 4, 6, 10];

/// Spread bin of a two-sided book: the number of edges ≤ the spread in ticks; `spread_edges.len() + 1` = a side
/// empty.
pub fn spread_bin(spread: Option<i64>, spread_edges: &[i64]) -> usize {
    match spread {
        Some(s) => spread_edges.partition_point(|e| *e <= s),
        None => spread_edges.len() + 1,
    }
}

/// Bucket of x against ascending edges: the number of edges ≤ x.
#[inline]
pub fn bucket(edges: &[i32], x: i32) -> usize {
    edges.partition_point(|e| *e <= x)
}

/// State cell: spread bin × bid-queue bin × ask-queue bin (row-major), with `q` queue bins.
pub fn cell(spread: Option<i64>, qb: Qty, qa: Qty, queue_edges: &[u64], spread_edges: &[i64]) -> usize {
    let q = queue_edges.len() + 1;
    let sb = spread_bin(spread, spread_edges);
    let bin = |x: Qty| queue_edges.partition_point(|e| *e <= x);
    sb * q * q + bin(qb) * q + bin(qa)
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
// unknown fields are an error: a binary older than its parameter file must not silently drop a model component
#[serde(deny_unknown_fields)]
pub struct Season {
    /// Start of bin 0 (ns since midnight) and bin length (ns).
    pub from: TsNs,
    pub step: TsNs,
    /// Factors per bin (mean 1 over the bins), per side [bid / buy, ask / sell].
    pub add: [Vec<f64>; 2],
    pub mkt: [Vec<f64>; 2],
    pub hadd: [Vec<f64>; 2],
}

impl Season {
    fn n(&self) -> usize {
        self.add[0].len()
    }
    pub fn bin(&self, t: TsNs) -> usize {
        ((t - self.from).div_euclid(self.step)).clamp(0, self.n() as i64 - 1) as usize
    }
    /// Next bin edge strictly after t inside the binned range.
    fn next_edge(&self, t: TsNs) -> Option<TsNs> {
        let end = self.from + self.n() as i64 * self.step;
        if t >= end - self.step {
            return None;
        }
        if t < self.from {
            return Some(self.from + self.step);
        }
        Some(self.from + ((t - self.from).div_euclid(self.step) + 1) * self.step)
    }
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Cancel {
    /// Age-bin edges in seconds: bin j = [e_j, e_{j+1}), the last bin open; e_0 = 0.
    pub age_edges: Vec<f64>,
    /// Offset buckets at birth (ascending edges on δ; an order placed with its side empty counts as δ = −1).
    pub birth_edges: Vec<i32>,
    /// Planned hazard (1/s): [side][class][age bin], class = birth bucket + n_buckets × born-from-replace.
    pub planned: [Vec<Vec<f64>>; 2],
    /// Drift buckets (ascending edges on drift in ticks).
    pub drift_edges: Vec<i32>,
    /// Reactive hazard (1/s) per drift bucket; 0 in the bucket of drift 0.
    pub reactive: [Vec<f64>; 2],
    /// M2: proportional modulation of the planned hazard of displayed orders at the same-side best (absent in M1).
    #[serde(default)]
    pub best: Option<BestMult>,
    /// M2 with the distance covariate: multiplier g(d) of the planned hazard (`planned`) of displayed orders d ≥ 1
    /// ticks behind the same-side best, per side and distance bin (`observe::dist_bin`; exposure-weighted mean 1).
    /// Old orders one or two ticks behind the best cancel several times faster than deep ones; without it they age in
    /// place and are promoted into the best queue (`reports/stage7_increment3.md`).
    #[serde(default)]
    pub away: Option<[Vec<f64>; 2]>,
}

/// Cancellation at the best as a stratified proportional hazard (Cox): a displayed background order at the
/// same-side best has planned hazard h_B(age | class) · r(z), z = queue third · 5 + imbalance bin (`observe::imb_bin`
/// of its level against the opposite best level); elsewhere the planned hazard is `Cancel::planned`. Old orders at the
/// best keep cancelling (0.05–0.14 /s after a minute) while old orders away from it almost never do, so one age curve
/// for both lets queues at the best grow without bound (`reports/stage7_increment3.md`).
#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct BestMult {
    /// h_B: [side][class][age bin], like `Cancel::planned`.
    pub planned: [Vec<Vec<f64>>; 2],
    /// r(z) per side (exposure-weighted mean 1): z = 0 … observe::N_ZP − 1 (queue third × imbalance), or
    /// 0 … observe::N_Z − 1 with the own L1 size bin (`observe::size_bin`) as the last index.
    pub mult: [Vec<f64>; 2],
}

impl Cancel {
    pub fn n_birth(&self) -> usize {
        self.birth_edges.len() + 1
    }
    pub fn class(&self, off: Option<i32>, repl_born: bool) -> usize {
        bucket(&self.birth_edges, off.unwrap_or(-1)) + if repl_born { self.n_birth() } else { 0 }
    }
    /// Remaining planned life (s) of an order of age `age` (s) with hazard `h`, for an Exp(1) draw `e`; None = never.
    pub fn residual(&self, h: &[f64], age: f64, e: f64) -> Option<f64> {
        let ed = &self.age_edges;
        let mut j = ed.partition_point(|x| *x <= age).saturating_sub(1);
        let (mut t, mut e) = (age, e);
        loop {
            let hi = if j + 1 < ed.len() { ed[j + 1] } else { f64::INFINITY };
            let r = h[j];
            if r > 0.0 && t + e / r < hi {
                return Some(t + e / r - age);
            }
            if hi.is_infinite() {
                return None;
            }
            e -= r * (hi - t);
            t = hi;
            j += 1;
        }
    }
    /// Cumulative planned hazard H(age) = ∫₀^age h (age in s).
    pub fn cum(&self, h: &[f64], age: f64) -> f64 {
        let ed = &self.age_edges;
        let mut tot = 0.0;
        for (j, lo) in ed.iter().enumerate() {
            if age <= *lo {
                break;
            }
            let hi = if j + 1 < ed.len() { ed[j + 1] } else { f64::INFINITY };
            tot += h[j] * (age.min(hi) - lo);
        }
        tot
    }
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Hawkes {
    /// ω_m (1/s).
    pub decays: Vec<f64>,
    /// α[child 0…3][parent 0…5][decay]: expected children of that type per parent through that decay.
    pub alpha: Vec<Vec<Vec<f64>>>,
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Replace {
    /// Probability that a cancel of a displayed order is a replace, per side.
    pub prob: [f64; 2],
    /// Price change in ticks toward the opposite side (+ = more aggressive): probabilities for Δ = dprice_lo ….
    pub dprice_lo: i32,
    pub dprice_probs: Vec<f64>,
    /// Probability that the new order keeps the remaining size, per side.
    pub same_size: [f64; 2],
    /// Replace marks by the order's location when it is cancelled (`replace_loc`: 0 at or inside the same-side
    /// best, 1 one tick behind it, 2 further): probability per side and location, and the Δ law per location (same
    /// support as `dprice_probs`). Real orders one tick behind the best are replaced in a third to two fifths of their
    /// cancels, nearly always onto the best; at the best under 1 % (`reports/stage7_increment3.md`, EV-17).
    #[serde(default)]
    pub loc_prob: Option<[[f64; 3]; 2]>,
    #[serde(default)]
    pub loc_dprice_probs: Option<[Vec<f64>; 3]>,
}

/// Location class of a resting order for the replace marks: 0 at or inside the same-side best, 1 one tick behind it,
/// 2 further behind (or no best).
pub fn replace_loc(side: Side, price: Price, best: Option<Price>, tick: Price) -> usize {
    let Some(b) = best else { return 2 };
    let d = match side {
        Side::Buy => (b - price) / tick,
        Side::Sell => (price - b) / tick,
    };
    match d {
        i64::MIN..=0 => 0,
        1 => 1,
        _ => 2,
    }
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Hidden {
    /// Base rate (1/s) per side, times `season.hadd`.
    pub rate: [f64; 2],
    /// Probabilities of j = 0, 1, 2, … ticks inside the same-side best.
    pub placement: Vec<f64>,
    pub size: Pmf,
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct M1Params {
    #[serde(default)]
    pub provenance: serde_json::Value,
    /// Displayed L1 queue-size bin edges (shares), ascending.
    pub queue_edges: Vec<u64>,
    /// Spread bin edges (ticks, ascending, ≥ 2): bins [1, e₁), [e₁, e₂), …, plus one bin for a side empty.
    pub spread_edges: Vec<i64>,
    pub season: Season,
    /// Baselines μ (1/s) per state cell, per side.
    pub add_rate: [Vec<f64>; 2],
    pub mkt_rate: [Vec<f64>; 2],
    /// ADD offsets δ = off_lo, off_lo + 1, … (off_lo ≤ 0) and their probabilities per side.
    pub off_lo: i32,
    pub off_probs: [Vec<f64>; 2],
    pub add_size: Pmf,
    pub mkt_size: Pmf,
    /// Probabilities of a limit k = 0, 1, … ticks through the opposite best.
    pub mkt_walk: Vec<f64>,
    pub hidden: Hidden,
    pub cancel: Cancel,
    pub replace: Replace,
    /// Real messages per second per season bin (runaway monitor); empty = no monitor.
    #[serde(default)]
    pub ref_rate: Vec<f64>,
    /// Population bound for adoption at a warm start (ticks from the opposite best).
    pub max_dist: usize,
    /// M2: ADD offset probabilities (same support as `off_probs`) per side and mark state z = spread bin × own-queue
    /// bin (two-sided books; one-sided books use `off_probs`).
    #[serde(default)]
    pub off_cond: Option<[Vec<Vec<f64>>; 2]>,
    /// M3: excitation of the arrival processes (child types ADD bid, ADD ask, MKT buy, MKT sell) by public feed
    /// events (parent types ADD bid, ADD ask, CANCEL bid, CANCEL ask, MKT buy, MKT sell), simulated by its branching
    /// representation: every parent draws Poisson(α^m_{c p}) children of type c after Exp(ω_m) delays.
    #[serde(default)]
    pub hawkes: Option<Hawkes>,
    /// M2: market-order templates per side and mark state z = spread bin × opposite-queue bin: [r, levels, hidden]
    /// from real aggressor groups (r = visible executed / opposite L1 queue before the group). A template becomes an
    /// IOC order of size round(r · current opposite queue) + hidden (hidden only when levels = 0), limited to
    /// levels − 1 ticks through the opposite best.
    #[serde(default)]
    pub mkt_templates: Option<[Vec<Vec<[f64; 3]>>; 2]>,
}

fn check_probs(name: &str, p: &[f64]) -> Result<(), String> {
    if p.is_empty() || p.iter().any(|x| !(x.is_finite() && *x >= 0.0)) {
        return Err(format!("m1: {name}: probabilities must be non-empty, finite and non-negative"));
    }
    let s: f64 = p.iter().sum();
    if (s - 1.0).abs() > 1e-6 {
        return Err(format!("m1: {name}: probabilities sum to {s}"));
    }
    Ok(())
}

fn check_rates(name: &str, v: &[f64], n: usize) -> Result<(), String> {
    if v.len() != n {
        return Err(format!("m1: {name}: length {} ≠ {n}", v.len()));
    }
    if v.iter().any(|x| !(x.is_finite() && *x >= 0.0)) {
        return Err(format!("m1: {name}: rates must be finite and non-negative"));
    }
    Ok(())
}

impl M1Params {
    pub fn n_cells(&self) -> usize {
        let q = self.queue_edges.len() + 1;
        (self.spread_edges.len() + 2) * q * q
    }
    pub fn validate(&self) -> Result<(), String> {
        if self.queue_edges.windows(2).any(|w| w[0] >= w[1]) {
            return Err("m1: queue_edges must be strictly ascending".into());
        }
        if self.spread_edges.windows(2).any(|w| w[0] >= w[1]) || self.spread_edges.first().is_some_and(|e| *e < 2) {
            return Err("m1: spread_edges must be strictly ascending and ≥ 2".into());
        }
        let nc = self.n_cells();
        let sn = self.season.n();
        if sn == 0 || self.season.step <= 0 {
            return Err("m1: season needs ≥ 1 bin and a positive step".into());
        }
        for s in 0..2 {
            check_rates("add_rate", &self.add_rate[s], nc)?;
            check_rates("mkt_rate", &self.mkt_rate[s], nc)?;
            check_rates("season.add", &self.season.add[s], sn)?;
            check_rates("season.mkt", &self.season.mkt[s], sn)?;
            check_rates("season.hadd", &self.season.hadd[s], sn)?;
            check_probs("off_probs", &self.off_probs[s])?;
            check_rates("hidden.rate", &self.hidden.rate[s..s + 1], 1)?;
        }
        if self.off_lo > 0 {
            return Err("m1: off_lo must be ≤ 0".into());
        }
        self.add_size.validate()?;
        self.mkt_size.validate()?;
        self.hidden.size.validate()?;
        check_probs("mkt_walk", &self.mkt_walk)?;
        check_probs("hidden.placement", &self.hidden.placement)?;
        let c = &self.cancel;
        if c.age_edges.first() != Some(&0.0) || c.age_edges.windows(2).any(|w| w[0] >= w[1]) {
            return Err("m1: cancel.age_edges must start at 0 and be strictly ascending".into());
        }
        if c.birth_edges.windows(2).any(|w| w[0] >= w[1]) || c.drift_edges.windows(2).any(|w| w[0] >= w[1]) {
            return Err("m1: birth_edges and drift_edges must be strictly ascending".into());
        }
        let anchor = bucket(&c.drift_edges, 0);
        for s in 0..2 {
            if c.planned[s].len() != 2 * c.n_birth() {
                return Err("m1: cancel.planned needs 2 × (birth buckets) classes per side".into());
            }
            for h in &c.planned[s] {
                check_rates("cancel.planned", h, c.age_edges.len())?;
            }
            check_rates("cancel.reactive", &c.reactive[s], c.drift_edges.len() + 1)?;
            if c.reactive[s][anchor] != 0.0 {
                return Err("m1: the reactive hazard must be 0 in the bucket of drift 0".into());
            }
        }
        let r = &self.replace;
        check_probs("replace.dprice_probs", &r.dprice_probs)?;
        if let Some(lp) = &r.loc_prob {
            if lp.iter().flatten().any(|x| !(0.0..=1.0).contains(x)) {
                return Err("m1: replace.loc_prob must lie in [0, 1]".into());
            }
        }
        if let Some(ld) = &r.loc_dprice_probs {
            for l in ld {
                if l.len() != r.dprice_probs.len() {
                    return Err("m1: replace.loc_dprice_probs needs the support of dprice_probs".into());
                }
                check_probs("replace.loc_dprice_probs", l)?;
            }
        }
        if r.prob.iter().chain(&r.same_size).any(|x| !(0.0..=1.0).contains(x)) {
            return Err("m1: replace probabilities must lie in [0, 1]".into());
        }
        if !self.ref_rate.is_empty() {
            check_rates("ref_rate", &self.ref_rate, sn)?;
        }
        let nz = (self.spread_edges.len() + 1) * (self.queue_edges.len() + 1);
        if let Some(bm) = &c.best {
            for s in 0..2 {
                if bm.planned[s].len() != 2 * c.n_birth() {
                    return Err("m1: cancel.best.planned needs the classes of cancel.planned".into());
                }
                for h in &bm.planned[s] {
                    check_rates("cancel.best.planned", h, c.age_edges.len())?;
                }
                // N_ZP cells (position × imbalance) or N_Z (× own L1 size bin)
                let nz = bm.mult[s].len();
                check_rates("cancel.best.mult", &bm.mult[s], if nz == observe::N_ZP { nz } else { observe::N_Z })?;
                if bm.mult[s].iter().any(|x| *x <= 0.0) {
                    return Err("m1: cancel.best.mult must be positive".into());
                }
            }
        }
        if let Some(am) = &c.away {
            for g in am {
                check_rates("cancel.away", g, observe::N_DIST)?;
                if g.iter().any(|x| *x <= 0.0) {
                    return Err("m1: cancel.away must be positive".into());
                }
            }
        }
        if let Some(oc) = &self.off_cond {
            for side in oc {
                if side.len() != nz {
                    return Err(format!("m1: off_cond needs {nz} mark states per side"));
                }
                for p in side {
                    if p.len() != self.off_probs[0].len() {
                        return Err("m1: off_cond vectors must have the support of off_probs".into());
                    }
                    check_probs("off_cond", p)?;
                }
            }
        }
        if let Some(h) = &self.hawkes {
            if h.decays.is_empty() || h.decays.iter().any(|w| !(w.is_finite() && *w > 0.0)) {
                return Err("m1: hawkes.decays must be positive".into());
            }
            if h.alpha.len() != 4 || h.alpha.iter().any(|c| c.len() != 6 || c.iter().any(|p| p.len() != h.decays.len()))
            {
                return Err("m1: hawkes.alpha must be [4][6][decays]".into());
            }
            if h.alpha.iter().flatten().flatten().any(|x| !(x.is_finite() && *x >= 0.0)) {
                return Err("m1: hawkes.alpha must be finite and non-negative".into());
            }
        }
        if let Some(mt) = &self.mkt_templates {
            for side in mt {
                if side.len() != nz || side.iter().any(|c| c.is_empty()) {
                    return Err(format!("m1: mkt_templates needs {nz} non-empty mark states per side"));
                }
                if side.iter().flatten().any(|t| !(t[0].is_finite() && t[0] >= 0.0 && t[1] >= 0.0 && t[2] >= 0.0)) {
                    return Err("m1: mkt_templates must be finite and non-negative".into());
                }
            }
        }
        Ok(())
    }
}

#[derive(Clone, Debug, Default, Serialize, PartialEq)]
pub struct M1Stats {
    /// Wake-ups that generated something.
    pub events: u64,
    pub adds: [u64; 2],
    pub mkts: [u64; 2],
    pub hadds: [u64; 2],
    pub planned: [u64; 2],
    pub reactive: [u64; 2],
    /// Planned-cancel reschedules after a change of the at-best multiplier (M2).
    pub rescheduled: u64,
    pub replaces: [u64; 2],
    /// Adds or market orders without a reference price; offset distributions with no mass left after truncation.
    pub no_reference: u64,
    pub trunc_empty: u64,
    /// Wake-ups at season edges or for orders that had already gone.
    pub noop_wakes: u64,
    pub adopted: u64,
    /// Resting real orders at the warm start outside the population (left alone) or without a recorded birth.
    pub adopt_frozen: u64,
    pub adopt_unknown: u64,
    pub runaway_windows: u64,
    pub max_window_ratio: f64,
    /// M3: parents seen, children spawned and fired.
    pub parents: u64,
    pub children: u64,
    pub children_fired: u64,
}

/// One background order.
#[derive(Clone, Debug)]
struct Own {
    side: Side,
    price: Price,
    qty: Qty,
    hidden: bool,
    /// Reference best for the drift.
    rb: Price,
    /// Planned cancel time.
    due: Option<TsNs>,
    /// Uniforms for the marks of its cancel: [replace?, Δ price, size].
    u: [f64; 3],
    /// Planned-life budget: birth, class, remaining Exp(1) budget at `t_upd`, current at-best multiplier.
    birth: TsNs,
    cls: u8,
    e_rem: f64,
    t_upd: TsNs,
    mult: f64,
    /// Planned-hazard stratum: false = away from the best (`Cancel::planned`), true = at it (`BestMult::planned`).
    at_best: bool,
}

#[derive(Clone, Copy, Debug)]
struct WarmRec {
    birth: TsNs,
    off: Option<i32>,
    rb: Price,
    pop: bool,
    repl: bool,
}

fn cumsum(p: &[f64]) -> Vec<f64> {
    let mut c = 0.0;
    p.iter()
        .map(|x| {
            c += x;
            c
        })
        .collect()
}

/// Index drawn from `cum` restricted to j0 ..= j1 (None when that range has no mass).
fn sample_range(cum: &[f64], j0: usize, j1: usize, u: f64) -> Option<usize> {
    if j0 > j1 || j0 >= cum.len() {
        return None;
    }
    let j1 = j1.min(cum.len() - 1);
    let lo = if j0 == 0 { 0.0 } else { cum[j0 - 1] };
    let hi = cum[j1];
    if hi <= lo {
        return None;
    }
    let x = lo + u * (hi - lo);
    Some(cum.partition_point(|c| *c <= x).clamp(j0, j1))
}

/// A value of `pmf` other than `exclude`, drawn with the remaining probabilities renormalised (`exclude` itself when
/// it is the only value with mass).
fn sample_excluding(pmf: &Pmf, cum: &[f64], exclude: Qty, u: f64) -> Qty {
    let total = cum[cum.len() - 1];
    let Some(e) = pmf.values.iter().position(|v| *v == exclude) else {
        return pmf.values[sample(cum, u)];
    };
    let (lo, pe) = (if e == 0 { 0.0 } else { cum[e - 1] }, pmf.probs[e]);
    if total - pe <= 0.0 {
        return exclude;
    }
    let mut x = u * (total - pe);
    if x >= lo {
        x += pe;
    }
    let j = cum.partition_point(|c| *c <= x).min(cum.len() - 1);
    if j == e {
        // rounding at the boundary: the next value with mass
        return pmf.values[(e + 1..cum.len()).find(|i| pmf.probs[*i] > 0.0).unwrap_or(e.saturating_sub(1))];
    }
    pmf.values[j]
}

pub struct M1 {
    p: M1Params,
    profile: Profile,
    off_cum: [Vec<f64>; 2],
    off_cond_cum: Option<[Vec<Vec<f64>>; 2]>,
    add_size_cum: Vec<f64>,
    mkt_size_cum: Vec<f64>,
    walk_cum: Vec<f64>,
    hplace_cum: Vec<f64>,
    hsize_cum: Vec<f64>,
    dp_cum: Vec<f64>,
    /// Cumulative Δ laws by location (replace marks by location), if any.
    dp_cum_loc: Option<[Vec<f64>; 3]>,
    arrivals: Stream,
    marks: Stream,
    births: Stream,
    adopts: Stream,
    k: u64,
    nb: u64,
    e_rem: Option<f64>,
    t_last: TsNs,
    rate_last: f64,
    due: Option<TsNs>,
    /// Current intensities: ADD bid, ADD ask, MKT buy, MKT sell, HADD bid, HADD ask; reactive per side and bucket.
    w: [f64; 6],
    wr: [Vec<f64>; 2],
    /// Own displayed orders at each side's best and their z (M2 modulation).
    at_best: [FxHashMap<OrderId, u8>; 2],
    /// Distance covariate: the best each side's away multipliers were set against, and orders registered since.
    away_best: [Option<Price>; 2],
    away_new: [Vec<OrderId>; 2],
    /// M3: spawning and child-mark streams, cumulative α per parent type over (child, decay), scheduled children.
    kids: Stream,
    kmarks: Stream,
    hk_cum: Vec<Vec<f64>>,
    n_par: u64,
    n_kid: u64,
    kid_heap: BinaryHeap<Reverse<(TsNs, u64, u8)>>,
    /// Population flag of every visible order (parents of M3 are population adds and cancels).
    vis_pop: FxHashMap<OrderId, bool>,
    last_best: [Option<Price>; 2],
    own: FxHashMap<OrderId, Own>,
    by_ref: [BTreeMap<Price, Vec<OrderId>>; 2],
    pos: FxHashMap<OrderId, usize>,
    dcount: [Vec<u64>; 2],
    dbest: [Option<Price>; 2],
    heap: BinaryHeap<Reverse<(TsNs, OrderId)>>,
    adopted: bool,
    mirror: Option<PublicBook>,
    warm: FxHashMap<OrderId, WarmRec>,
    last_del: Option<(TsNs, Side)>,
    win: i64,
    win_n: u64,
    pub stats: Rc<RefCell<M1Stats>>,
}

#[derive(Clone, Copy, PartialEq)]
enum Cause {
    Planned,
    Reactive,
}

impl M1 {
    /// Streams: `arrivals` (Exp(1) budgets), `marks` (marks of Poisson events), `births` (per-order lifetime and
    /// replace draws), `adopts` (draws of adopted real orders).
    pub fn new(
        p: M1Params,
        profile: Profile,
        arrivals: Stream,
        marks: Stream,
        births: Stream,
        adopts: Stream,
        extra: [Stream; 2],
    ) -> Result<Self, String> {
        p.validate()?;
        let hk_cum = p.hawkes.as_ref().map_or(vec![], |h| {
            (0..6)
                .map(|par| {
                    let mut c = 0.0;
                    let mut v = Vec::new();
                    for ch in &h.alpha {
                        for a in &ch[par] {
                            c += a;
                            v.push(c);
                        }
                    }
                    v
                })
                .collect()
        });
        let [kids, kmarks] = extra;
        let nd = p.cancel.drift_edges.len() + 1;
        Ok(M1 {
            off_cum: [cumsum(&p.off_probs[0]), cumsum(&p.off_probs[1])],
            off_cond_cum: p
                .off_cond
                .as_ref()
                .map(|oc| [oc[0].iter().map(|v| cumsum(v)).collect(), oc[1].iter().map(|v| cumsum(v)).collect()]),
            add_size_cum: p.add_size.cumulative(),
            mkt_size_cum: p.mkt_size.cumulative(),
            walk_cum: cumsum(&p.mkt_walk),
            hplace_cum: cumsum(&p.hidden.placement),
            hsize_cum: p.hidden.size.cumulative(),
            dp_cum: cumsum(&p.replace.dprice_probs),
            dp_cum_loc: p.replace.loc_dprice_probs.as_ref().map(|l| [cumsum(&l[0]), cumsum(&l[1]), cumsum(&l[2])]),
            p,
            profile,
            arrivals,
            marks,
            births,
            adopts,
            k: 0,
            nb: 0,
            e_rem: None,
            t_last: 0,
            rate_last: 0.0,
            due: None,
            w: [0.0; 6],
            wr: [vec![0.0; nd], vec![0.0; nd]],
            at_best: [FxHashMap::default(), FxHashMap::default()],
            away_best: [None, None],
            away_new: [Vec::new(), Vec::new()],
            kids,
            kmarks,
            hk_cum,
            n_par: 0,
            n_kid: 0,
            kid_heap: BinaryHeap::new(),
            vis_pop: FxHashMap::default(),
            last_best: [None, None],
            own: FxHashMap::default(),
            by_ref: [BTreeMap::new(), BTreeMap::new()],
            pos: FxHashMap::default(),
            dcount: [vec![0; nd], vec![0; nd]],
            dbest: [None, None],
            heap: BinaryHeap::new(),
            adopted: false,
            mirror: Some(PublicBook::new()),
            warm: FxHashMap::default(),
            last_del: None,
            win: i64::MIN,
            win_n: 0,
            stats: Rc::new(RefCell::new(M1Stats::default())),
        })
    }

    #[inline]
    fn tick(&self, p: Price) -> Price {
        self.profile.tick_at(p.max(1))
    }

    /// Signed drift (ticks) of an order with reference best `rb` against the same-side best `best`.
    fn drift(&self, side: Side, rb: Price, best: Price) -> i32 {
        let t = self.tick(rb.min(best));
        (match side {
            Side::Buy => (best - rb) / t,
            Side::Sell => (rb - best) / t,
        }) as i32
    }

    fn dbucket(&self, side: Side, rb: Price, best: Price) -> usize {
        bucket(&self.p.cancel.drift_edges, self.drift(side, rb, best))
    }

    fn register(&mut self, id: OrderId, o: Own) {
        let k = o.side.idx();
        let v = self.by_ref[k].entry(o.rb).or_default();
        self.pos.insert(id, v.len());
        v.push(id);
        if let Some(b) = self.dbest[k] {
            let j = self.dbucket(o.side, o.rb, b);
            self.dcount[k][j] += 1;
        }
        if let Some(d) = o.due {
            self.heap.push(Reverse((d, id)));
        }
        if self.p.cancel.away.is_some() && !o.hidden {
            self.away_new[k].push(id);
        }
        self.own.insert(id, o);
    }

    fn unregister(&mut self, id: OrderId) -> Option<Own> {
        let o = self.own.remove(&id)?;
        let k = o.side.idx();
        let i = self.pos.remove(&id).expect("indexed");
        let v = self.by_ref[k].get_mut(&o.rb).expect("reference entry");
        v.swap_remove(i);
        if i < v.len() {
            self.pos.insert(v[i], i);
        }
        if v.is_empty() {
            self.by_ref[k].remove(&o.rb);
        }
        if let Some(b) = self.dbest[k] {
            let j = self.dbucket(o.side, o.rb, b);
            self.dcount[k][j] -= 1;
        }
        Some(o)
    }

    /// Same-side bests (last known when a side is empty) and drift counts against the current displayed bests.
    fn refresh(&mut self, v: &BgView) {
        for side in [Side::Buy, Side::Sell] {
            let k = side.idx();
            let cur = v.book.best_displayed(side);
            if cur.is_some() {
                self.last_best[k] = cur;
            }
            let b = cur.or(self.dbest[k]);
            if b == self.dbest[k] {
                continue;
            }
            self.dbest[k] = b;
            let Some(b) = b else { continue };
            let mut h = vec![0u64; self.dcount[k].len()];
            for (rb, ids) in &self.by_ref[k] {
                h[self.dbucket(side, *rb, b)] += ids.len() as u64;
            }
            self.dcount[k] = h;
        }
    }

    /// Total Poisson-type intensity at t; fills `w` and `wr`.
    fn total(&mut self, t: TsNs, v: &BgView) -> f64 {
        if v.session != SessionState::Continuous {
            return 0.0;
        }
        self.refresh(v);
        let (bid, ask) = (v.book.best_displayed(Side::Buy), v.book.best_displayed(Side::Sell));
        let q = |side: Side, p: Option<Price>| p.and_then(|p| v.book.level(side, p)).map_or(0, |l| l.disp);
        let spread = match (bid, ask) {
            (Some(b), Some(a)) => Some((a - b) / self.tick(b)),
            _ => None,
        };
        let c = cell(spread, q(Side::Buy, bid), q(Side::Sell, ask), &self.p.queue_edges, &self.p.spread_edges);
        let j = self.p.season.bin(t);
        let (p, s) = (&self.p, &self.p.season);
        self.w = [
            p.add_rate[0][c] * s.add[0][j],
            p.add_rate[1][c] * s.add[1][j],
            p.mkt_rate[0][c] * s.mkt[0][j],
            p.mkt_rate[1][c] * s.mkt[1][j],
            p.hidden.rate[0] * s.hadd[0][j],
            p.hidden.rate[1] * s.hadd[1][j],
        ];
        let mut tot: f64 = self.w.iter().sum();
        for k in 0..2 {
            for (b, n) in self.dcount[k].iter().enumerate() {
                let x = self.p.cancel.reactive[k][b] * *n as f64;
                self.wr[k][b] = x;
                tot += x;
            }
        }
        tot
    }

    /// M2: set the at-best multipliers of the own displayed orders at each side's best (and back to 1 for those that
    /// left it), rescheduling their planned cancels from the budget left (exact for a piecewise-constant multiplier).
    fn modulate(&mut self, t: TsNs, v: &BgView) {
        let Some(bm) = self.p.cancel.best.clone() else { return };
        for side in [Side::Buy, Side::Sell] {
            let k = side.idx();
            let mut now: FxHashMap<OrderId, u8> = FxHashMap::default();
            if let Some(best) = v.book.best_displayed(side) {
                let l = v.book.level(side, best).expect("best level");
                let n =
                    l.classes[PriorityClass::EloDisplayed.idx()].len + l.classes[PriorityClass::Displayed.idx()].len;
                let opp = v
                    .book
                    .best_displayed(side.opposite())
                    .and_then(|p| v.book.level(side.opposite(), p))
                    .map_or(0, |x| x.disp);
                let ib = observe::imb_bin(l.disp, opp);
                let sized = bm.mult[k].len() == observe::N_Z;
                let sb = observe::size_bin(l.disp);
                let mut r = 0u32;
                for class in [PriorityClass::EloDisplayed, PriorityClass::Displayed] {
                    for node in v.book.queue_nodes(side, best, class) {
                        if node.owner == BACKGROUND_OWNER && self.own.contains_key(&node.id) {
                            let zp = observe::queue_third(r, n) * observe::N_IMB + ib;
                            now.insert(node.id, if sized { zp * observe::N_SIZE + sb } else { zp } as u8);
                        }
                        r += 1;
                    }
                }
            }
            let old = std::mem::take(&mut self.at_best[k]);
            for id in old.keys() {
                if !now.contains_key(id) {
                    self.set_state(*id, false, 1.0, t);
                }
            }
            for (id, z) in &now {
                if old.get(id) != Some(z) {
                    self.set_state(*id, true, bm.mult[k][*z as usize], t);
                }
            }
            self.at_best[k] = now;
            // distance covariate: orders behind the best take g(d); every order of a side whose best moved, otherwise
            // the orders registered since the last call (an order at or inside the best is left to the at-best stratum)
            if let Some(am) = &self.p.cancel.away {
                let g = am[k].clone();
                let best = v.book.best_displayed(side);
                let ids: Vec<OrderId> = if best != self.away_best[k] {
                    self.away_best[k] = best;
                    self.away_new[k].clear();
                    self.own.iter().filter(|(_, o)| o.side == side && !o.hidden).map(|(id, _)| *id).collect()
                } else {
                    std::mem::take(&mut self.away_new[k])
                };
                let Some(b) = best else { continue };
                for id in ids {
                    if self.at_best[k].contains_key(&id) {
                        continue;
                    }
                    let Some(price) = self.own.get(&id).map(|o| o.price) else { continue };
                    let tk = self.tick(price.min(b));
                    let d = match side {
                        Side::Buy => (b - price) / tk,
                        Side::Sell => (price - b) / tk,
                    };
                    if d >= 1 {
                        self.set_state(id, false, g[observe::dist_bin(d as i32)], t);
                    }
                }
            }
        }
    }

    /// The planned-hazard curve of a stratum.
    fn curve(&self, side: Side, cls: usize, at_best: bool) -> &[f64] {
        match (&self.p.cancel.best, at_best) {
            (Some(bm), true) => &bm.planned[side.idx()][cls],
            _ => &self.p.cancel.planned[side.idx()][cls],
        }
    }

    fn set_state(&mut self, id: OrderId, at_best: bool, m: f64, t: TsNs) {
        let Some(o) = self.own.get(&id) else { return };
        if o.mult == m && o.at_best == at_best {
            return;
        }
        let (side, cls, birth, e_rem, t_upd, m_old, s_old) =
            (o.side, o.cls as usize, o.birth, o.e_rem, o.t_upd, o.mult, o.at_best);
        let (a0, a1) = ((t_upd - birth).max(0) as f64 * 1e-9, (t - birth).max(0) as f64 * 1e-9);
        let h_old = self.curve(side, cls, s_old);
        let e = (e_rem - m_old * (self.p.cancel.cum(h_old, a1) - self.p.cancel.cum(h_old, a0))).max(0.0);
        let h_new = self.curve(side, cls, at_best);
        let due = self.p.cancel.residual(h_new, a1, e / m).and_then(|r| after(t, r));
        let o = self.own.get_mut(&id).expect("own order");
        o.e_rem = e;
        o.t_upd = t;
        o.mult = m;
        o.at_best = at_best;
        o.due = due;
        if let Some(d) = due {
            self.heap.push(Reverse((d, id)));
        }
        self.stats.borrow_mut().rescheduled += 1;
    }

    /// Planned cancel time for a new order of class `cls` at age 0, from its birth draw.
    fn planned_due(&self, side: Side, cls: usize, t: TsNs, age: f64, u: f64) -> Option<TsNs> {
        let e = -libm::log(u);
        let h = &self.p.cancel.planned[side.idx()][cls];
        self.p.cancel.residual(h, age, e).and_then(|r| after(t, r))
    }

    /// A new background order: birth draws from block `nb` of the births stream.
    #[allow(clippy::too_many_arguments)]
    fn born(&mut self, id: OrderId, side: Side, price: Price, qty: Qty, hidden: bool, rb: Price, cls: usize, t: TsNs) {
        let b = self.births.block(self.nb);
        self.nb += 1;
        let due = self.planned_due(side, cls, t, 0.0, u01(b[0]));
        let o = Own {
            side,
            price,
            qty,
            hidden,
            rb,
            due,
            u: [u01(b[1]), u01(b[2]), u01(b[3])],
            birth: t,
            cls: cls as u8,
            e_rem: -libm::log(u01(b[0])),
            t_upd: t,
            mult: 1.0,
            at_best: false,
        };
        self.register(id, o);
    }

    fn new_order(id: OrderId, side: Side, price: Price, qty: Qty, tif: Tif, hidden: bool) -> Inbound {
        Inbound::New(NewOrder {
            id,
            owner: BACKGROUND_OWNER,
            side,
            ord_type: OrdType::Limit,
            price: Some(price),
            qty,
            display: None,
            tif,
            post_only: false,
            non_displayed: hidden,
            elo: false,
            stp: None,
        })
    }

    /// Same-side best displayed price if order `id` (at `price`, `disp` displayed) were gone.
    fn best_without(v: &BgView, side: Side, price: Price, disp: Qty) -> Option<Price> {
        v.book.levels_from_best(side).find(|(p, l)| l.disp > if **p == price { disp } else { 0 }).map(|(p, _)| *p)
    }

    fn cancel_order(&mut self, id: OrderId, cause: Cause, v: &BgView, ids: &mut IdAlloc, out: &mut Vec<Inbound>) {
        let Some(o) = self.unregister(id) else { return };
        let k = o.side.idx();
        let mut st = self.stats.borrow_mut();
        match cause {
            Cause::Planned => st.planned[k] += 1,
            Cause::Reactive => st.reactive[k] += 1,
        }
        let r = &self.p.replace;
        let t = self.tick(o.price);
        let loc = replace_loc(o.side, o.price, v.book.best_displayed(o.side), t);
        let prob = r.loc_prob.map_or(r.prob[k], |lp| lp[k][loc]);
        if o.hidden || o.u[0] >= prob {
            out.push(Inbound::Cancel { owner: BACKGROUND_OWNER, id });
            return;
        }
        // replace: Δ ticks more aggressive, not crossing the opposite displayed best
        let dmax = v.book.best_displayed(o.side.opposite()).map_or(i32::MAX, |opp| {
            (match o.side {
                Side::Buy => (opp - o.price) / t,
                Side::Sell => (o.price - opp) / t,
            }) as i32
                - 1
        });
        let lo = r.dprice_lo;
        let j1 = if dmax < lo { None } else { Some((dmax - lo).min(i32::MAX - 1) as usize) };
        let cum = self.dp_cum_loc.as_ref().map_or(&self.dp_cum, |c| &c[loc]);
        let j = j1.and_then(|j1| sample_range(cum, 0, j1, o.u[1]));
        let newp = j.map(|j| match o.side {
            Side::Buy => o.price + (lo + j as i32) as i64 * t,
            Side::Sell => o.price - (lo + j as i32) as i64 * t,
        });
        let Some(newp) = newp.filter(|p| *p > 0) else {
            st.trunc_empty += 1;
            out.push(Inbound::Cancel { owner: BACKGROUND_OWNER, id });
            return;
        };
        // same size with probability `same_size`; otherwise a different size, from the add sizes without the old one
        // (so the realised same-size share is the parameter, as the estimator measures it)
        let same = r.same_size[k];
        let qty = if o.u[2] < same || same >= 1.0 {
            o.qty
        } else {
            sample_excluding(&self.p.add_size, &self.add_size_cum, o.qty, (o.u[2] - same) / (1.0 - same))
        };
        st.replaces[k] += 1;
        drop(st);
        let new_id = ids.next_id();
        out.push(Inbound::Replace { owner: BACKGROUND_OWNER, id, new_id, price: newp, qty });
        // the new order's birth state, as the feed shows it: after the cancel leg
        let ob = Self::best_without(v, o.side, o.price, o.qty);
        let off = ob.map(|b| {
            (match o.side {
                Side::Buy => (b - newp) / t,
                Side::Sell => (newp - b) / t,
            }) as i32
        });
        let rb = match (o.side, ob) {
            (Side::Buy, Some(b)) => b.max(newp),
            (Side::Sell, Some(b)) => b.min(newp),
            (_, None) => newp,
        };
        let cls = self.p.cancel.class(off, true);
        self.born(new_id, o.side, newp, qty, false, rb, cls, v.now);
    }

    fn arrival(&mut self, i: usize, t: TsNs, v: &BgView, ids: &mut IdAlloc, out: &mut Vec<Inbound>, b: [u64; 4]) {
        let side = if i.is_multiple_of(2) { Side::Buy } else { Side::Sell };
        let k = side.idx();
        let opp = v.book.best_displayed(side.opposite());
        let own_disp = v.book.best_displayed(side);
        match i / 2 {
            0 => {
                // ADD
                let Some(ob) = own_disp.or(self.last_best[k]) else {
                    self.stats.borrow_mut().no_reference += 1;
                    return;
                };
                let tk = self.tick(ob);
                let lo = self.p.off_lo;
                let dmin = opp.map_or(lo, |o| {
                    let s = (match side {
                        Side::Buy => (o - ob) / tk,
                        Side::Sell => (ob - o) / tk,
                    }) as i32;
                    lo.max(1 - s)
                });
                // M2: the offset law of the current mark state (spread bin × own-queue bin) on a two-sided book
                let cum = match (&self.off_cond_cum, own_disp, opp) {
                    (Some(oc), Some(_), Some(o)) => {
                        let s = match side {
                            Side::Buy => (o - ob) / tk,
                            Side::Sell => (ob - o) / tk,
                        };
                        let qn = v.book.level(side, ob).map_or(0, |l| l.disp);
                        let z = spread_bin(Some(s), &self.p.spread_edges) * (self.p.queue_edges.len() + 1)
                            + self.p.queue_edges.partition_point(|e| *e <= qn);
                        &oc[k][z]
                    }
                    _ => &self.off_cum[k],
                };
                let n = cum.len();
                let Some(j) = sample_range(cum, (dmin - lo).max(0) as usize, n - 1, u01(b[1])) else {
                    self.stats.borrow_mut().trunc_empty += 1;
                    return;
                };
                let d = lo + j as i32;
                let price = match side {
                    Side::Buy => ob - d as i64 * tk,
                    Side::Sell => ob + d as i64 * tk,
                };
                if price <= 0 {
                    self.stats.borrow_mut().no_reference += 1;
                    return;
                }
                let qty = self.p.add_size.values[sample(&self.add_size_cum, u01(b[2]))];
                let rb = match (side, own_disp) {
                    (Side::Buy, Some(x)) => x.max(price),
                    (Side::Sell, Some(x)) => x.min(price),
                    (_, None) => price,
                };
                let off = own_disp.map(|_| d);
                let cls = self.p.cancel.class(off, false);
                let id = ids.next_id();
                out.push(Self::new_order(id, side, price, qty, Tif::Day, false));
                self.born(id, side, price, qty, false, rb, cls, t);
                self.stats.borrow_mut().adds[k] += 1;
            }
            1 => {
                // MKT: IOC limit k ticks through the opposite best
                let Some(o) = opp else {
                    self.stats.borrow_mut().no_reference += 1;
                    return;
                };
                let (qty, kk) = match (&self.p.mkt_templates, own_disp) {
                    (Some(mt), Some(od)) => {
                        // M2: a real group of the same mark state, scaled to the current opposite queue
                        let s = match side {
                            Side::Buy => (o - od) / self.tick(od),
                            Side::Sell => (od - o) / self.tick(od),
                        };
                        let qo = v.book.level(side.opposite(), o).map_or(0, |l| l.disp);
                        let z = spread_bin(Some(s), &self.p.spread_edges) * (self.p.queue_edges.len() + 1)
                            + self.p.queue_edges.partition_point(|e| *e <= qo);
                        let cell = &mt[k][z];
                        let tpl = cell[((u01(b[1]) * cell.len() as f64) as usize).min(cell.len() - 1)];
                        let (r, lev, hid) = (tpl[0], tpl[1] as i64, tpl[2] as u64);
                        let q = if lev == 0 { hid } else { (r * qo as f64).round() as u64 + hid };
                        (q.max(1), (lev - 1).max(0))
                    }
                    _ => (
                        self.p.mkt_size.values[sample(&self.mkt_size_cum, u01(b[1]))],
                        sample(&self.walk_cum, u01(b[2])) as i64,
                    ),
                };
                let tk = self.tick(o);
                let limit = match side {
                    Side::Buy => o + kk * tk,
                    Side::Sell => (o - kk * tk).max(tk),
                };
                out.push(Self::new_order(ids.next_id(), side, limit, qty, Tif::Ioc, false));
                self.stats.borrow_mut().mkts[k] += 1;
            }
            _ => {
                // HADD: j ticks inside the same-side best, not crossing
                let Some(ob) = own_disp else {
                    self.stats.borrow_mut().no_reference += 1;
                    return;
                };
                let tk = self.tick(ob);
                let jmax = opp.map_or(usize::MAX, |o| {
                    ((match side {
                        Side::Buy => (o - ob) / tk,
                        Side::Sell => (ob - o) / tk,
                    }) - 1)
                        .max(0) as usize
                });
                let Some(j) = sample_range(&self.hplace_cum, 0, jmax, u01(b[1])) else {
                    self.stats.borrow_mut().trunc_empty += 1;
                    return;
                };
                let price = match side {
                    Side::Buy => ob + j as i64 * tk,
                    Side::Sell => ob - j as i64 * tk,
                };
                let qty = self.p.hidden.size.values[sample(&self.hsize_cum, u01(b[2]))];
                let cls = self.p.cancel.class(Some(-(j as i32)), false);
                let id = ids.next_id();
                out.push(Self::new_order(id, side, price, qty, Tif::Day, true));
                self.born(id, side, price, qty, true, ob, cls, t);
                self.stats.borrow_mut().hadds[k] += 1;
            }
        }
    }

    /// Reactive cancel in drift bucket `bk` of `side`: an order chosen uniformly among the bucket's orders.
    fn reactive(&mut self, side: Side, bk: usize, v: &BgView, ids: &mut IdAlloc, out: &mut Vec<Inbound>, u: f64) {
        let k = side.idx();
        let n = self.dcount[k][bk];
        let Some(best) = self.dbest[k] else { return };
        if n == 0 {
            return;
        }
        let ed = &self.p.cancel.drift_edges;
        let dlo = if bk == 0 { None } else { Some(ed[bk - 1] as i64) };
        let dhi = if bk < ed.len() { Some(ed[bk] as i64 - 1) } else { None };
        let t = self.tick(best);
        // drift d ↔ reference best: bid rb = best − d·t, ask rb = best + d·t
        let (rlo, rhi) = match side {
            Side::Buy => (dhi.map_or(Price::MIN, |d| best - d * t), dlo.map_or(Price::MAX, |d| best - d * t)),
            Side::Sell => (dlo.map_or(Price::MIN, |d| best + d * t), dhi.map_or(Price::MAX, |d| best + d * t)),
        };
        let mut r = ((u * n as f64) as u64).min(n - 1);
        let mut pick = None;
        for (_, list) in self.by_ref[k].range(rlo..=rhi) {
            let m = list.len() as u64;
            if r < m {
                pick = Some(list[r as usize]);
                break;
            }
            r -= m;
        }
        match pick {
            Some(id) => self.cancel_order(id, Cause::Reactive, v, ids, out),
            None => self.stats.borrow_mut().noop_wakes += 1,
        }
    }

    /// Adopt the resting real orders of the population at the end of the warm start.
    fn adopt(&mut self, now: TsNs, v: &BgView) {
        self.adopted = true;
        let warm = std::mem::take(&mut self.warm);
        if self.p.hawkes.is_some() {
            // M3 keeps the feed mirror: parents are population events, which needs the book before each add
            self.vis_pop = warm.iter().map(|(id, w)| (*id, w.pop)).collect();
        } else {
            self.mirror = None;
        }
        self.refresh(v);
        let mut nodes: Vec<(OrderId, Side, Price, Qty)> = v
            .book
            .all_orders()
            .into_iter()
            .map(|i| v.book.node(i))
            .filter(|n| n.owner == BACKGROUND_OWNER && n.class.displayed() && n.disp > 0)
            .map(|n| (n.id, n.side, n.price, n.disp))
            .collect();
        nodes.sort_by_key(|x| x.0);
        let mut st = M1Stats::default();
        for (i, (id, side, price, qty)) in nodes.into_iter().enumerate() {
            let Some(w) = warm.get(&id) else {
                st.adopt_unknown += 1;
                continue;
            };
            if !w.pop {
                st.adopt_frozen += 1;
                continue;
            }
            let b = self.adopts.block(i as u64);
            let cls = self.p.cancel.class(w.off, w.repl);
            let age = (now - w.birth).max(0) as f64 * 1e-9;
            // conditional on survival to `age`: the remaining planned life from the hazard after `age`
            let due = self.planned_due(side, cls, now, age, u01(b[0]));
            let o = Own {
                side,
                price,
                qty,
                hidden: false,
                rb: w.rb,
                due,
                u: [u01(b[1]), u01(b[2]), u01(b[3])],
                birth: w.birth,
                cls: cls as u8,
                // memoryless in the cumulative hazard: given survival to `age`, H(A) − H(age) ~ Exp(1)
                e_rem: -libm::log(u01(b[0])),
                t_upd: now,
                mult: 1.0,
                at_best: false,
            };
            self.register(id, o);
            st.adopted += 1;
        }
        let mut s = self.stats.borrow_mut();
        s.adopted += st.adopted;
        s.adopt_frozen += st.adopt_frozen;
        s.adopt_unknown += st.adopt_unknown;
    }

    /// Warm phase: mirror the public feed and record births.
    fn warm_msg(&mut self, ts: TsNs, m: &MdMsg) {
        let Some(mirror) = self.mirror.as_mut() else { return };
        let mut del = None;
        match *m {
            MdMsg::Add { id, side, price, .. } => {
                let t = self.profile.tick_at(price.max(1));
                let own = mirror.best(side).map(|x| x.0);
                let opp = mirror.best(side.opposite()).map(|x| x.0);
                let off = own.map(|b| {
                    (match side {
                        Side::Buy => (b - price) / t,
                        Side::Sell => (price - b) / t,
                    }) as i32
                });
                let pop = opp.is_some_and(|o| {
                    let d = (o - price).abs() / t;
                    d >= 1 && d as usize <= self.p.max_dist
                });
                let repl = self.last_del == Some((ts, side));
                mirror.apply(m);
                let rb = mirror.best(side).map_or(price, |x| x.0);
                self.warm.insert(id, WarmRec { birth: ts, off, rb, pop, repl });
            }
            MdMsg::Delete { id, side, .. } | MdMsg::Reduce { id, side, .. } | MdMsg::Execute { id, side, .. } => {
                mirror.apply(m);
                if mirror.order(id).is_none() {
                    self.warm.remove(&id);
                    if !matches!(*m, MdMsg::Execute { .. }) {
                        del = Some((ts, side));
                    }
                }
            }
            _ => mirror.apply(m),
        }
        self.last_del = del;
    }

    fn count(&mut self, t: TsNs, n: u64) {
        let w = (t - self.p.season.from).div_euclid(60_000_000_000);
        if w != self.win {
            self.close_window();
            self.win = w;
            self.win_n = 0;
        }
        self.win_n += n;
    }

    fn close_window(&mut self) {
        if self.p.ref_rate.is_empty() || self.win == i64::MIN {
            return;
        }
        let j = self.p.season.bin(self.p.season.from + self.win * 60_000_000_000);
        let expect = self.p.ref_rate[j] * 60.0;
        if expect <= 0.0 {
            return;
        }
        let ratio = self.win_n as f64 / expect;
        let mut s = self.stats.borrow_mut();
        s.max_window_ratio = s.max_window_ratio.max(ratio);
        if ratio > 5.0 {
            s.runaway_windows += 1;
        }
    }

    /// M3: a public feed event of parent type `par` at time t draws its children (branching representation).
    fn spawn(&mut self, par: usize, t: TsNs) {
        let Some(h) = &self.p.hawkes else { return };
        let cum = &self.hk_cum[par];
        let a = *cum.last().unwrap_or(&0.0);
        let np = self.n_par;
        self.n_par += 1;
        self.stats.borrow_mut().parents += 1;
        if a <= 0.0 {
            return;
        }
        // Poisson(a) by inversion
        let u = u01(self.kids.block(np * 128)[0]);
        let (mut n, mut pk, mut cdf) = (0u64, libm::exp(-a), libm::exp(-a));
        while u > cdf && n < 126 {
            n += 1;
            pk *= a / n as f64;
            cdf += pk;
        }
        let nm = h.decays.len();
        for i in 0..n {
            let b = self.kids.block(np * 128 + 1 + i);
            let j = sample(cum, u01(b[0]));
            let (c, m) = (j / nm, j % nm);
            let delay = -libm::log(u01(b[1])) / h.decays[m];
            if let Some(tf) = after(t, delay) {
                self.kid_heap.push(Reverse((tf.max(t + 1), self.n_kid, c as u8)));
            }
            self.n_kid += 1;
        }
        self.stats.borrow_mut().children += n;
    }

    /// Background orders currently tracked (for tests and diagnostics).
    pub fn n_own(&self) -> usize {
        self.own.len()
    }
}

/// Hidden-only fills of one batch: time, Σ price × qty, Σ qty, displayed bid and ask before them.
type HiddenFills = (TsNs, i128, i128, Option<Price>, Option<Price>);

impl Background for M1 {
    fn next_wake(&mut self, now: TsNs, v: &BgView) -> Option<TsNs> {
        if !self.adopted {
            self.adopt(now, v);
        }
        if v.session == SessionState::Continuous {
            self.modulate(now, v);
        }
        let lam = self.total(now, v);
        let e = match self.e_rem {
            None => -libm::log(u01(self.arrivals.block(self.k)[0])),
            Some(e) => e - self.rate_last * (now - self.t_last) as f64 * 1e-9,
        }
        .max(0.0);
        self.e_rem = Some(e);
        self.t_last = now;
        self.rate_last = lam;
        self.due = if lam > 0.0 { after(now, e / lam) } else { None };
        if v.session != SessionState::Continuous {
            return None;
        }
        while let Some(Reverse((t, id))) = self.heap.peek() {
            if self.own.get(id).is_some_and(|o| o.due == Some(*t)) {
                break;
            }
            self.heap.pop();
        }
        let planned = self.heap.peek().map(|Reverse((t, _))| (*t).max(now));
        let kid = self.kid_heap.peek().map(|Reverse((t, _, _))| (*t).max(now));
        [self.due, planned, kid, self.p.season.next_edge(now)].into_iter().flatten().min()
    }

    fn wake(&mut self, t: TsNs, v: &BgView, ids: &mut IdAlloc, out: &mut Vec<Inbound>) {
        let lam = self.total(t, v);
        if let Some(Reverse((tp, id))) = self.heap.peek().copied() {
            if tp <= t {
                self.heap.pop();
                if self.own.get(&id).is_some_and(|o| o.due == Some(tp)) {
                    self.cancel_order(id, Cause::Planned, v, ids, out);
                    self.stats.borrow_mut().events += 1;
                    self.count(t, out.len() as u64 + matches!(out.last(), Some(Inbound::Replace { .. })) as u64);
                } else {
                    self.stats.borrow_mut().noop_wakes += 1;
                }
                return;
            }
        }
        if let Some(Reverse((tk, cid, c))) = self.kid_heap.peek().copied() {
            if tk <= t {
                self.kid_heap.pop();
                let b = self.kmarks.block(cid);
                self.stats.borrow_mut().children_fired += 1;
                let n0 = out.len();
                if v.session == SessionState::Continuous {
                    self.arrival(c as usize, t, v, ids, out, b);
                }
                let n = (out.len() - n0) as u64;
                self.count(t, n);
                return;
            }
        }
        if lam <= 0.0 || !self.due.is_some_and(|d| d <= t) {
            self.stats.borrow_mut().noop_wakes += 1;
            return;
        }
        let b = self.marks.block(self.k);
        self.k += 1;
        self.e_rem = None;
        self.stats.borrow_mut().events += 1;
        let mut x = u01(b[0]) * lam;
        let n0 = out.len();
        let mut done = false;
        for i in 0..6 {
            if x < self.w[i] {
                self.arrival(i, t, v, ids, out, b);
                done = true;
                break;
            }
            x -= self.w[i];
        }
        if !done {
            'outer: for k in 0..2 {
                for bk in 0..self.wr[k].len() {
                    if x < self.wr[k][bk] {
                        let side = if k == 0 { Side::Buy } else { Side::Sell };
                        self.reactive(side, bk, v, ids, out, u01(b[1]));
                        done = true;
                        break 'outer;
                    }
                    x -= self.wr[k][bk];
                }
            }
        }
        if !done {
            self.stats.borrow_mut().noop_wakes += 1;
        }
        let n = (out.len() - n0) as u64 + matches!(out.last(), Some(Inbound::Replace { .. })) as u64;
        self.count(t, n);
    }

    fn on_events(&mut self, evs: &[Envelope]) {
        if self.adopted && self.p.hawkes.is_some() {
            // M3 parents: the public feed events of this batch (one aggressor per batch). A batch that fills only
            // hidden interest is a market-order parent too, its side inferred from its average price against the
            // displayed quotes exactly as the observer does (AS-30); undecidable at the midpoint → no parent
            let mut mkt: Option<(TsNs, usize)> = None;
            let mut hid: Option<HiddenFills> = None;
            for e in evs {
                let Some(m) = mbo_of(&e.ev) else { continue };
                match m {
                    MdMsg::Add { id, side, price, .. } => {
                        // population: placed 1 … max_dist ticks from the opposite best before the add (as the observer)
                        let mirror = self.mirror.as_ref().expect("feed mirror");
                        let pop = mirror.best(side.opposite()).is_some_and(|(o, _)| {
                            let d = (o - price).abs() / self.profile.tick_at(price.max(1));
                            d >= 1 && d as usize <= self.p.max_dist
                        });
                        self.vis_pop.insert(id, pop);
                        if pop {
                            self.spawn(side.idx(), e.ts);
                        }
                    }
                    MdMsg::Delete { id, side, .. } => {
                        if self.vis_pop.remove(&id) == Some(true) {
                            self.spawn(2 + side.idx(), e.ts);
                        }
                    }
                    MdMsg::Execute { side, .. } if mkt.is_none() => mkt = Some((e.ts, 4 + side.opposite().idx())),
                    MdMsg::Trade { price, qty, hidden: true, .. } => {
                        let mirror = self.mirror.as_ref().expect("feed mirror");
                        let h = hid.get_or_insert((
                            e.ts,
                            0,
                            0,
                            mirror.best(Side::Buy).map(|x| x.0),
                            mirror.best(Side::Sell).map(|x| x.0),
                        ));
                        h.1 += price as i128 * qty as i128;
                        h.2 += qty as i128;
                    }
                    _ => {}
                }
                if let Some(mirror) = self.mirror.as_mut() {
                    mirror.apply(&m);
                    if let MdMsg::Execute { id, .. } | MdMsg::Reduce { id, .. } = m {
                        if mirror.order(id).is_none() {
                            self.vis_pop.remove(&id);
                        }
                    }
                }
            }
            if mkt.is_none() {
                if let Some((t, n, q, bid, ask)) = hid {
                    let (b, a) = (bid.map(|x| x as i128), ask.map(|x| x as i128));
                    let buy = match (b, a) {
                        _ if q == 0 => None,
                        (_, Some(a)) if n >= a * q => Some(true),
                        (Some(b), _) if n <= b * q => Some(false),
                        (Some(b), Some(a)) if 2 * n > (a + b) * q => Some(true),
                        (Some(b), Some(a)) if 2 * n < (a + b) * q => Some(false),
                        _ => None,
                    };
                    mkt = buy.map(|bu| (t, if bu { 4 } else { 5 }));
                }
            }
            if let Some((t, p)) = mkt {
                self.spawn(p, t);
            }
        }
        for e in evs {
            if !self.adopted {
                if let Some(m) = mbo_of(&e.ev) {
                    self.warm_msg(e.ts, &m);
                }
                continue;
            }
            if let Event::Fill { id, owner: BACKGROUND_OWNER, leaves, .. } = e.ev {
                if leaves == 0 {
                    self.unregister(id);
                } else if let Some(o) = self.own.get_mut(&id) {
                    o.qty = leaves;
                }
            }
        }
    }
}
