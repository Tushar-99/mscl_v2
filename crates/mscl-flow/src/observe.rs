//! Flow observer: **one** implementation that turns an engine event stream into the tables that the estimators
//! (`parameter_estimation.md`) and the benchmark metrics (`benchmark_metrics.md`) read. A real day replayed through
//! the engine and a simulated run produce the same kind of stream, so real and simulated statistics come from
//! identical code (shared conventions of `benchmark_metrics.md`).
//!
//! **Public events only.** The observer reads the MBO feed (`MdAdd`, `MdExecute`, `MdReduce`, `MdDelete`,
//! `MdHiddenTrade`, `MdSession`) and nothing private: no owners, no order types, no inbound messages. Everything it
//! reports is therefore observable in real data. Two consequences, applied identically to both kinds of stream:
//! * **Hidden-trade side is ignored.** Nasdaq ITCH fills the side of non-cross `P` messages with `B` whatever the
//!   resting side (all 7,178 on AAPL 30 Dec 2019), while the engine reports the resting side. The observer never
//!   reads that field; the aggressor side of a hidden-only execution group is inferred from its price against the
//!   quotes before the group (AS-30).
//! * **Replaces are a delete immediately followed by an add on the same side at the same nanosecond.** That is how an
//!   ITCH `U` reaches the feed, and how the engine publishes a replace. A real delete followed by an unrelated add in
//!   the same nanosecond counts as a replace too; behaviourally it is one (`order_flow_models.md` §2.1 models
//!   replaces as exactly this pair).
//!
//! **Rows** (`FlowRow`): one per book-changing feed event, with executions grouped:
//! * `ADD`: a displayed order came to rest;
//! * `CANCEL`: a whole order was removed (delete, or a reduce of everything left);
//! * `PCANCEL`: a partial cancel;
//! * `MKT`: one aggressor group: consecutive executions at the same nanosecond whose visible executions share the
//!   resting side (hidden executions join any group at the same nanosecond), as in pipeline step 3;
//! * `SESSION`: a session change.
//!
//! Every row carries the book state **before** it. Because every book change is a row, the state before row k+1 is
//! the state after row k, and the state in force over [t_k, t_{k+1}) is known exactly: occupation times
//! (`mathematical_models.md` eq. 6) follow from the table without approximation.
//!
//! **Orders** (`OrderRow`): one per visible order with its birth state and how its life ended (cancel, full
//! execution, replace, or censored at the end of the stream).
//!
//! **Grid** (`GridRow`): the book on a clock-time grid (100 ms by default) for the time-weighted book-state metrics
//! (M-BS); the sample at g is the book after every event with time ≤ g.
//!
//! **Exposure**: exact time integrals, inside a window, of the number of orders, displayed volume and level presence
//! at each distance (ticks) from the opposite best quote. These are the denominators of per-order cancel rates
//! (Cont–Stoikov–Talreja M0, `order_flow_models.md` §5).

use mscl_core::*;
use mscl_md::{mbo_of, MdMsg, PublicBook};
use mscl_profile::Profile;
use rustc_hash::FxHashMap;
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;

pub const ADD: u8 = 1;
pub const CANCEL: u8 = 2;
pub const PCANCEL: u8 = 3;
pub const MKT: u8 = 4;
pub const SESSION: u8 = 5;

pub const END_CENSORED: u8 = 0;
pub const END_CANCEL: u8 = 1;
pub const END_EXEC: u8 = 2;
pub const END_REPLACE: u8 = 3;

/// Number of levels in the grid's book-shape columns (d = 0 … SHAPE − 1 ticks from the best).
pub const SHAPE: usize = 20;

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
pub struct ObsConfig {
    /// Clock-time grid for book samples.
    pub grid_from: TsNs,
    pub grid_to: TsNs,
    pub grid_step: TsNs,
    /// Window of the exposure integrals.
    pub acc_from: TsNs,
    pub acc_to: TsNs,
    /// "Near" depth: displayed volume within this many ticks of the best (d = 0 … near_ticks − 1).
    pub near_ticks: i64,
    /// Exposure distances 1 … max_dist ticks from the opposite best.
    pub max_dist: usize,
}

pub const T_0930: TsNs = 34_200_000_000_000;
pub const T_0945: TsNs = 35_100_000_000_000;
pub const T_1545: TsNs = 56_700_000_000_000;
pub const T_1600: TsNs = 57_600_000_000_000;

impl Default for ObsConfig {
    fn default() -> Self {
        ObsConfig {
            grid_from: T_0930,
            grid_to: T_1600,
            grid_step: 100_000_000,
            acc_from: T_0945,
            acc_to: T_1545,
            near_ticks: 5,
            max_dist: 200,
        }
    }
}

/// Book state before an event.
#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub struct State {
    pub bid: Option<Price>,
    pub ask: Option<Price>,
    pub qb: Qty,
    pub qa: Qty,
    /// Displayed volume within `near_ticks` of the best, each side.
    pub db: Qty,
    pub da: Qty,
    /// Direction (+1 / −1) and time of the last mid-price change (0 / None before the first).
    pub mid_dir: i8,
    pub mid_ts: Option<TsNs>,
}

#[derive(Clone, Debug, Default, PartialEq)]
pub struct FlowRow {
    pub ts: TsNs,
    /// Feed sequence number (engine event seq) of the first message of the row.
    pub seq: Seq,
    pub kind: u8,
    /// +1 buy, −1 sell; for MKT the aggressor side, 0 when it cannot be inferred.
    pub side: i8,
    /// ADD / CANCEL / PCANCEL: the order's price; MKT: the last execution price.
    pub price: Price,
    /// ADD: size; CANCEL / PCANCEL: size removed; MKT: executed size (visible + hidden).
    pub qty: Qty,
    /// Leg of a replace (the CANCEL and the ADD of the pair are both flagged).
    pub repl: bool,
    /// ADD that immediately follows an execution group at the same nanosecond on the aggressor side (the resting
    /// remainder of a marketable limit order, as it appears in the feed).
    pub after_trade: bool,
    /// Ticks from the same-side best before the event: ADD > 0 behind the best, 0 joining it, < 0 inside the spread;
    /// CANCEL / PCANCEL ≥ 0. None when that side was empty.
    pub off: Option<i32>,
    /// Ticks from the opposite best before the event (≥ 1 for orders that rest). None when that side was empty.
    pub dopp: Option<i32>,
    /// CANCEL / PCANCEL: displayed volume and orders ahead in the queue, level volume and orders (incl. the order).
    pub ahead: Option<Qty>,
    pub n_ahead: Option<u32>,
    pub level: Option<Qty>,
    pub n_level: Option<u32>,
    /// CANCEL / PCANCEL: age of the order (None if it was born before the observer started).
    pub age: Option<TsNs>,
    /// MKT: executions, visible and hidden volume, distinct visible price levels consumed.
    pub n_exec: u32,
    pub vis_qty: Qty,
    pub hid_qty: Qty,
    pub levels: u32,
    /// ADD: the new order belongs to the population P (see `Exposure`); CANCEL / PCANCEL: the cancelled order does.
    pub pop: bool,
    /// CANCEL / PCANCEL: the order's drift (see `OrderRow::drift_end`) before the event; None if unknown.
    pub drift: Option<i32>,
    pub st: State,
}

