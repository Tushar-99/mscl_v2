//! M0: the Poisson baseline B-POI of the candidate ladder (`order_flow_models.md` §5), after Cont, Stoikov & Talreja
//! [cont2010stochastic] on the real tick grid.
//!
//! * **Limit adds:** Poisson with rate λ_s(i) at distance i = 1 … D ticks from the opposite best quote, per side s.
//!   A bid at distance i is placed at ask − i ticks, so it never crosses; i < spread places it inside the spread.
//! * **Cancellations:** every resting background order at distance i is cancelled at rate θ_s(i), whole, the order
//!   chosen uniformly at random within its level. Strategy orders are never cancelled by the background, and they do
//!   not count in the background's cancel intensity.
//! * **Market orders:** Poisson with rate μ_s per aggressor side; sizes drawn from the unconditional empirical
//!   distribution of executed aggressor-group sizes. A market order walks the book; any rest expires.
//! * **Sizes of adds:** the unconditional empirical distribution.
//! * **No** seasonality, state dependence (other than the per-order cancel rate), excitation, hidden flow or flow
//!   memory: those enter from M1 onward.
//!
//! **Exact simulation with common random numbers.** The total intensity Λ(t) = Σλ + Σμ + Σ_i θ_s(i) N_s(i) is
//! piecewise constant between book changes. Event k fires when the integrated intensity since event k − 1 reaches
//! E_k ~ Exp(1) (a time change). E_k comes from block k of the arrivals stream and the event's marks from block k of
//! the marks stream, so the k-th background event uses the same random numbers with or without a strategy; only the
//! state-dependent mapping of those numbers differs (as in `testkit::PoissonNoise`). After every engine batch the
//! remaining budget is rescaled to the new intensity, which is exact for a memoryless process.
//!
//! **Reference prices.** If the opposite side is empty, distances are measured from its last known best.

use mscl_book::Book;
use mscl_core::*;
use mscl_kernel::rng::{u01, Stream};
use mscl_kernel::{Background, BgView, IdAlloc};
use rustc_hash::{FxHashMap, FxHashSet};
use serde::{Deserialize, Serialize};
use std::cell::RefCell;
use std::rc::Rc;

/// The time `s` seconds after `t`, rounded up to the next nanosecond; None when it is not representable (beyond
/// ≈ 292 years, or not finite): the event never happens. A plain `t + ceil(s·1e9) as TsNs` saturates the cast and
/// wraps the sum to a negative time, which fires the event at once (found in increment 3 with the near-zero
/// planned hazards of old deep orders under M2).
pub fn after(t: TsNs, s: f64) -> Option<TsNs> {
    let ns = libm::ceil(s * 1e9);
    (ns >= 0.0 && ns < (TsNs::MAX - t) as f64).then(|| t + ns as TsNs)
}

/// A discrete distribution on positive integers.
#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
pub struct Pmf {
    pub values: Vec<u64>,
    pub probs: Vec<f64>,
}

impl Pmf {
    pub fn validate(&self) -> Result<(), String> {
        if self.values.is_empty() || self.values.len() != self.probs.len() {
            return Err("pmf: values and probs must be non-empty and of equal length".into());
        }
        if self.values.contains(&0) || self.probs.iter().any(|p| !(p.is_finite() && *p >= 0.0)) {
            return Err("pmf: values must be positive and probabilities finite and non-negative".into());
        }
        let s: f64 = self.probs.iter().sum();
        if (s - 1.0).abs() > 1e-6 {
            return Err(format!("pmf: probabilities sum to {s}"));
        }
        Ok(())
    }
    pub(crate) fn cumulative(&self) -> Vec<f64> {
        let mut c = 0.0;
        self.probs
            .iter()
            .map(|p| {
                c += p;
                c
            })
            .collect()
    }
}

/// M0 parameters. Side index 0 = bid (buy), 1 = ask (sell); per-distance vectors have index 0 unused.
#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
pub struct M0Params {
    /// Provenance (fit data, code identity) written by the estimator.
    #[serde(default)]
    pub provenance: serde_json::Value,
    pub add_rate: [Vec<f64>; 2],
    pub cancel_rate: [Vec<f64>; 2],
    /// Market-order rate by aggressor side: [buy, sell].
    pub mkt_rate: [f64; 2],
    pub add_size: Pmf,
    pub mkt_size: Pmf,
}

impl M0Params {
    pub fn max_dist(&self) -> usize {
        self.add_rate[0].len().saturating_sub(1)
    }
    pub fn validate(&self) -> Result<(), String> {
        let d = self.max_dist();
        if d == 0 {
            return Err("m0: add_rate needs distances 1..D".into());
        }
        for s in 0..2 {
            for v in [&self.add_rate[s], &self.cancel_rate[s]] {
                if v.len() != d + 1 {
                    return Err("m0: every per-distance vector must have length D + 1".into());
                }
                if v.iter().any(|x| !(x.is_finite() && *x >= 0.0)) {
                    return Err("m0: rates must be finite and non-negative".into());
                }
            }
        }
        if self.mkt_rate.iter().any(|x| !(x.is_finite() && *x >= 0.0)) {
            return Err("m0: market-order rates must be finite and non-negative".into());
        }
        self.add_size.validate()?;
        self.mkt_size.validate()
    }
}