#[derive(Clone, Debug, Default, PartialEq)]
pub struct OrderRow {
    /// None for orders already resting when the observer started.
    pub birth: Option<TsNs>,
    pub end_ts: TsNs,
    pub end: u8,
    pub side: i8,
    pub price: Price,
    pub qty: Qty,
    pub exec_qty: Qty,
    pub red_qty: Qty,
    pub off: Option<i32>,
    pub dopp: Option<i32>,
    /// Spread in ticks and same-side best displayed volume at birth.
    pub spread: Option<i32>,
    pub q_same: Qty,
    pub repl_born: bool,
    pub after_trade: bool,
    /// Population P: birth seen and placed 1 … `max_dist` ticks from the opposite best.
    pub pop: bool,
    /// Same-side best displayed price just after the order came to rest (its own price if it set a new best).
    pub ref_best: Option<Price>,
    /// Drift at the end of the life (before the ending event): ticks the same-side best has moved away from the order
    /// since birth, `best − ref_best` for a bid and `ref_best − best` for an ask (> 0: the order was left behind; < 0:
    /// the best came toward it).
    pub drift_end: Option<i32>,
}

#[derive(Clone, Debug, PartialEq)]
pub struct GridRow {
    pub ts: TsNs,
    pub bid: Option<Price>,
    pub ask: Option<Price>,
    /// Displayed volume at d = 0 … SHAPE − 1 ticks from each best (d = 0 is the best).
    pub vb: [Qty; SHAPE],
    pub va: [Qty; SHAPE],
}

/// Exact time integrals inside the exposure window (seconds). Index i of the per-distance arrays is the distance in
/// ticks from the opposite best (index 0 unused); [0] = bid side, [1] = ask side.
#[derive(Clone, Debug, Default, Serialize, Deserialize, PartialEq)]
pub struct Exposure {
    pub secs: f64,
    pub secs_two_sided: f64,
    pub secs_bid_empty: f64,
    pub secs_ask_empty: f64,
    pub orders: [Vec<f64>; 2],
    pub qty: [Vec<f64>; 2],
    pub present: [Vec<f64>; 2],
    /// Seconds with the spread at s ticks (index s, last bucket = s ≥ len − 1).
    pub spread: Vec<f64>,
    /// **Population P** (orders whose birth was seen, placed 1 … `max_dist` ticks from the opposite best): the risk set
    /// of the cancellation models (`calib/m1.py`). Order-seconds of P by current distance from the opposite best:
    /// index 1 … max_dist, index max_dist + 1 = beyond; `pop_noref` while the opposite side is empty.
    #[serde(default)]
    pub pop_orders: [Vec<f64>; 2],
    #[serde(default)]
    pub pop_noref: [f64; 2],
    /// Order-seconds of P by drift (`OrderRow::drift_end`), index drift + DRIFT_MAX, clipped to ±DRIFT_MAX.
    #[serde(default)]
    pub pop_drift: [Vec<f64>; 2],
    /// Order-seconds of P **at the same-side best**, by queue third (rank among the level's visible orders r of n:
    /// third = ⌊3r/n⌋, 0 = front) × level-size grid bin (`qgrid_bin`), index third · QGRID.len() + bin (Stage 7
    /// increment 3, queue-reactive cancellation).
    #[serde(default)]
    pub pop_best: [Vec<f64>; 2],
    /// Order-seconds of P at the same-side best by birth class × age bin × z, z = (queue third · N_IMB + imbalance bin
    /// (`imb_bin`)) · N_SIZE + own L1 size bin (`size_bin`), index (class · AGE_EDGES_NS.len() + age bin) · N_Z + z:
    /// the joint exposure of the proportional-hazards modulation of cancellation at the best (Stage 7 increment 3).
    #[serde(default)]
    pub pop_best_age: [Vec<f64>; 2],
    /// The part of `pop_best_age` during which the order is **alone** at the same-side best (the level holds one
    /// visible order), same index (Stage 7 increment 6: is the cancellation of lone best orders mispredicted?).
    #[serde(default)]
    pub pop_best_lone: [Vec<f64>; 2],
    /// Seconds with a non-empty side by level-age bin (`la_bin` of the time since the side's best price last
    /// changed), and visible-order-seconds at that best (Stage 7 increment 7, M4).
    #[serde(default)]
    pub la_secs: [Vec<f64>; 2],
    #[serde(default)]
    pub la_osecs: [Vec<f64>; 2],
    /// Order-seconds of P **behind** the same-side best by birth class × age bin × distance bin (`dist_bin` of the
    /// ticks behind the best), index (class · AGE_EDGES_NS.len() + age bin) · N_DIST + bin: the joint exposure of the
    /// distance covariate of cancellation away from the best (Stage 7 increment 3).
    #[serde(default)]
    pub pop_away_age: [Vec<f64>; 2],
}

/// Fixed grids shared with the cancellation estimator (`python/mscl_v2/calib/m1.py`): age-bin edges (ns: 0, then
/// 10^(k/4) s for k = −24 … 18, rounded), birth-offset buckets (× born from a replace), imbalance bins.
pub const AGE_EDGES_NS: [i64; 44] = [
    0,
    1000,
    1778,
    3162,
    5623,
    10000,
    17783,
    31623,
    56234,
    100000,
    177828,
    316228,
    562341,
    1000000,
    1778279,
    3162278,
    5623413,
    10000000,
    17782794,
    31622777,
    56234133,
    100000000,
    177827941,
    316227766,
    562341325,
    1000000000,
    1778279410,
    3162277660,
    5623413252,
    10000000000,
    17782794100,
    31622776602,
    56234132519,
    100000000000,
    177827941004,
    316227766017,
    562341325190,
    1000000000000,
    1778279410039,
    3162277660168,
    5623413251903,
    10000000000000,
    17782794100389,
    31622776601684,
];
pub const BIRTH_EDGES: [i32; 5] = [0, 1, 2, 5, 20];
pub const N_CLASS: usize = 2 * (BIRTH_EDGES.len() + 1);
pub const N_IMB: usize = 5;
/// Own-side L1 size bins (displayed shares) of the at-best cancellation covariate: edges 125 · 2^k, k = 0 … 6
/// (queue-reactive state, [huang2015simulating]; the real per-share cancel rate at the best is U-shaped in it).
pub const SIZE_EDGES: [Qty; 7] = [125, 250, 500, 1000, 2000, 4000, 8000];
pub const N_SIZE: usize = SIZE_EDGES.len() + 1;
/// Position × imbalance cells (queue third · N_IMB + imbalance bin): the at-best covariate of the first M2.
pub const N_ZP: usize = 3 * N_IMB;
/// Full at-best covariate z = (queue third · N_IMB + imbalance bin) · N_SIZE + size bin.
pub const N_Z: usize = N_ZP * N_SIZE;

/// Level-age bins (ns): the time since the side's best price last changed; bin j = [e_{j−1}, e_j), the last open:
/// < 1 ms, 1–10 ms, 10–100 ms, 0.1–0.3 s, 0.3–1 s, 1–3 s, 3–10 s, ≥ 10 s (Stage 7 increment 7, M4).
pub const LA_EDGES_NS: [TsNs; 7] =
    [1_000_000, 10_000_000, 100_000_000, 300_000_000, 1_000_000_000, 3_000_000_000, 10_000_000_000];
pub const N_LA: usize = LA_EDGES_NS.len() + 1;

/// Level-age bin of an age `a` (ns).
#[inline]
pub fn la_bin(a: TsNs) -> usize {
    LA_EDGES_NS.partition_point(|e| *e <= a)
}

/// Distance bins behind the same-side best (ticks ≥ 1): 1, 2, 3–4, 5–9, 10–19, 20–49, ≥ 50.
pub const DIST_EDGES: [i32; 6] = [2, 3, 5, 10, 20, 50];
pub const N_DIST: usize = DIST_EDGES.len() + 1;

/// Distance bin of an order `d` ≥ 1 ticks behind its side's best.
#[inline]
pub fn dist_bin(d: i32) -> usize {
    DIST_EDGES.partition_point(|e| *e <= d)
}

/// Size bin of the own side's L1 displayed size.
#[inline]
pub fn size_bin(q: Qty) -> usize {
    SIZE_EDGES.partition_point(|e| *e <= q)
}

/// Birth class: offset bucket at birth (side empty → −1) + 6 × born from a replace.
pub fn birth_class(off: Option<i32>, repl_born: bool) -> usize {
    BIRTH_EDGES.partition_point(|e| *e <= off.unwrap_or(-1)) + if repl_born { BIRTH_EDGES.len() + 1 } else { 0 }
}

/// Imbalance bin of the own side's L1 queue against the opposite one, (o − p)/(o + p) cut at −3/5, −1/5, 1/5, 3/5
/// (exact integer arithmetic: 0 = own side thin … 4 = own side heavy).
pub fn imb_bin(own: Qty, opp: Qty) -> usize {
    let (o, p) = (own as i128, opp as i128);
    let (d, s) = (5 * (o - p), o + p);
    [-3i128, -1, 1, 3].iter().filter(|k| d >= *k * s).count()
}

/// Drift exposures are kept for −DRIFT_MAX … DRIFT_MAX ticks (clipped).
pub const DRIFT_MAX: i32 = 20;

/// Level-size grid (shares): ⌈10^(k/8)⌉, k = 0 … 56, duplicates dropped. Stock-specific size bins are unions of grid
/// bins, so exposures on the grid aggregate exactly.
pub const QGRID: [u64; 56] = [
    1, 2, 3, 4, 5, 6, 8, 10, 14, 18, 24, 32, 43, 57, 75, 100, 134, 178, 238, 317, 422, 563, 750, 1000, 1334, 1779,
    2372, 3163, 4217, 5624, 7499, 10000, 13336, 17783, 23714, 31623, 42170, 56235, 74990, 100000, 133353, 177828,
    237138, 316228, 421697, 562342, 749895, 1000000, 1333522, 1778280, 2371374, 3162278, 4216966, 5623414, 7498943,
    10000000,
];

/// Grid bin of a level size (number of grid edges ≤ q, minus one; 0 for q < 1).
#[inline]
pub fn qgrid_bin(q: Qty) -> usize {
    QGRID.partition_point(|e| *e <= q).saturating_sub(1)
}

/// Queue third of rank r (0 = first) among n orders.
#[inline]
pub fn queue_third(r: u32, n: u32) -> usize {
    ((3 * r as u64) / n.max(1) as u64).min(2) as usize
}

#[derive(Clone, Debug, Default, Serialize, Deserialize, PartialEq)]
pub struct ObsCounts {
    pub rows: [u64; 6],
    pub orders: u64,
    pub grid: u64,
    pub replaces: u64,
    pub hidden_only_groups: u64,
    pub unknown_side_groups: u64,
    /// Feed messages inconsistent with the observer's book. Must stay 0.
    pub anomalies: u64,
}

/// Where rows go (`VecSink` for tests and small runs, `tables::ArrowSink` for files).
pub trait ObsSink {
    fn flow(&mut self, r: &FlowRow);
    fn order(&mut self, r: &OrderRow);
    fn grid(&mut self, r: &GridRow);
}

#[derive(Default)]
pub struct VecSink {
    pub flow: Vec<FlowRow>,
    pub orders: Vec<OrderRow>,
    pub grid: Vec<GridRow>,
}

impl ObsSink for VecSink {
    fn flow(&mut self, r: &FlowRow) {
        self.flow.push(r.clone());
    }
    fn order(&mut self, r: &OrderRow) {
        self.orders.push(r.clone());
    }
    fn grid(&mut self, r: &GridRow) {
        self.grid.push(r.clone());
    }
}