#[derive(Clone, Debug, Default, Serialize, PartialEq)]
pub struct M0Stats {
    pub events: u64,
    pub adds: [u64; 2],
    pub cancels: [u64; 2],
    pub mkts: [u64; 2],
    /// Adds not placed because no reference price was ever seen on the opposite side.
    pub no_reference: u64,
    /// Events while the session was not continuous are not generated (Λ = 0); wake-ups with nothing to do.
    pub empty_wakes: u64,
}

pub struct M0 {
    p: M0Params,
    add_cum: Vec<f64>,
    mkt_cum: Vec<f64>,
    add_total: [f64; 2],
    arrivals: Stream,
    marks: Stream,
    k: u64,
    e_rem: Option<f64>,
    t_last: TsNs,
    rate_last: f64,
    last_best: [Option<Price>; 2],
    /// Strategy orders resting displayed: id → (side, price), and counts per level.
    foreign: FxHashMap<OrderId, (Side, Price)>,
    foreign_at: FxHashMap<(Side, Price), u32>,
    foreign_pending: FxHashSet<OrderId>,
    scratch: Vec<(Side, Price, f64)>,
    pub stats: Rc<RefCell<M0Stats>>,
}

pub(crate) fn sample(cum: &[f64], u: f64) -> usize {
    let x = u * cum[cum.len() - 1];
    cum.partition_point(|c| *c <= x).min(cum.len() - 1)
}

impl M0 {
    /// Replace the random streams (same roles as in `new`) before the first wake: a generator warmed once and
    /// reseeded equals one built with these streams and warmed the same way (fork drivers; `M1::reseed`).
    pub fn reseed(&mut self, arrivals: Stream, marks: Stream) {
        assert!(self.k == 0, "reseed before the first wake");
        (self.arrivals, self.marks) = (arrivals, marks);
    }

    pub fn new(p: M0Params, arrivals: Stream, marks: Stream) -> Result<Self, String> {
        p.validate()?;
        let add_total = [p.add_rate[0].iter().sum(), p.add_rate[1].iter().sum()];
        Ok(M0 {
            add_cum: p.add_size.cumulative(),
            mkt_cum: p.mkt_size.cumulative(),
            add_total,
            p,
            arrivals,
            marks,
            k: 0,
            e_rem: None,
            t_last: 0,
            rate_last: 0.0,
            last_best: [None, None],
            foreign: FxHashMap::default(),
            foreign_at: FxHashMap::default(),
            foreign_pending: FxHashSet::default(),
            scratch: Vec::new(),
            stats: Rc::new(RefCell::new(M0Stats::default())),
        })
    }

    fn n_background(&self, book: &Book, side: Side, price: Price) -> u32 {
        let Some(l) = book.level(side, price) else { return 0 };
        let n = l.classes[PriorityClass::EloDisplayed.idx()].len + l.classes[PriorityClass::Displayed.idx()].len;
        n.saturating_sub(self.foreign_at.get(&(side, price)).copied().unwrap_or(0))
    }

    /// Cancel intensities per level (side, price, θ·N) into `scratch`; returns their sum.
    fn cancel_weights(&mut self, v: &BgView) -> f64 {
        let mut out = std::mem::take(&mut self.scratch);
        out.clear();
        let d = self.p.max_dist();
        let mut total = 0.0;
        for side in [Side::Buy, Side::Sell] {
            let Some(opp) = self.last_best[side.opposite().idx()] else { continue };
            let t = v.profile.tick_at(opp);
            for (p, _) in v.book.levels_from_best(side) {
                let i = ((opp - *p).abs() / t) as usize;
                if i > d {
                    break;
                }
                if i == 0 {
                    continue;
                }
                let n = self.n_background(v.book, side, *p);
                let w = self.p.cancel_rate[side.idx()][i] * n as f64;
                if w > 0.0 {
                    out.push((side, *p, w));
                    total += w;
                }
            }
        }
        self.scratch = out;
        total
    }

    fn refresh_refs(&mut self, v: &BgView) {
        for side in [Side::Buy, Side::Sell] {
            if let Some(p) = v.book.best_displayed(side) {
                self.last_best[side.idx()] = Some(p);
            }
        }
    }

    fn total(&mut self, v: &BgView) -> f64 {
        if v.session != SessionState::Continuous {
            return 0.0;
        }
        self.refresh_refs(v);
        self.add_total[0] + self.add_total[1] + self.p.mkt_rate[0] + self.p.mkt_rate[1] + self.cancel_weights(v)
    }

    fn new_order(id: OrderId, side: Side, ord_type: OrdType, price: Option<Price>, qty: Qty, tif: Tif) -> Inbound {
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
    }
}