struct Live {
    birth: Option<TsNs>,
    born_seq: Seq,
    side: Side,
    price: Price,
    qty: Qty,
    exec: Qty,
    red: Qty,
    off: Option<i32>,
    dopp: Option<i32>,
    spread: Option<i32>,
    q_same: Qty,
    repl_born: bool,
    after_trade: bool,
    pop: bool,
    ref_best: Option<Price>,
    drift_end: Option<i32>,
}

struct Group {
    row: FlowRow,
    rest: Option<Side>,
    last_vis_price: Option<Price>,
    /// Σ price × qty of the hidden executions (hidden-only groups: side inference by their average price).
    hid_notional: i128,
}

fn sgn(s: Side) -> i8 {
    match s {
        Side::Buy => 1,
        Side::Sell => -1,
    }
}

pub struct FlowObserver<S: ObsSink> {
    pub cfg: ObsConfig,
    pub sink: S,
    pub counts: ObsCounts,
    pub exposure: Exposure,
    profile: Profile,
    book: PublicBook,
    live: FxHashMap<OrderId, Live>,
    pend_del: Option<(FlowRow, Live)>,
    group: Option<Group>,
    /// The group that closed on the previous message: (ts, aggressor side).
    just_closed: Option<(TsNs, i8)>,
    next_add_repl: bool,
    last_ts: Option<TsNs>,
    next_grid: TsNs,
    mid: Option<Price>,
    mid_dir: i8,
    mid_ts: Option<TsNs>,
    /// Population P: orders per price level, per reference best, and in total; drift histogram against `dbest`.
    pop_lv: [BTreeMap<Price, u32>; 2],
    pop_ref: [BTreeMap<Price, u32>; 2],
    pop_total: [u64; 2],
    dcount: [Vec<u64>; 2],
    dbest: [Option<Price>; 2],
    /// P orders at each side's best by queue third, the best level's grid bin, and whether to recount.
    bcount: [[u64; 3]; 2],
    /// P orders at each side's best: (birth, birth class, queue third).
    blist: [Vec<(TsNs, u8, u8)>; 2],
    /// Visible orders at each side's best (from `recount_best`).
    bn: [u32; 2],
    bgrid: [usize; 2],
    bdirty: [bool; 2],
    /// P orders with a known birth, per side: (birth, birth class, price); their exposure behind the best is settled
    /// lazily, from `aseg` (when the side's best last moved, `abest`) to the next move or the order's end.
    apop: [FxHashMap<OrderId, (TsNs, u8, Price)>; 2],
    abest: [Option<Price>; 2],
    aseg: [TsNs; 2],
    /// Best price per side and when it became the best (level age, M4).
    lpx: [Option<Price>; 2],
    lt0: [TsNs; 2],
}

/// Order-seconds of population levels (from the best outward) by distance from the opposite best `o`.
fn acc_pop<'a>(
    it: impl Iterator<Item = (&'a Price, &'a u32)>,
    o: Price,
    t: Price,
    max_dist: usize,
    out: &mut [f64],
    dt: f64,
) -> u64 {
    let mut within = 0u64;
    for (p, n) in it {
        let i = ((p - o).abs() / t) as usize;
        if i > max_dist {
            break;
        }
        out[i] += dt * *n as f64;
        within += *n as u64;
    }
    within
}

fn dbin(d: i32) -> usize {
    (d.clamp(-DRIFT_MAX, DRIFT_MAX) + DRIFT_MAX) as usize
}

impl<S: ObsSink> FlowObserver<S> {
    pub fn new(profile: Profile, cfg: ObsConfig, sink: S) -> Self {
        let n = cfg.max_dist + 1;
        let exposure = Exposure {
            orders: [vec![0.0; n], vec![0.0; n]],
            qty: [vec![0.0; n], vec![0.0; n]],
            present: [vec![0.0; n], vec![0.0; n]],
            spread: vec![0.0; 64],
            pop_orders: [vec![0.0; n + 1], vec![0.0; n + 1]],
            pop_drift: [vec![0.0; 2 * DRIFT_MAX as usize + 1], vec![0.0; 2 * DRIFT_MAX as usize + 1]],
            pop_best: [vec![0.0; 3 * QGRID.len()], vec![0.0; 3 * QGRID.len()]],
            pop_best_age: [
                vec![0.0; N_CLASS * AGE_EDGES_NS.len() * N_Z],
                vec![0.0; N_CLASS * AGE_EDGES_NS.len() * N_Z],
            ],
            la_secs: [vec![0.0; N_LA], vec![0.0; N_LA]],
            la_osecs: [vec![0.0; N_LA], vec![0.0; N_LA]],
            pop_best_lone: [
                vec![0.0; N_CLASS * AGE_EDGES_NS.len() * N_Z],
                vec![0.0; N_CLASS * AGE_EDGES_NS.len() * N_Z],
            ],
            pop_away_age: [
                vec![0.0; N_CLASS * AGE_EDGES_NS.len() * N_DIST],
                vec![0.0; N_CLASS * AGE_EDGES_NS.len() * N_DIST],
            ],
            ..Exposure::default()
        };
        FlowObserver {
            next_grid: cfg.grid_from,
            cfg,
            sink,
            counts: ObsCounts::default(),
            exposure,
            profile,
            book: PublicBook::new(),
            live: FxHashMap::default(),
            pend_del: None,
            group: None,
            just_closed: None,
            next_add_repl: false,
            last_ts: None,
            mid: None,
            mid_dir: 0,
            mid_ts: None,
            pop_lv: [BTreeMap::new(), BTreeMap::new()],
            pop_ref: [BTreeMap::new(), BTreeMap::new()],
            pop_total: [0, 0],
            dcount: [vec![0; 2 * DRIFT_MAX as usize + 1], vec![0; 2 * DRIFT_MAX as usize + 1]],
            dbest: [None, None],
            bcount: [[0; 3]; 2],
            blist: [Vec::new(), Vec::new()],
            bn: [0, 0],
            bgrid: [0, 0],
            bdirty: [false, false],
            apop: [FxHashMap::default(), FxHashMap::default()],
            abest: [None, None],
            aseg: [0, 0],
            lpx: [None, None],
            lt0: [0, 0],
        }
    }

    /// Recount the P orders at a side's best by queue third (after a message touched that level).
    fn recount_best(&mut self, side: Side) {
        let k = side.idx();
        self.bcount[k] = [0; 3];
        self.blist[k].clear();
        self.bn[k] = 0;
        let Some((p, q)) = self.book.best(side) else { return };
        self.bgrid[k] = qgrid_bin(q);
        let ids = self.book.orders_at(side, p);
        let n = ids.len() as u32;
        self.bn[k] = n;
        for (r, (id, _)) in ids.iter().enumerate() {
            if let Some(l) = self.live.get(id).filter(|l| l.pop) {
                let t = queue_third(r as u32, n);
                self.bcount[k][t] += 1;
                if let Some(b) = l.birth {
                    self.blist[k].push((b, birth_class(l.off, l.repl_born) as u8, t as u8));
                }
            }
        }
    }

    /// Signed drift in ticks of an order on `side` with reference best `rb`, against the same-side best `best`.
    fn drift(&self, side: Side, rb: Price, best: Price) -> i32 {
        let t = self.profile.tick_at(rb.min(best).max(1));
        (match side {
            Side::Buy => (best - rb) / t,
            Side::Sell => (rb - best) / t,
        }) as i32
    }

    /// Drift of a live order now (same-side best before the current message, else the last known one).
    fn drift_now(&self, side: Side, rb: Option<Price>) -> Option<i32> {
        let best = self.book.best(side).map(|x| x.0).or(self.dbest[side.idx()])?;
        Some(self.drift(side, rb?, best))
    }

    fn pop_change(&mut self, side: Side, price: Price, rb: Price, add: bool) {
        let k = side.idx();
        let step = |m: &mut BTreeMap<Price, u32>, key: Price| {
            if add {
                *m.entry(key).or_default() += 1;
            } else if let Some(c) = m.get_mut(&key) {
                *c -= 1;
                if *c == 0 {
                    m.remove(&key);
                }
            }
        };
        step(&mut self.pop_lv[k], price);
        step(&mut self.pop_ref[k], rb);
        if add {
            self.pop_total[k] += 1;
        } else {
            self.pop_total[k] -= 1;
        }
        if let Some(b) = self.dbest[k] {
            let j = dbin(self.drift(side, rb, b));
            if add {
                self.dcount[k][j] += 1;
            } else {
                self.dcount[k][j] -= 1;
            }
        }
    }

    /// Exposure behind the best of one P order over [aseg, t) at its distance from `abest` (within the window).
    fn settle_away(&mut self, k: usize, birth: TsNs, cls: u8, price: Price, t: TsNs) {
        let Some(best) = self.abest[k] else { return };
        let d = if k == 0 { self.ticks(best, price) } else { self.ticks(price, best) };
        if d < 1 {
            return;
        }
        let (lo, hi) = (self.aseg[k].max(birth).max(self.cfg.acc_from), t.min(self.cfg.acc_to));
        if hi <= lo {
            return;
        }
        let na = AGE_EDGES_NS.len();
        let db = dist_bin(d);
        let out = &mut self.exposure.pop_away_age[k];
        let (mut a0, a1) = (lo - birth, hi - birth);
        let mut j = AGE_EDGES_NS.partition_point(|e| *e <= a0).saturating_sub(1);
        while a0 < a1 {
            let end = if j + 1 < na { AGE_EDGES_NS[j + 1].min(a1) } else { a1 };
            out[(cls as usize * na + j) * N_DIST + db] += (end - a0) as f64 * 1e-9;
            a0 = end;
            j += 1;
        }
    }

    /// A P order leaves the book at `t`: settle its exposure behind the best.
    fn away_end(&mut self, side: Side, id: OrderId, t: TsNs) {
        let k = side.idx();
        if let Some((b, c, p)) = self.apop[k].remove(&id) {
            self.settle_away(k, b, c, p, t);
        }
    }

    /// After every message: a side whose best moved settles all its P orders at the old distances.
    fn refresh_away(&mut self, t: TsNs) {
        for side in [Side::Buy, Side::Sell] {
            let k = side.idx();
            let cur = self.book.best(side).map(|x| x.0);
            if cur == self.abest[k] {
                continue;
            }
            let items: Vec<(TsNs, u8, Price)> = self.apop[k].values().copied().collect();
            for (b, c, p) in items {
                self.settle_away(k, b, c, p, t);
            }
            self.abest[k] = cur;
            self.aseg[k] = t;
        }
    }

    /// After every message: if a same-side best moved, rebuild that side's drift histogram.
    fn refresh_drift(&mut self) {
        for side in [Side::Buy, Side::Sell] {
            let k = side.idx();
            let cur = self.book.best(side).map(|x| x.0).or(self.dbest[k]);
            if cur == self.dbest[k] {
                continue;
            }
            self.dbest[k] = cur;
            let Some(b) = cur else { continue };
            let mut h = vec![0u64; 2 * DRIFT_MAX as usize + 1];
            for (rb, n) in &self.pop_ref[k] {
                h[dbin(self.drift(side, *rb, b))] += *n as u64;
            }
            self.dcount[k] = h;
        }
    }

    pub fn book(&self) -> &PublicBook {
        &self.book
    }

    pub fn into_sink(self) -> S {
        self.sink
    }

    /// Configuration, counts and exposure as JSON (for `<stem>.flow.json`).
    pub fn summary(&self) -> serde_json::Value {
        serde_json::json!({"config": self.cfg, "counts": self.counts, "exposure": self.exposure})
    }

    /// Feed one engine batch (any events; private ones are skipped).
    pub fn on_events(&mut self, evs: &[Envelope]) {
        for e in evs {
            if let Some(m) = mbo_of(&e.ev) {
                self.on_msg(e.ts, e.seq, &m);
            }
        }
    }

    #[inline]
    fn ticks(&self, hi: Price, lo: Price) -> i32 {
        let t = self.profile.tick_at(hi.min(lo).max(1));
        ((hi - lo) / t) as i32
    }