impl Background for M0 {
    fn next_wake(&mut self, now: TsNs, v: &BgView) -> Option<TsNs> {
        let lam = self.total(v);
        let e = match self.e_rem {
            None => -libm::log(u01(self.arrivals.block(self.k)[0])),
            Some(e) => e - self.rate_last * (now - self.t_last) as f64 * 1e-9,
        }
        .max(0.0);
        self.e_rem = Some(e);
        self.t_last = now;
        self.rate_last = lam;
        if lam <= 0.0 {
            return None;
        }
        after(now, e / lam)
    }

    fn wake(&mut self, t: TsNs, v: &BgView, ids: &mut IdAlloc, out: &mut Vec<Inbound>) {
        let lam = self.total(v);
        let b = self.marks.block(self.k);
        self.k += 1;
        self.e_rem = None;
        self.t_last = t;
        let mut st = self.stats.borrow_mut();
        st.events += 1;
        if lam <= 0.0 {
            st.empty_wakes += 1;
            return;
        }
        let mut x = u01(b[0]) * lam;
        // limit adds, bid then ask, by distance
        for side in [Side::Buy, Side::Sell] {
            if x < self.add_total[side.idx()] {
                let rates = &self.p.add_rate[side.idx()];
                let mut i = 1;
                while i + 1 < rates.len() && x >= rates[i] {
                    x -= rates[i];
                    i += 1;
                }
                let Some(opp) = self.last_best[side.opposite().idx()] else {
                    st.no_reference += 1;
                    return;
                };
                let tick = v.profile.tick_at(opp);
                let price = match side {
                    Side::Buy => opp - i as i64 * tick,
                    Side::Sell => opp + i as i64 * tick,
                };
                if price <= 0 {
                    st.no_reference += 1;
                    return;
                }
                let qty = self.p.add_size.values[sample(&self.add_cum, u01(b[1]))];
                st.adds[side.idx()] += 1;
                out.push(Self::new_order(ids.next_id(), side, OrdType::Limit, Some(price), qty, Tif::Day));
                return;
            }
            x -= self.add_total[side.idx()];
        }
        // market orders, buy then sell
        for side in [Side::Buy, Side::Sell] {
            if x < self.p.mkt_rate[side.idx()] {
                let qty = self.p.mkt_size.values[sample(&self.mkt_cum, u01(b[1]))];
                st.mkts[side.idx()] += 1;
                out.push(Self::new_order(ids.next_id(), side, OrdType::Market, None, qty, Tif::Ioc));
                return;
            }
            x -= self.p.mkt_rate[side.idx()];
        }
        // cancellation: a level by its weight, then an order uniformly among the background orders there
        let n = self.scratch.len();
        let mut j = 0;
        while j + 1 < n && x >= self.scratch[j].2 {
            x -= self.scratch[j].2;
            j += 1;
        }
        let Some(&(side, price, _)) = self.scratch.get(j) else {
            st.empty_wakes += 1;
            return;
        };
        let mut cand: Vec<OrderId> = Vec::new();
        for class in [PriorityClass::EloDisplayed, PriorityClass::Displayed] {
            for idx in v.book.queue(side, price, class) {
                let node = v.book.node(idx);
                if node.owner == BACKGROUND_OWNER {
                    cand.push(node.id);
                }
            }
        }
        if cand.is_empty() {
            st.empty_wakes += 1;
            return;
        }
        let id = cand[((u01(b[2]) * cand.len() as f64) as usize).min(cand.len() - 1)];
        st.cancels[side.idx()] += 1;
        out.push(Inbound::Cancel { owner: BACKGROUND_OWNER, id });
    }

    fn on_events(&mut self, evs: &[Envelope]) {
        for e in evs {
            match e.ev {
                Event::Ack { id, owner } if owner != BACKGROUND_OWNER => {
                    self.foreign_pending.insert(id);
                }
                Event::MdAdd { id, side, price, .. } if self.foreign_pending.remove(&id) => {
                    self.foreign.insert(id, (side, price));
                    *self.foreign_at.entry((side, price)).or_default() += 1;
                }
                Event::ReplaceAck { id, new_id, owner } if owner != BACKGROUND_OWNER => {
                    self.drop_foreign(id);
                    self.foreign_pending.insert(new_id);
                }
                Event::Fill { id, owner, leaves: 0, .. }
                | Event::CancelAck { id, owner, .. }
                | Event::Expired { id, owner, .. }
                    if owner != BACKGROUND_OWNER =>
                {
                    self.drop_foreign(id);
                }
                _ => {}
            }
        }
        // orders acknowledged without resting (fully filled or expired) never get an MdAdd
        if !self.foreign_pending.is_empty() {
            for e in evs {
                if let Event::Fill { id, leaves: 0, .. } | Event::Expired { id, .. } = e.ev {
                    self.foreign_pending.remove(&id);
                }
            }
        }
    }
}

impl M0 {
    fn drop_foreign(&mut self, id: OrderId) {
        self.foreign_pending.remove(&id);
        if let Some(k) = self.foreign.remove(&id) {
            if let Some(c) = self.foreign_at.get_mut(&k) {
                *c -= 1;
                if *c == 0 {
                    self.foreign_at.remove(&k);
                }
            }
        }
    }
}