    fn state(&self) -> State {
        let b = self.book.best(Side::Buy);
        let a = self.book.best(Side::Sell);
        let near = |side: Side, best: Option<(Price, Qty)>| -> Qty {
            let Some((p0, _)) = best else { return 0 };
            let span = self.cfg.near_ticks * self.profile.tick_at(p0);
            self.book.levels_iter(side).take_while(|l| (l.0 - p0).abs() < span).map(|l| l.1).sum()
        };
        State {
            bid: b.map(|x| x.0),
            ask: a.map(|x| x.0),
            qb: b.map_or(0, |x| x.1),
            qa: a.map_or(0, |x| x.1),
            db: near(Side::Buy, b),
            da: near(Side::Sell, a),
            mid_dir: self.mid_dir,
            mid_ts: self.mid_ts,
        }
    }

    /// Offsets of a price on `side` against the state: (ticks from the same-side best, ticks from the opposite best).
    fn offsets(&self, st: &State, side: Side, p: Price) -> (Option<i32>, Option<i32>) {
        match side {
            Side::Buy => (st.bid.map(|b| self.ticks(b, p)), st.ask.map(|a| self.ticks(a, p))),
            Side::Sell => (st.ask.map(|a| self.ticks(p, a)), st.bid.map(|b| self.ticks(p, b))),
        }
    }

    /// Time moves to `ts`: grid samples for g < ts, exposure for [last, ts).
    fn advance(&mut self, ts: TsNs) {
        let Some(last) = self.last_ts else {
            self.last_ts = Some(ts);
            while self.next_grid < ts && self.next_grid <= self.cfg.grid_to {
                self.next_grid += self.cfg.grid_step; // nothing known before the first message
            }
            return;
        };
        if ts <= last {
            return;
        }
        while self.next_grid < ts && self.next_grid <= self.cfg.grid_to {
            let g = self.grid_row(self.next_grid);
            self.sink.grid(&g);
            self.counts.grid += 1;
            self.next_grid += self.cfg.grid_step;
        }
        let lo = last.max(self.cfg.acc_from);
        let hi = ts.min(self.cfg.acc_to);
        if hi > lo {
            self.accumulate(lo, hi);
        }
        self.last_ts = Some(ts);
    }

    fn grid_row(&self, ts: TsNs) -> GridRow {
        let mut r = GridRow {
            ts,
            bid: self.book.best(Side::Buy).map(|x| x.0),
            ask: self.book.best(Side::Sell).map(|x| x.0),
            vb: [0; SHAPE],
            va: [0; SHAPE],
        };
        for (side, best, out) in [(Side::Buy, r.bid, &mut r.vb), (Side::Sell, r.ask, &mut r.va)] {
            let Some(p0) = best else { continue };
            let t = self.profile.tick_at(p0);
            for l in self.book.levels_iter(side) {
                let d = ((l.0 - p0).abs() / t) as usize;
                if d >= SHAPE {
                    break;
                }
                out[d] = l.1;
            }
        }
        r
    }

    fn accumulate(&mut self, lo: TsNs, hi: TsNs) {
        let dt = (hi - lo) as f64 * 1e-9;
        // level age: a side's best changed with the message at `lo`
        for side in [Side::Buy, Side::Sell] {
            let k = side.idx();
            let b = self.book.best(side).map(|x| x.0);
            if b != self.lpx[k] {
                self.lpx[k] = b;
                self.lt0[k] = lo;
            }
            if b.is_none() {
                continue;
            }
            let (mut a0, a1) = (lo - self.lt0[k], hi - self.lt0[k]);
            let mut j = la_bin(a0);
            let x = &mut self.exposure;
            while a0 < a1 {
                let end = if j < LA_EDGES_NS.len() { LA_EDGES_NS[j].min(a1) } else { a1 };
                let d = (end - a0) as f64 * 1e-9;
                x.la_secs[k][j] += d;
                x.la_osecs[k][j] += d * self.bn[k] as f64;
                a0 = end;
                j += 1;
            }
        }
        // joint at-best exposure by birth class × age bin × (queue third, imbalance)
        for side in [Side::Buy, Side::Sell] {
            let k = side.idx();
            if self.blist[k].is_empty() {
                continue;
            }
            let own = self.book.best(side).map_or(0, |x| x.1);
            let opp = self.book.best(side.opposite()).map_or(0, |x| x.1);
            let (ib, sb) = (imb_bin(own, opp), size_bin(own));
            let na = AGE_EDGES_NS.len();
            let lone = self.bn[k] == 1;
            let x = &mut self.exposure;
            for &(b, cls, t) in &self.blist[k] {
                let z = (t as usize * N_IMB + ib) * N_SIZE + sb;
                let (mut a0, a1) = (lo - b, hi - b);
                let mut j = AGE_EDGES_NS.partition_point(|e| *e <= a0).saturating_sub(1);
                while a0 < a1 {
                    let end = if j + 1 < na { AGE_EDGES_NS[j + 1].min(a1) } else { a1 };
                    let i = (cls as usize * na + j) * N_Z + z;
                    x.pop_best_age[k][i] += (end - a0) as f64 * 1e-9;
                    if lone {
                        x.pop_best_lone[k][i] += (end - a0) as f64 * 1e-9;
                    }
                    a0 = end;
                    j += 1;
                }
            }
        }
        let x = &mut self.exposure;
        x.secs += dt;
        let b = self.book.best(Side::Buy).map(|v| v.0);
        let a = self.book.best(Side::Sell).map(|v| v.0);
        if b.is_none() {
            x.secs_bid_empty += dt;
        }
        if a.is_none() {
            x.secs_ask_empty += dt;
        }
        for (k, side, opp) in [(0usize, Side::Buy, a), (1, Side::Sell, b)] {
            let n_tot = self.pop_total[k] as f64;
            if n_tot == 0.0 {
                continue;
            }
            for (j, n) in self.dcount[k].iter().enumerate() {
                if *n > 0 {
                    x.pop_drift[k][j] += dt * *n as f64;
                }
            }
            for (t, n) in self.bcount[k].iter().enumerate() {
                if *n > 0 {
                    x.pop_best[k][t * QGRID.len() + self.bgrid[k]] += dt * *n as f64;
                }
            }
            let Some(o) = opp else {
                x.pop_noref[k] += dt * n_tot;
                continue;
            };
            let t = self.profile.tick_at(o.max(1));
            let (md, out) = (self.cfg.max_dist, &mut x.pop_orders[k]);
            let within = match side {
                Side::Buy => acc_pop(self.pop_lv[0].iter().rev(), o, t, md, out, dt),
                Side::Sell => acc_pop(self.pop_lv[1].iter(), o, t, md, out, dt),
            };
            out[md + 1] += dt * (self.pop_total[k] - within) as f64;
        }
        let (Some(b), Some(a)) = (b, a) else { return };
        x.secs_two_sided += dt;
        let t = self.profile.tick_at(b.min(a).max(1));
        let s = (((a - b) / t).max(0) as usize).min(x.spread.len() - 1);
        x.spread[s] += dt;
        for (k, side, opp) in [(0usize, Side::Buy, a), (1, Side::Sell, b)] {
            for l in self.book.levels_iter(side) {
                let i = ((l.0 - opp).abs() / t) as usize;
                if i > self.cfg.max_dist {
                    break;
                }
                x.orders[k][i] += dt * l.2 as f64;
                x.qty[k][i] += dt * l.1 as f64;
                x.present[k][i] += dt;
            }
        }
    }

    fn emit_row(&mut self, r: &FlowRow) {
        self.counts.rows[r.kind as usize] += 1;
        self.sink.flow(r);
    }

    fn end_order(&mut self, l: Live, ts: TsNs, end: u8) {
        let r = OrderRow {
            birth: l.birth,
            end_ts: ts,
            end,
            side: sgn(l.side),
            price: l.price,
            qty: l.qty,
            exec_qty: l.exec,
            red_qty: l.red,
            off: l.off,
            dopp: l.dopp,
            spread: l.spread,
            q_same: l.q_same,
            repl_born: l.repl_born,
            after_trade: l.after_trade,
            pop: l.pop,
            ref_best: l.ref_best,
            drift_end: l.drift_end,
        };
        self.counts.orders += 1;
        self.sink.order(&r);
    }

    fn close_group(&mut self) {
        let Some(mut g) = self.group.take() else { return };
        if g.rest.is_none() {
            self.counts.hidden_only_groups += 1;
            // aggressor side from the average price against the quotes before the group (AS-30)
            let (n, q) = (g.hid_notional, g.row.hid_qty as i128);
            g.row.side = match (g.row.st.bid.map(|x| x as i128), g.row.st.ask.map(|x| x as i128)) {
                _ if q == 0 => 0,
                (_, Some(a)) if n >= a * q => 1,
                (Some(b), _) if n <= b * q => -1,
                (Some(b), Some(a)) if 2 * n > (a + b) * q => 1,
                (Some(b), Some(a)) if 2 * n < (a + b) * q => -1,
                _ => 0,
            };
        }
        if g.row.side == 0 {
            self.counts.unknown_side_groups += 1;
        }
        self.just_closed = Some((g.row.ts, g.row.side));
        let r = g.row;
        self.emit_row(&r);
    }

    fn flush_delete(&mut self, repl: bool) {
        if let Some((mut r, l)) = self.pend_del.take() {
            r.repl = repl;
            let ts = r.ts;
            self.emit_row(&r);
            self.end_order(l, ts, if repl { END_REPLACE } else { END_CANCEL });
        }
    }

    fn update_mid(&mut self, ts: TsNs) {
        let (Some((b, _)), Some((a, _))) = (self.book.best(Side::Buy), self.book.best(Side::Sell)) else { return };
        let m = a + b;
        if let Some(old) = self.mid {
            if m != old {
                self.mid_dir = if m > old { 1 } else { -1 };
                self.mid_ts = Some(ts);
            }
        }
        self.mid = Some(m);
    }

    fn on_msg(&mut self, ts: TsNs, seq: Seq, m: &MdMsg) {
        self.advance(ts);
        self.just_closed = None;
        // a message at or better than a side's best changes that side's at-best counts (so does a best that moves)
        let best0 = [self.book.best(Side::Buy).map(|x| x.0), self.book.best(Side::Sell).map(|x| x.0)];
        match *m {
            MdMsg::Add { side, price, .. }
            | MdMsg::Execute { side, price, .. }
            | MdMsg::Reduce { side, price, .. }
            | MdMsg::Delete { side, price, .. }
                if best0[side.idx()].is_none_or(|b| b == price || side.better(price, b)) =>
            {
                self.bdirty[side.idx()] = true;
            }
            _ => {}
        }
        // a pending delete becomes a replace leg if this is an add on the same side at the same nanosecond
        if let Some((d, _)) = &self.pend_del {
            let is_repl = matches!(*m, MdMsg::Add { side, .. } if ts == d.ts && sgn(side) == d.side);
            self.flush_delete(is_repl);
            if is_repl {
                self.counts.replaces += 1;
                self.next_add_repl = true;
            }
        }
        // an open execution group continues only with executions at the same nanosecond
        if let Some(g) = &self.group {
            let cont = ts == g.row.ts
                && match *m {
                    MdMsg::Execute { side, .. } => g.rest.is_none_or(|r| r == side),
                    MdMsg::Trade { hidden: true, .. } => true,
                    _ => false,
                };
            if !cont {
                self.close_group();
            }
        }
        // set only when this message closed a group
        let closed = self.just_closed.take();
        match *m {
            MdMsg::Add { id, side, price, qty } => {
                let st = self.state();
                let (off, dopp) = self.offsets(&st, side, price);
                let repl = std::mem::take(&mut self.next_add_repl);
                let after_trade = closed.is_some_and(|(t, s)| t == ts && s == sgn(side));
                let pop = dopp.is_some_and(|d| d >= 1 && d as usize <= self.cfg.max_dist);
                let r = FlowRow {
                    ts,
                    seq,
                    kind: ADD,
                    side: sgn(side),
                    price,
                    qty,
                    repl,
                    after_trade,
                    off,
                    dopp,
                    pop,
                    st,
                    ..FlowRow::default()
                };
                self.emit_row(&r);
                let spread = match (st.bid, st.ask) {
                    (Some(b), Some(a)) => Some(self.ticks(a, b)),
                    _ => None,
                };
                let q_same = if side == Side::Buy { st.qb } else { st.qa };
                self.book.apply(m);
                let rb = self.book.best(side).map(|x| x.0);
                if pop {
                    self.pop_change(side, price, rb.unwrap_or(price), true);
                    self.apop[side.idx()].insert(id, (ts, birth_class(off, repl) as u8, price));
                }
                self.live.insert(
                    id,
                    Live {
                        birth: Some(ts),
                        born_seq: seq,
                        side,
                        price,
                        qty,
                        exec: 0,
                        red: 0,
                        off,
                        dopp,
                        spread,
                        q_same,
                        repl_born: repl,
                        after_trade,
                        pop,
                        ref_best: rb,
                        drift_end: None,
                    },
                );
            }
            MdMsg::Execute { id, side, price, qty, .. } => {
                if self.group.is_none() {
                    let st = self.state();
                    self.group = Some(Group {
                        row: FlowRow { ts, seq, kind: MKT, st, ..FlowRow::default() },
                        rest: None,
                        last_vis_price: None,
                        hid_notional: 0,
                    });
                }
                let g = self.group.as_mut().unwrap();
                if g.rest.is_none() {
                    g.rest = Some(side);
                    g.row.side = -sgn(side);
                }
                g.row.n_exec += 1;
                g.row.vis_qty += qty;
                g.row.qty += qty;
                g.row.price = price;
                if g.last_vis_price != Some(price) {
                    g.row.levels += 1;
                    g.last_vis_price = Some(price);
                }
                let dr = self.live.get(&id).and_then(|l| self.drift_now(side, l.ref_best));
                self.book.apply(m);
                if let Some(l) = self.live.get_mut(&id) {
                    l.exec += qty;
                }
                if self.book.order(id).is_none() {
                    self.away_end(side, id, ts);
                    if let Some(mut l) = self.live.remove(&id) {
                        if l.pop {
                            self.pop_change(side, l.price, l.ref_best.unwrap_or(l.price), false);
                        }
                        l.drift_end = dr;
                        self.end_order(l, ts, END_EXEC);
                    }
                }
            }
            MdMsg::Trade { price, qty, hidden: true, .. } => {
                if self.group.is_none() {
                    let st = self.state();
                    self.group = Some(Group {
                        row: FlowRow { ts, seq, kind: MKT, st, ..FlowRow::default() },
                        rest: None,
                        last_vis_price: None,
                        hid_notional: 0,
                    });
                }
                let g = self.group.as_mut().unwrap();
                g.row.n_exec += 1;
                g.row.hid_qty += qty;
                g.row.qty += qty;
                g.hid_notional += price as i128 * qty as i128;
                if g.rest.is_none() {
                    g.row.price = price;
                }
            }
            MdMsg::Reduce { id, side, price, .. } | MdMsg::Delete { id, side, price } => {
                let st = self.state();
                let (off, dopp) = self.offsets(&st, side, price);
                let Some((_, _, left)) = self.book.order(id) else {
                    self.counts.anomalies += 1;
                    return;
                };
                let qp = self.book.queue_position(id);
                let take = match *m {
                    MdMsg::Reduce { qty, .. } => qty,
                    _ => left,
                };
                let full = take >= left;
                let age = self.live.get(&id).and_then(|l| l.birth).map(|b| ts - b);
                let (pop, rb) = self.live.get(&id).map_or((false, None), |l| (l.pop, l.ref_best));
                let drift = self.drift_now(side, rb);
                let r = FlowRow {
                    ts,
                    seq,
                    kind: if full { CANCEL } else { PCANCEL },
                    side: sgn(side),
                    price,
                    qty: take.min(left),
                    off,
                    dopp,
                    ahead: qp.map(|q| q.0),
                    n_ahead: qp.map(|q| q.1),
                    level: qp.map(|q| q.2),
                    n_level: qp.map(|q| q.3),
                    age,
                    pop,
                    drift,
                    st,
                    ..FlowRow::default()
                };
                self.book.apply(m);
                let mut l = self.live.remove(&id).unwrap_or(Live {
                    birth: None,
                    born_seq: 0,
                    side,
                    price,
                    qty: left,
                    exec: 0,
                    red: 0,
                    off: None,
                    dopp: None,
                    spread: None,
                    q_same: 0,
                    repl_born: false,
                    after_trade: false,
                    pop: false,
                    ref_best: None,
                    drift_end: None,
                });
                if full {
                    self.away_end(side, id, ts);
                    if l.pop {
                        self.pop_change(side, l.price, l.ref_best.unwrap_or(l.price), false);
                    }
                    l.drift_end = drift;
                    // resolved on the next message (replace or cancel)
                    self.pend_del = Some((r, l));
                } else {
                    l.red += take;
                    self.emit_row(&r);
                    self.live.insert(id, l);
                }
            }
            MdMsg::Session { .. } => {
                let st = self.state();
                let r = FlowRow { ts, seq, kind: SESSION, st, ..FlowRow::default() };
                self.emit_row(&r);
                self.book.apply(m);
            }
            _ => {}
        }
        self.update_mid(ts);
        self.refresh_drift();
        self.refresh_away(ts);
        for side in [Side::Buy, Side::Sell] {
            let k = side.idx();
            if self.bdirty[k] || self.book.best(side).map(|x| x.0) != best0[k] {
                self.bdirty[k] = false;
                self.recount_best(side);
            }
        }
    }

    /// End of the stream at `end_ts`: remaining grid samples and exposure up to `end_ts`, pending rows, and
    /// censored lifetimes for orders still resting (in birth order).
    pub fn finish(&mut self, end_ts: TsNs) {
        if self.last_ts.is_some() {
            self.advance(end_ts.max(self.last_ts.unwrap()));
        }
        self.flush_delete(false);
        self.close_group();
        for k in 0..2 {
            let items: Vec<(TsNs, u8, Price)> = self.apop[k].drain().map(|(_, v)| v).collect();
            for (b, c, p) in items {
                self.settle_away(k, b, c, p, end_ts);
            }
        }
        let mut rest: Vec<(OrderId, Live)> = self.live.drain().collect();
        rest.sort_by_key(|(id, l)| (l.birth.is_some(), l.born_seq, *id));
        for (_, mut l) in rest {
            l.drift_end = self.drift_now(l.side, l.ref_best);
            self.end_order(l, end_ts, END_CENSORED);
        }
        self.counts.anomalies += self.book.anomalies;
    }
}

/// The observer as a kernel recorder, so a simulation produces its flow tables while it runs.
impl<S: ObsSink> mscl_kernel::Recorder for FlowObserver<S> {
    fn engine(&mut self, evs: &[Envelope]) {
        self.on_events(evs);
    }
}
