//! EXP-5 (Stage 8 increment 6; `execution_validation.md` §2–5): small passive orders, model-free replay reference
//! against the closed-loop simulation on the same entries, for one stock-day.
//!
//! Usage: exp5 DAY_DIR SYM --model m1|m2|m3 --params P.json [--agents A.json] --out STEM
//!        [--entries 3000] [--sub 300] [--seeds 8] [--seeds-sub 256] [--procs N] [--from 09:45] [--to 15:38]
//!        [--max-entries K] [--ref-only] [--no-order] [--h 60] [--h-deep 300] [--shard I/N]
//!
//! **Entries.** `--entries` decision times, uniform within 13 equal time-of-day strata of [from, to), each with one
//! hypothetical non-cancelling limit order: side (buy / sell), size Q (1 lot, the day's median ADD size, 5 × it),
//! placement (join the best; one tick behind; inside at best + 1 tick, only when the spread is ≥ 3 ticks), entry
//! latency L (0, 50 µs, 1 ms). The price is set from the real book at the decision time t_e; the order joins at
//! t_a = t_e + L. Horizon H = 60 s, or 300 s for the deep-queue entries of large-tick days (median spread one tick;
//! join entries with the queue ahead in the top third of the day's join entries).
//!
//! **Reference** (the real day replayed, no reaction; `analysis/hypothetical_fill_probe.py` generalised): fill times
//! and filled quantity at 0.1 / 1 / 10 / 60 / 300 s under the strict / exact / upper rules (EV-06), the naive touch and
//! trade-through rules, the MBP power-law queue models n = 1, 2, 3 [hftbacktest2025], the FIFO queue ahead A(t), and
//! mids for markouts.
//!
//! **Simulation.** One warm pass through the real day with the calibrated background in its warm mode; at each
//! entry time the process is forked once per seed (`Sim::warm_advance`, `end_replays`, `reseed`). Each copy ends the
//! real stream at t_e, takes its seed, installs the background agents, places the identical order at t_a (engine
//! time, as a scripted message) and runs to t_a + H + 10 s. A copy equals a fresh closed-loop run warm-started at t_e
//! (`flow-sim`, `mscl_v2.scenario.closed_loop`; test `tests/fork.rs`). `--seeds` per entry, `--seeds-sub` for a
//! time-stratified subset of `--sub` entries (the stratified sub-design of §2).
//!
//! **E-4.** Aggressor bursts (all executions of one timestamp and side) of the real day, and every aggressor batch of
//! the simulated windows (first `--seeds` seeds), by size relative to the opposite L1 depth: walk-the-book cost,
//! levels, hidden share and the mid 1 s / 10 s later.
//!
//! Writes STEM.entries.npy (one row per entry: design and reference), STEM.sim.npy (one row per run),
//! STEM.json (column names, E-4 tables, summary). Times in the tables are seconds after t_a unless noted.
//!
//! `--no-order` (Stage 8 increment 7, a control): every simulated copy runs exactly as above but the hypothetical
//! order is never placed, so the mids show how the simulated price moves at the same entries without it. Fill,
//! queue-ahead and attribution columns are then empty by construction; the reference is unchanged.

use mscl_core::*;
use mscl_data::source::ItchSource;
use mscl_engine::ReplayMsg;
use mscl_flow::m1::{M1Params, M1};
use mscl_kernel::rng::{streams, Key};
use mscl_kernel::{Background, Batch, BgView, IdAlloc, PublicBook, Recorder, ReplayItem, ReplaySource, Sim, SimConfig};
use mscl_profile::Profile;
use rustc_hash::FxHashMap;
use std::cell::RefCell;
use std::collections::BTreeMap;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::rc::Rc;
use std::time::Instant;

const NS: i64 = 1_000_000_000;
/// Checkpoints after t_a (s).
const HS: [f64; 5] = [0.1, 1.0, 10.0, 60.0, 300.0];
const NH: usize = HS.len();
/// Markout horizons after the first fill (s).
const MK: [f64; 4] = [0.1, 1.0, 10.0, 60.0];
const LAT: [i64; 3] = [0, 50_000, 1_000_000];
const TAIL_S: f64 = 10.0;
const N_STRATA: usize = 13;
const HYPO_ID: OrderId = (1 << 40) - 1;
const HYPO_OWNER: OwnerId = 1_000_000;
/// E-4 size buckets: executed size / opposite L1 depth before the burst.
const E4_EDGES: [f64; 4] = [0.25, 0.5, 1.0, 2.0];
const E4_NB: usize = 5;
/// n, Σcost, Σcost², Σlevels, Σqty, Σhidden qty, Σpost 1 s, n post 1 s, Σpost 10 s, n post 10 s
const E4_NS: usize = 10;

fn parse_t(s: &str) -> i64 {
    let p: Vec<i64> = s.split(':').map(|x| x.parse().unwrap()).collect();
    match p.len() {
        1 => p[0],
        2 => (p[0] * 3600 + p[1] * 60) * NS,
        _ => (p[0] * 3600 + p[1] * 60 + p[2]) * NS,
    }
}

/// SplitMix64 (design draws only; the simulation uses the kernel's streams).
struct Rng(u64);
impl Rng {
    fn next(&mut self) -> u64 {
        self.0 = self.0.wrapping_add(0x9E37_79B9_7F4A_7C15);
        let mut z = self.0;
        z = (z ^ (z >> 30)).wrapping_mul(0xBF58_476D_1CE4_E5B9);
        z = (z ^ (z >> 27)).wrapping_mul(0x94D0_49BB_1331_11EB);
        z ^ (z >> 31)
    }
    fn below(&mut self, n: u64) -> u64 {
        self.next() % n
    }
    fn u01(&mut self) -> f64 {
        (self.next() >> 11) as f64 / (1u64 << 53) as f64
    }
}

fn fnv(s: &str) -> u64 {
    let mut h: u64 = 0xcbf2_9ce4_8422_2325;
    for b in s.bytes() {
        h ^= b as u64;
        h = h.wrapping_mul(0x0100_0000_01b3);
    }
    h
}

// ---------------------------------------------------------------------------------------------------------------
// The real day

struct Day {
    t: Vec<i64>,
    /// 1 add, 2 reduce, 3 delete, 4 visible execution, 5 hidden execution
    typ: Vec<u8>,
    /// +1 buy, −1 sell (the resting order's side)
    side: Vec<i8>,
    price: Vec<i64>,
    qty: Vec<i64>,
    /// row of the order's add (types 2–4); u32::MAX if unknown
    sub: Vec<u32>,
    /// L1 after the event (−1: side empty)
    bid: Vec<i64>,
    ask: Vec<i64>,
    /// displayed quantity at the best bid / ask after the event
    bid_q: Vec<i64>,
    ask_q: Vec<i64>,
    halts: Vec<(i64, i64)>,
    med_add: i64,
}

fn load_day(table: &Path) -> Day {
    let mut src = ItchSource::open(table, None).unwrap_or_else(|e| panic!("{}: {e}", table.display()));
    let mut d = Day {
        t: vec![],
        typ: vec![],
        side: vec![],
        price: vec![],
        qty: vec![],
        sub: vec![],
        bid: vec![],
        ask: vec![],
        bid_q: vec![],
        ask_q: vec![],
        halts: vec![],
        med_add: 100,
    };
    let mut rows: FxHashMap<OrderId, u32> = FxHashMap::default();
    let mut depth: [BTreeMap<i64, i64>; 2] = [BTreeMap::new(), BTreeMap::new()];
    let mut halt0: Option<i64> = None;
    let mut adds: Vec<i64> = vec![];
    let sx = |s: Side| if s == Side::Buy { 0usize } else { 1 };
    let dec = |m: &mut BTreeMap<i64, i64>, p: i64, q: i64| {
        if let Some(v) = m.get_mut(&p) {
            *v -= q;
            if *v <= 0 {
                m.remove(&p);
            }
        }
    };
    while let Some((t, item)) = src.next_item() {
        let (ty, s, p, q, sub) = match item {
            ReplayItem::Inbound(Inbound::Session { cmd }) => {
                match cmd {
                    SessionCmd::Halt => halt0 = halt0.or(Some(t)),
                    SessionCmd::Resume => {
                        if let Some(h) = halt0.take() {
                            d.halts.push((h, t));
                        }
                    }
                    _ => {}
                }
                continue;
            }
            ReplayItem::Inbound(_) => continue,
            ReplayItem::Msg(m) => match m {
                ReplayMsg::Add { id, side, price, qty } => {
                    rows.insert(id, d.t.len() as u32);
                    *depth[sx(side)].entry(price).or_insert(0) += qty as i64;
                    if (34_200 * NS..57_600 * NS).contains(&t) {
                        adds.push(qty as i64);
                    }
                    (1u8, side, price, qty as i64, d.t.len() as u32)
                }
                ReplayMsg::Reduce { id, side, price, qty } => {
                    dec(&mut depth[sx(side)], price, qty as i64);
                    (2, side, price, qty as i64, rows.get(&id).copied().unwrap_or(u32::MAX))
                }
                ReplayMsg::Delete { id, side, price, qty } => {
                    dec(&mut depth[sx(side)], price, qty as i64);
                    (3, side, price, qty as i64, rows.remove(&id).unwrap_or(u32::MAX))
                }
                ReplayMsg::Execute { id, side, price, qty } => {
                    dec(&mut depth[sx(side)], price, qty as i64);
                    (4, side, price, qty as i64, rows.get(&id).copied().unwrap_or(u32::MAX))
                }
                ReplayMsg::HiddenTrade { side, price, qty } => (5, side, price, qty as i64, u32::MAX),
                ReplayMsg::Nop => continue,
            },
        };
        d.t.push(t);
        d.typ.push(ty);
        d.side.push(if s == Side::Buy { 1 } else { -1 });
        d.price.push(p);
        d.qty.push(q);
        d.sub.push(sub);
        d.bid.push(depth[0].last_key_value().map_or(-1, |x| *x.0));
        d.ask.push(depth[1].first_key_value().map_or(-1, |x| *x.0));
        d.bid_q.push(depth[0].last_key_value().map_or(0, |x| *x.1));
        d.ask_q.push(depth[1].first_key_value().map_or(0, |x| *x.1));
    }
    if let Some(h) = halt0 {
        d.halts.push((h, i64::MAX));
    }
    adds.sort_unstable();
    if !adds.is_empty() {
        d.med_add = (((adds[adds.len() / 2] as f64) / 100.0).round() as i64).max(1) * 100;
    }
    d
}

impl Day {
    /// Index of the last event with time ≤ t.
    fn last_at(&self, t: i64) -> Option<usize> {
        let i = self.t.partition_point(|&x| x <= t);
        i.checked_sub(1)
    }
    fn mid(&self, t: i64) -> f64 {
        match self.last_at(t) {
            Some(i) if self.bid[i] > 0 && self.ask[i] > 0 => (self.bid[i] + self.ask[i]) as f64 / 2.0,
            _ => f64::NAN,
        }
    }
    fn halted(&self, t: i64) -> bool {
        self.halts.iter().any(|&(a, b)| t >= a && t < b)
    }
}

// ---------------------------------------------------------------------------------------------------------------
// Entries

#[derive(Clone, Debug, Default)]
struct Entry {
    id: usize,
    stratum: usize,
    t_e: i64,
    t_a: i64,
    side: i8,
    q_idx: usize,
    q: i64,
    place: usize,
    lat_idx: usize,
    price: i64,
    tick: i64,
    spread_ticks: f64,
    bid: i64,
    ask: i64,
    i0: usize,
    ahead0: i64,
    crossed: bool,
    rv5: f64,
    h_s: f64,
    deep: bool,
    sub: bool,
}

fn draw_entries(d: &Day, prof: &Profile, key: &str, n: usize, from: i64, to: i64) -> Vec<Entry> {
    let mut rng = Rng(fnv(key));
    let per = n.div_ceil(N_STRATA);
    let len = (to - from) / N_STRATA as i64;
    let qs = [100, d.med_add, 5 * d.med_add];
    let mut out = vec![];
    for k in 0..N_STRATA {
        let lo = from + k as i64 * len;
        let mut got = 0;
        let mut tries = 0;
        while got < per && tries < per * 200 {
            tries += 1;
            let t_e = lo + (rng.u01() * len as f64) as i64;
            let Some(i) = d.last_at(t_e) else { continue };
            let (b, a) = (d.bid[i], d.ask[i]);
            if b <= 0 || a <= 0 || a <= b || d.halted(t_e) {
                continue;
            }
            let tick = prof.tick_at(b);
            let spread = (a - b) as f64 / tick as f64;
            let side: i8 = if rng.below(2) == 0 { 1 } else { -1 };
            let q_idx = rng.below(3) as usize;
            let place = rng.below(if spread >= 3.0 { 3 } else { 2 }) as usize;
            let lat_idx = rng.below(3) as usize;
            let s = side as i64;
            let best = if side == 1 { b } else { a };
            let price = match place {
                0 => best,
                1 => best - s * tick,
                _ => best + s * tick,
            };
            if price <= 0 {
                continue;
            }
            let t_a = t_e + LAT[lat_idx];
            let i0 = d.last_at(t_a).unwrap();
            out.push(Entry {
                id: 0,
                stratum: k,
                t_e,
                t_a,
                side,
                q_idx,
                q: qs[q_idx],
                place,
                lat_idx,
                price,
                tick,
                spread_ticks: spread,
                bid: b,
                ask: a,
                i0,
                ..Entry::default()
            });
            got += 1;
        }
    }
    out.sort_by_key(|e| e.t_e);
    out.truncate(n.max(1).min(out.len()));
    for (i, e) in out.iter_mut().enumerate() {
        e.id = i;
    }
    out
}

/// Queue ahead at arrival (displayed depth at the order's price after event i0), crossing flag, realised volatility.
fn entry_state(d: &Day, es: &mut [Entry]) {
    let mut order: Vec<usize> = (0..es.len()).collect();
    order.sort_by_key(|&k| es[k].i0);
    let mut depth: [BTreeMap<i64, i64>; 2] = [BTreeMap::new(), BTreeMap::new()];
    let mut k = 0;
    for i in 0..d.t.len() {
        let s = if d.side[i] == 1 { 0 } else { 1 };
        match d.typ[i] {
            1 => *depth[s].entry(d.price[i]).or_insert(0) += d.qty[i],
            2..=4 => {
                if let Some(v) = depth[s].get_mut(&d.price[i]) {
                    *v -= d.qty[i];
                    if *v <= 0 {
                        depth[s].remove(&d.price[i]);
                    }
                }
            }
            _ => {}
        }
        while k < order.len() && es[order[k]].i0 == i {
            let e = &mut es[order[k]];
            let s = if e.side == 1 { 0 } else { 1 };
            e.ahead0 = depth[s].get(&e.price).copied().unwrap_or(0);
            e.crossed =
                if e.side == 1 { d.ask[i] > 0 && e.price >= d.ask[i] } else { d.bid[i] > 0 && e.price <= d.bid[i] };
            k += 1;
        }
    }
    for e in es.iter_mut() {
        let mut ss = 0.0;
        let mut prev = f64::NAN;
        for j in 0..=300 {
            let m = d.mid(e.t_e - (300 - j) * NS);
            if m.is_finite() && prev.is_finite() {
                ss += (m / prev).ln().powi(2);
            }
            prev = m;
        }
        e.rv5 = ss.sqrt() * 1e4;
    }
}

fn design(es: &mut [Entry], n_sub: usize, key: &str, h: f64, h_deep: f64) {
    let mut sp: Vec<f64> = es.iter().map(|e| e.spread_ticks).collect();
    sp.sort_by(|a, b| a.partial_cmp(b).unwrap());
    let large_tick = !sp.is_empty() && sp[sp.len() / 2] <= 1.0;
    let mut a: Vec<i64> = es.iter().filter(|e| e.place == 0).map(|e| e.ahead0).collect();
    a.sort_unstable();
    let q67 = if a.is_empty() { i64::MAX } else { a[(2 * a.len()) / 3] };
    for e in es.iter_mut() {
        e.deep = large_tick && e.place == 0 && e.ahead0 >= q67;
        e.h_s = if e.deep { h_deep } else { h };
    }
    // the sub-design: n_sub entries, time-stratified (equal share of each stratum)
    let mut rng = Rng(fnv(key) ^ 0x5u64);
    let per = n_sub.div_ceil(N_STRATA);
    for k in 0..N_STRATA {
        let mut idx: Vec<usize> = es.iter().filter(|e| e.stratum == k).map(|e| e.id).collect();
        for i in (1..idx.len()).rev() {
            let j = rng.below(i as u64 + 1) as usize;
            idx.swap(i, j);
        }
        for &i in idx.iter().take(per) {
            es[i].sub = true;
        }
    }
    let mut n = es.iter().filter(|e| e.sub).count();
    for e in es.iter_mut().rev() {
        if n <= n_sub {
            break;
        }
        if e.sub {
            e.sub = false;
            n -= 1;
        }
    }
}

// ---------------------------------------------------------------------------------------------------------------
// Reference scan

#[derive(Clone, Copy)]
struct Rule {
    rem: f64,
    first: f64,
    full: f64,
    filled: [f64; NH],
}

impl Rule {
    fn new(q: f64) -> Self {
        Rule { rem: q, first: f64::INFINITY, full: f64::INFINITY, filled: [f64::NAN; NH] }
    }
    fn fill(&mut self, x: f64, dt: f64) {
        if x > 0.0 && self.rem > 0.0 {
            if self.first.is_infinite() {
                self.first = dt;
            }
            self.rem -= x.min(self.rem);
            if self.rem <= 0.0 && self.full.is_infinite() {
                self.full = dt;
            }
        }
    }
}

struct RefOut {
    exact: Rule,
    strict: Rule,
    upper: Rule,
    mbp: [Rule; 3],
    touch: f64,
    through: f64,
    ahead: [f64; NH],
}

/// One hypothetical non-cancelling order of `e` joining after event i0 (see the module documentation).
fn scan(d: &Day, e: &Entry) -> RefOut {
    let q = e.q as f64;
    let (side, p, i0) = (e.side, e.price, e.i0);
    let hmax = (e.h_s * 1e9) as i64;
    let mut ex = Rule::new(q);
    let mut st = Rule::new(q);
    let mut up = Rule::new(q);
    let mut mbp = [Rule::new(q); 3];
    let mut front = [e.ahead0 as f64; 3];
    let mut level = e.ahead0 as f64; // displayed depth at p, excluding the hypothetical order
    let mut ahead = e.ahead0 as f64;
    let mut a_cp = [f64::NAN; NH];
    let (mut touch, mut through) = (f64::INFINITY, f64::INFINITY);
    let mut ci = 0;
    let snap = |ci: usize, rs: &mut [&mut Rule], a_cp: &mut [f64; NH], ahead: f64| {
        for r in rs.iter_mut() {
            r.filled[ci] = q - r.rem;
        }
        a_cp[ci] = ahead;
    };
    let mut j = i0 + 1;
    while j < d.t.len() && d.t[j] - e.t_a <= hmax {
        let dt = (d.t[j] - e.t_a) as f64 * 1e-9;
        while ci < NH && HS[ci] < dt {
            let av = if ex.rem > 0.0 { ahead } else { 0.0 };
            let [m0, m1, m2] = &mut mbp;
            snap(ci, &mut [&mut ex, &mut st, &mut up, m0, m1, m2], &mut a_cp, av);
            ci += 1;
        }
        let (ty, dr, px, sz) = (d.typ[j], d.side[j], d.price[j], d.qty[j] as f64);
        let mut fill = 0.0;
        let mut fill_s = 0.0;
        let mut mbp_fill = [0.0; 3];
        let at_p = dr == side && px == p;
        if (ty == 2 || ty == 3) && at_p {
            if d.sub[j] != u32::MAX && (d.sub[j] as usize) <= i0 {
                ahead = (ahead - sz).max(0.0); // an order ahead cancelled
            }
            for (n, f) in front.iter_mut().enumerate() {
                let back = (level - *f).max(0.0);
                let pw = (n + 1) as i32;
                let (fb, ff) = (back.powi(pw), f.powi(pw));
                let prob = if fb + ff > 0.0 { fb / (fb + ff) } else { 1.0 };
                let est = *f - (1.0 - prob) * sz + (back - prob * sz).min(0.0);
                *f = est.clamp(0.0, (level - sz).max(0.0));
            }
            level = (level - sz).max(0.0);
        }
        if ty == 1 && at_p {
            level += sz;
        }
        if ty == 4 && dr == side {
            let worse = if side == 1 { px < p } else { px > p };
            if px == p || worse {
                touch = touch.min(dt);
            }
            if worse {
                through = through.min(dt);
            }
            if px == p {
                let later = d.sub[j] != u32::MAX && (d.sub[j] as usize) > i0;
                if later {
                    fill = sz; // executed an order that arrived after the hypothetical one
                    if ahead <= 0.0 {
                        fill_s = sz;
                    }
                } else {
                    ahead = (ahead - sz).max(0.0); // an order ahead executed
                }
                for (n, f) in front.iter_mut().enumerate() {
                    *f -= sz;
                    if *f < 0.0 {
                        mbp_fill[n] = -*f;
                        *f = 0.0;
                    }
                }
                level = (level - sz).max(0.0);
            } else if worse {
                fill = sz;
                fill_s = sz;
                mbp_fill = [sz; 3];
            }
        } else if ty == 1 && dr == -side {
            let crosses = if side == 1 { px <= p } else { px >= p };
            if crosses {
                fill = sz;
                fill_s = sz;
                mbp_fill = [sz; 3];
            }
        }
        ex.fill(fill, dt);
        st.fill(fill_s, dt);
        let hid = if ty == 5 && at_p { sz } else { 0.0 };
        up.fill(fill + hid, dt);
        for n in 0..3 {
            mbp[n].fill(mbp_fill[n], dt);
        }
        let done = ex.rem <= 0.0
            && st.rem <= 0.0
            && up.rem <= 0.0
            && mbp.iter().all(|r| r.rem <= 0.0)
            && touch.is_finite()
            && through.is_finite();
        if done {
            break;
        }
        j += 1;
    }
    // checkpoints not yet passed: the state at the end (within H), NaN beyond H
    while ci < NH {
        if HS[ci] <= e.h_s {
            let av = if ex.rem > 0.0 { ahead } else { 0.0 };
            let [m0, m1, m2] = &mut mbp;
            snap(ci, &mut [&mut ex, &mut st, &mut up, m0, m1, m2], &mut a_cp, av);
        }
        ci += 1;
    }
    let clip = |x: f64| if x <= e.h_s { x } else { f64::INFINITY };
    for r in [&mut ex, &mut st, &mut up].into_iter().chain(mbp.iter_mut()) {
        r.first = clip(r.first);
        r.full = clip(r.full);
    }
    RefOut { exact: ex, strict: st, upper: up, mbp, touch: clip(touch), through: clip(through), ahead: a_cp }
}

// ---------------------------------------------------------------------------------------------------------------
// Attribution (Stage 8 increment 7): how the queue ahead of the order is removed, in the replay and in the simulation

/// Checkpoints of the attribution columns (the first `NA` of `HS`).
const NA: usize = 4;

/// Cumulative at each checkpoint: queue ahead removed by executions (`xa`) and by cancels / reduces (`ca`), all
/// visible executions at the order's price and side (`xl`), distinct execution timestamps there (`nb`). Then the
/// time the queue ahead is first used up (`t_dep`, s after t_a; ∞ if not within the scan), its cause (1 execution,
/// 2 cancel, 3 nothing ahead at arrival, 0 not used up), the executed quantity at the price in the batch that used it
/// up (`dep_batch`), and the first add on the order's side at a better price (`t_impr`).
#[derive(Clone)]
struct Attr {
    xa: [f64; NA],
    ca: [f64; NA],
    xl: [f64; NA],
    nb: [f64; NA],
    t_dep: f64,
    dep_cause: f64,
    dep_batch: f64,
    t_impr: f64,
}

const ATTR_W: usize = 4 * NA + 4;

fn attr_cols() -> Vec<String> {
    let mut v = vec![];
    for h in &HS[..NA] {
        v.extend(["xa", "ca", "xl", "nb"].iter().map(|k| format!("{k}_{h}")));
    }
    v.extend(["t_dep", "dep_cause", "dep_batch", "t_impr"].iter().map(|s| s.to_string()));
    v
}

impl Attr {
    fn new() -> Self {
        Attr {
            xa: [f64::NAN; NA],
            ca: [f64::NAN; NA],
            xl: [f64::NAN; NA],
            nb: [f64::NAN; NA],
            t_dep: f64::INFINITY,
            dep_cause: 0.0,
            dep_batch: 0.0,
            t_impr: f64::INFINITY,
        }
    }
    fn row(&self) -> Vec<f64> {
        let mut v = Vec::with_capacity(ATTR_W);
        for c in 0..NA {
            v.extend([self.xa[c], self.ca[c], self.xl[c], self.nb[c]]);
        }
        v.extend([self.t_dep, self.dep_cause, self.dep_batch, self.t_impr]);
        v
    }
}

/// Running sums shared by the replay scan and the simulation tracker.
#[derive(Default, Clone)]
struct AttrSums {
    ahead: f64,
    xa: f64,
    ca: f64,
    xl: f64,
    nb: f64,
    last_bt: Option<i64>,
    dep_t: Option<i64>,
    dep_cause: f64,
    impr_t: Option<i64>,
    /// executions at the price: (ts, qty)
    execs: Vec<(i64, f64)>,
}

impl AttrSums {
    fn start(ahead: f64, t_a: i64) -> Self {
        let mut a = AttrSums { ahead, ..Default::default() };
        if ahead <= 0.0 {
            a.dep_t = Some(t_a);
            a.dep_cause = 3.0;
        }
        a
    }
    /// An execution at the order's price and side; `ahead_part` of it removed queue ahead.
    fn exec(&mut self, t: i64, qty: f64, ahead_part: f64) {
        self.xl += qty;
        if self.last_bt != Some(t) {
            self.nb += 1.0;
            self.last_bt = Some(t);
        }
        self.execs.push((t, qty));
        self.remove(t, ahead_part, 1.0);
    }
    fn cancel(&mut self, t: i64, qty: f64) {
        self.remove(t, qty, 2.0);
    }
    fn remove(&mut self, t: i64, qty: f64, cause: f64) {
        let x = qty.min(self.ahead.max(0.0));
        if x <= 0.0 {
            return;
        }
        if cause == 1.0 {
            self.xa += x;
        } else {
            self.ca += x;
        }
        self.ahead -= x;
        if self.ahead <= 0.0 && self.dep_t.is_none() {
            self.dep_t = Some(t);
            self.dep_cause = cause;
        }
    }
    fn improve(&mut self, t: i64) {
        self.impr_t.get_or_insert(t);
    }
    fn snap(&self, a: &mut Attr, c: usize) {
        a.xa[c] = self.xa;
        a.ca[c] = self.ca;
        a.xl[c] = self.xl;
        a.nb[c] = self.nb;
    }
    /// Scalars, with times in s after t_a; events after `t_end` do not count.
    fn finish(&self, a: &mut Attr, t_a: i64, t_end: i64) {
        let s = |t: i64| (t - t_a) as f64 * 1e-9;
        if let Some(t) = self.dep_t.filter(|&t| t <= t_end) {
            a.t_dep = s(t);
            a.dep_cause = self.dep_cause;
            if self.dep_cause == 1.0 {
                a.dep_batch = self.execs.iter().filter(|x| x.0 == t).map(|x| x.1).sum();
            }
        }
        if let Some(t) = self.impr_t.filter(|&t| t <= t_end) {
            a.t_impr = s(t);
        }
    }
}

/// The replay counterpart of the simulation tracker: the real stream after event i0, up to min(H, 60 s).
fn attr_real(d: &Day, e: &Entry) -> Attr {
    let (side, p) = (e.side, e.price);
    let h = e.h_s.min(HS[NA - 1]);
    let t_end = e.t_a + (h * 1e9) as i64;
    let mut a = Attr::new();
    let mut s = AttrSums::start(e.ahead0 as f64, e.t_a);
    let mut ci = 0;
    let mut j = e.i0 + 1;
    while j < d.t.len() && d.t[j] <= t_end {
        let dt = (d.t[j] - e.t_a) as f64 * 1e-9;
        while ci < NA && HS[ci] < dt {
            s.snap(&mut a, ci);
            ci += 1;
        }
        let (ty, dr, px, sz) = (d.typ[j], d.side[j], d.price[j], d.qty[j] as f64);
        // as in `scan`: a cancel is ahead when its add is known and earlier; an execution unless its add is later
        let known_earlier = d.sub[j] != u32::MAX && (d.sub[j] as usize) <= e.i0;
        let later = d.sub[j] != u32::MAX && (d.sub[j] as usize) > e.i0;
        if dr == side && px == p {
            match ty {
                2 | 3 if known_earlier => s.cancel(d.t[j], sz),
                4 => s.exec(d.t[j], sz, if later { 0.0 } else { sz }),
                _ => {}
            }
        }
        if ty == 1 && dr == side && (if side == 1 { px > p } else { px < p }) {
            s.improve(d.t[j]);
        }
        j += 1;
    }
    while ci < NA {
        if HS[ci] <= e.h_s {
            s.snap(&mut a, ci);
        }
        ci += 1;
    }
    s.finish(&mut a, e.t_a, t_end);
    a
}

// ---------------------------------------------------------------------------------------------------------------
// E-4

fn e4_bucket(r: f64) -> usize {
    E4_EDGES.iter().position(|&x| r <= x).unwrap_or(E4_NB - 1)
}

struct Burst {
    t: i64,
    eps: f64,
    m_pre: f64,
    rel: f64,
    vwap: f64,
    levels: f64,
    qty: f64,
    hidden: f64,
}

fn e4_add(acc: &mut [f64], b: &Burst, m1: f64, m10: f64) {
    if !(b.m_pre.is_finite() && b.rel.is_finite() && b.qty > 0.0) {
        return;
    }
    let k = e4_bucket(b.rel) * E4_NS;
    let cost = b.eps * (b.vwap - b.m_pre) / b.m_pre * 1e4;
    acc[k] += 1.0;
    acc[k + 1] += cost;
    acc[k + 2] += cost * cost;
    acc[k + 3] += b.levels;
    acc[k + 4] += b.qty;
    acc[k + 5] += b.hidden;
    if m1.is_finite() {
        acc[k + 6] += b.eps * (m1 - b.m_pre) / b.m_pre * 1e4;
        acc[k + 7] += 1.0;
    }
    if m10.is_finite() {
        acc[k + 8] += b.eps * (m10 - b.m_pre) / b.m_pre * 1e4;
        acc[k + 9] += 1.0;
    }
}

/// Real aggressor bursts in [from, to): executions (visible and hidden) of one timestamp against one resting side.
fn e4_real(d: &Day, from: i64, to: i64) -> Vec<f64> {
    let mut acc = vec![0.0; E4_NB * E4_NS];
    let mut i = 0;
    let n = d.t.len();
    while i < n {
        if !(d.typ[i] == 4 || d.typ[i] == 5) || d.t[i] < from || d.t[i] >= to {
            i += 1;
            continue;
        }
        let (t, s) = (d.t[i], d.side[i]);
        let pre = i.checked_sub(1);
        let (b0, a0) = pre.map_or((-1, -1), |k| (d.bid[k], d.ask[k]));
        let mut j = i;
        let (mut q, mut pq, mut hid) = (0.0, 0.0, 0.0);
        let mut prices = vec![];
        while j < n && d.t[j] == t && (d.typ[j] == 4 || d.typ[j] == 5) && d.side[j] == s {
            q += d.qty[j] as f64;
            pq += (d.qty[j] * d.price[j]) as f64;
            if d.typ[j] == 5 {
                hid += d.qty[j] as f64;
            }
            if !prices.contains(&d.price[j]) {
                prices.push(d.price[j]);
            }
            j += 1;
        }
        // opposite L1 depth before the burst (the resting side's best level)
        let opp_q = pre.map_or(0.0, |k| (if s == 1 { d.bid_q[k] } else { d.ask_q[k] }) as f64);
        let m_pre = if b0 > 0 && a0 > 0 { (b0 + a0) as f64 / 2.0 } else { f64::NAN };
        let b = Burst {
            t,
            eps: -(s as f64),
            m_pre,
            rel: if opp_q > 0.0 { q / opp_q } else { f64::NAN },
            vwap: pq / q,
            levels: prices.len() as f64,
            qty: q,
            hidden: hid,
        };
        e4_add(&mut acc, &b, d.mid(t + NS), d.mid(t + 10 * NS));
        i = j;
    }
    acc
}

// ---------------------------------------------------------------------------------------------------------------
// Simulation

/// The background shared with the driver, so that a forked copy can reseed it.
struct SharedBg(Rc<RefCell<M1>>);

impl Background for SharedBg {
    fn next_wake(&mut self, now: TsNs, v: &BgView) -> Option<TsNs> {
        self.0.borrow_mut().next_wake(now, v)
    }
    fn wake(&mut self, t: TsNs, v: &BgView, ids: &mut IdAlloc, out: &mut Vec<Inbound>) {
        self.0.borrow_mut().wake(t, v, ids, out)
    }
    fn on_events(&mut self, evs: &[Envelope]) {
        self.0.borrow_mut().on_events(evs)
    }
}

/// The publisher's best bid and ask (price, displayed quantity).
type Bbo = (Option<(Price, Qty)>, Option<(Price, Qty)>);

#[derive(Default)]
struct Tracker {
    ts: Vec<i64>,
    bid: Vec<i64>,
    ask: Vec<i64>,
    last: Bbo,
    fills: Vec<(i64, f64)>,
    acked: bool,
    rejected: bool,
    aggressive: f64,
    e4: bool,
    bursts: Vec<Burst>,
    /// attribution (from t_a): the order's side and price, the orders ahead (id → displayed qty), the sums
    attr: Option<(Side, Price, FxHashMap<OrderId, f64>, AttrSums)>,
}

impl Tracker {
    fn mid(&self, t: i64) -> f64 {
        let i = self.ts.partition_point(|&x| x <= t);
        match i.checked_sub(1) {
            Some(k) if self.bid[k] > 0 && self.ask[k] > 0 => (self.bid[k] + self.ask[k]) as f64 / 2.0,
            _ => f64::NAN,
        }
    }
}

impl Recorder for Tracker {
    fn wants_md(&self) -> bool {
        true
    }
    /// The book at the warm start (t_e): the mid at the decision time.
    fn warm_end(&mut self, t: TsNs, _last_batch: u64, book: &PublicBook) {
        let now = (book.best(Side::Buy), book.best(Side::Sell));
        self.last = now;
        self.ts.push(t);
        self.bid.push(now.0.map_or(-1, |x| x.0));
        self.ask.push(now.1.map_or(-1, |x| x.0));
    }
    fn engine(&mut self, evs: &[Envelope]) {
        if let Some((side, p, ids, a)) = self.attr.as_mut() {
            for e in evs {
                match e.ev {
                    Event::MdExecute { id, side: sd, price, qty, .. } if sd == *side && price == *p => {
                        let part = ids.get_mut(&id).map_or(0.0, |r| {
                            let x = (qty as f64).min(*r);
                            *r -= x;
                            x
                        });
                        a.exec(e.ts, qty as f64, part);
                    }
                    Event::MdReduce { id, qty, .. } => {
                        if let Some(r) = ids.get_mut(&id) {
                            let x = (qty as f64).min(*r);
                            *r -= x;
                            a.cancel(e.ts, x);
                        }
                    }
                    Event::MdDelete { id, .. } => {
                        if let Some(r) = ids.remove(&id) {
                            a.cancel(e.ts, r);
                        }
                    }
                    Event::MdAdd { side: sd, price, .. } if sd == *side => {
                        let better = if *side == Side::Buy { price > *p } else { price < *p };
                        if better {
                            a.improve(e.ts);
                        }
                    }
                    _ => {}
                }
            }
        }
        for e in evs {
            match e.ev {
                Event::Fill { id, qty, liq, .. } if id == HYPO_ID => {
                    self.fills.push((e.ts, qty as f64));
                    if liq == Liquidity::Remove {
                        self.aggressive += qty as f64;
                    }
                }
                Event::Ack { id, .. } if id == HYPO_ID => self.acked = true,
                Event::Reject { id, .. } if id == HYPO_ID => self.rejected = true,
                _ => {}
            }
        }
    }
    fn md_batch(&mut self, b: &Batch, book: &PublicBook) {
        if self.e4 {
            let (mut q, mut pq, mut hid, mut side) = (0.0, 0.0, 0.0, None);
            let mut prices: Vec<Price> = vec![];
            for m in b.trades.iter() {
                if let mscl_kernel::MdMsg::Trade { side: s, price, qty, hidden, .. } = *m {
                    side.get_or_insert(s);
                    q += qty as f64;
                    pq += (qty as i64 * price) as f64;
                    if hidden {
                        hid += qty as f64;
                    }
                    if !prices.contains(&price) {
                        prices.push(price);
                    }
                }
            }
            if let Some(s) = side {
                let (bb, aa) = self.last;
                let m_pre = match (bb, aa) {
                    (Some(x), Some(y)) => (x.0 + y.0) as f64 / 2.0,
                    _ => f64::NAN,
                };
                let opp = if s == Side::Buy { bb } else { aa };
                let opp_q = opp.map_or(0.0, |x| x.1 as f64);
                self.bursts.push(Burst {
                    t: b.ts,
                    eps: if s == Side::Buy { -1.0 } else { 1.0 },
                    m_pre,
                    rel: if opp_q > 0.0 { q / opp_q } else { f64::NAN },
                    vwap: pq / q,
                    levels: prices.len() as f64,
                    qty: q,
                    hidden: hid,
                });
            }
        }
        let now = (book.best(Side::Buy), book.best(Side::Sell));
        if now != self.last || self.ts.is_empty() {
            self.last = now;
            self.ts.push(b.ts);
            self.bid.push(now.0.map_or(-1, |x| x.0));
            self.ask.push(now.1.map_or(-1, |x| x.0));
        }
    }
}

/// Queue ahead of the hypothetical order: displayed quantity of higher classes at its price, and of its own class in
/// front of it. None when it is not in the book.
fn queue_ahead(sim: &Sim) -> Option<f64> {
    let b = sim.engine().book();
    let n = b.node(b.get(HYPO_ID)?);
    let mut a = 0.0;
    for cls in PriorityClass::ALL {
        if cls.idx() > n.class.idx() {
            break;
        }
        for m in b.queue_nodes(n.side, n.price, cls) {
            if m.id == HYPO_ID {
                return Some(a);
            }
            if m.class.displayed() {
                a += m.disp as f64;
            }
        }
    }
    Some(a)
}

/// The displayed orders ahead of the hypothetical order (id, displayed qty), as counted by `queue_ahead`.
/// (side, price, orders ahead)
type Ahead = (Side, Price, Vec<(OrderId, f64)>);

fn ahead_orders(sim: &Sim) -> Option<Ahead> {
    let b = sim.engine().book();
    let n = b.node(b.get(HYPO_ID)?);
    let mut v = vec![];
    for cls in PriorityClass::ALL {
        if cls.idx() > n.class.idx() {
            break;
        }
        for m in b.queue_nodes(n.side, n.price, cls) {
            if m.id == HYPO_ID {
                return Some((n.side, n.price, v));
            }
            if m.class.displayed() && m.disp > 0 {
                v.push((m.id, m.disp as f64));
            }
        }
    }
    Some((n.side, n.price, v))
}

const SIM_COLS: &[&str] = &[
    "entry",
    "seed",
    "status",
    "first",
    "full",
    "filled_0.1",
    "filled_1",
    "filled_10",
    "filled_60",
    "filled_300",
    "ahead_0",
    "ahead_0.1",
    "ahead_1",
    "ahead_10",
    "ahead_60",
    "ahead_300",
    "rejected",
    "aggressive_qty",
    "mid_dec",
    "mid_0.1",
    "mid_1",
    "mid_10",
    "mid_60",
    "mid_300",
    "mk_0.1",
    "mk_1",
    "mk_10",
    "mk_60",
    "events",
    "wall_ms",
];
/// Row layout of a run: SIM_COLS, then the attribution columns, then the E-4 accumulators (not written).
const N_SIM: usize = 30;
const _: () = assert!(N_SIM == SIM_COLS.len());
const E4_0: usize = N_SIM + ATTR_W;
const SIM_W: usize = E4_0 + E4_NB * E4_NS;

fn streams_for(k: &Key) -> [mscl_kernel::rng::Stream; 6] {
    [
        k.stream(streams::LA_ARRIVALS, 0),
        k.stream(streams::LA_MARKS, 0),
        k.stream(streams::LA_MARKS, 1),
        k.stream(streams::LA_MARKS, 2),
        k.stream(streams::LA_MARKS, 3),
        k.stream(streams::LA_MARKS, 4),
    ]
}

/// One forked run: the copy of the warm simulation at t_e becomes a closed-loop run with seed (seed, entry).
/// Per-run switches: collect the E-4 aggressor batches; place the hypothetical order (false for `--no-order`).
#[derive(Clone, Copy)]
struct RunOpts {
    e4: bool,
    place: bool,
}

fn run_child(
    sim: &mut Sim,
    bg: &Rc<RefCell<M1>>,
    agents: Option<&mscl_agents::AgentsConfig>,
    e: &Entry,
    seed: u64,
    opts: RunOpts,
    out: &mut [f64],
) {
    let RunOpts { e4, place } = opts;
    let wall = Instant::now();
    sim.end_replays();
    sim.set_warm_start(e.t_e);
    sim.reseed(seed, e.id as u64);
    let k = Key::new(seed, e.id as u64);
    let [a, m0, m1, m2, m3, m4] = streams_for(&k);
    bg.borrow_mut().reseed(a, m0, m1, m2, [m3, m4]);
    if let Some(c) = agents {
        mscl_agents::install(c, sim).unwrap();
    }
    let side = if e.side == 1 { Side::Buy } else { Side::Sell };
    if place {
        sim.add_script(vec![TimedInbound {
            ts: e.t_a,
            msg: Inbound::New(NewOrder {
                id: HYPO_ID,
                owner: HYPO_OWNER,
                side,
                ord_type: OrdType::Limit,
                price: Some(e.price),
                qty: e.q as Qty,
                display: None,
                tif: Tif::Day,
                post_only: false,
                non_displayed: false,
                elo: false,
                stp: None,
            }),
        }]);
    }
    let tr = Rc::new(RefCell::new(Tracker { e4, ..Tracker::default() }));
    sim.set_recorder(Box::new(tr.clone()));
    sim.start();
    let q = e.q as f64;
    let filled_by = |tr: &Tracker, t: i64| tr.fills.iter().filter(|f| f.0 <= t).map(|f| f.1).sum::<f64>();
    sim.run_until(e.t_a);
    out[10] = queue_ahead(sim).unwrap_or(0.0);
    let mut attr = Attr::new();
    if let Some((sd, p, v)) = ahead_orders(sim) {
        let total = v.iter().map(|x| x.1).sum();
        tr.borrow_mut().attr = Some((sd, p, v.into_iter().collect(), AttrSums::start(total, e.t_a)));
    }
    for (c, &h) in HS.iter().enumerate() {
        if h > e.h_s {
            out[5 + c] = f64::NAN;
            out[11 + c] = f64::NAN;
            continue;
        }
        let t = e.t_a + (h * 1e9) as i64;
        sim.run_until(t);
        out[5 + c] = filled_by(&tr.borrow(), t);
        out[11 + c] = queue_ahead(sim).unwrap_or(0.0);
        if c < NA {
            if let Some((.., a)) = tr.borrow().attr.as_ref() {
                a.snap(&mut attr, c);
            }
        }
    }
    if let Some((.., a)) = tr.borrow().attr.as_ref() {
        a.finish(&mut attr, e.t_a, e.t_a + (e.h_s.min(HS[NA - 1]) * 1e9) as i64);
    }
    out[N_SIM..E4_0].copy_from_slice(&attr.row());
    let t_end = e.t_a + ((e.h_s + TAIL_S) * 1e9) as i64;
    sim.run_until(t_end);
    let tr = tr.borrow();
    let mut cum = 0.0;
    let (mut first, mut full) = (f64::INFINITY, f64::INFINITY);
    for &(t, x) in &tr.fills {
        let dt = (t - e.t_a) as f64 * 1e-9;
        if dt > e.h_s {
            break;
        }
        if first.is_infinite() {
            first = dt;
        }
        cum += x;
        if cum >= q && full.is_infinite() {
            full = dt;
        }
    }
    out[3] = first;
    out[4] = full;
    out[16] = tr.rejected as u8 as f64;
    out[17] = tr.aggressive;
    out[18] = tr.mid(e.t_e);
    for (c, &h) in HS.iter().enumerate() {
        out[19 + c] = if h <= e.h_s { tr.mid(e.t_a + (h * 1e9) as i64) } else { f64::NAN };
    }
    for (c, &h) in MK.iter().enumerate() {
        out[24 + c] = if first.is_finite() && first + h <= e.h_s + TAIL_S {
            tr.mid(e.t_a + ((first + h) * 1e9) as i64)
        } else {
            f64::NAN
        };
    }
    out[28] = sim.stats.events as f64;
    if e4 {
        let acc = &mut out[E4_0..E4_0 + E4_NB * E4_NS];
        for b in &tr.bursts {
            if b.t >= e.t_e && b.t + 10 * NS <= t_end {
                e4_add(acc, b, tr.mid(b.t + NS), tr.mid(b.t + 10 * NS));
            }
        }
    }
    out[29] = wall.elapsed().as_secs_f64() * 1e3;
}

// ---------------------------------------------------------------------------------------------------------------
// Output

fn write_npy(path: &Path, rows: usize, cols: usize, data: &[f64]) {
    assert_eq!(data.len(), rows * cols);
    let mut h = format!("{{'descr': '<f8', 'fortran_order': False, 'shape': ({rows}, {cols}), }}");
    while (10 + h.len() + 1) % 64 != 0 {
        h.push(' ');
    }
    h.push('\n');
    let mut f = std::io::BufWriter::new(std::fs::File::create(path).unwrap());
    f.write_all(b"\x93NUMPY\x01\x00").unwrap();
    f.write_all(&(h.len() as u16).to_le_bytes()).unwrap();
    f.write_all(h.as_bytes()).unwrap();
    for x in data {
        f.write_all(&x.to_le_bytes()).unwrap();
    }
}

const ENTRY_COLS: &[&str] = &[
    "entry",
    "stratum",
    "t_e",
    "t_a",
    "side",
    "q_idx",
    "q",
    "place",
    "lat_idx",
    "price",
    "tick",
    "spread_ticks",
    "bid",
    "ask",
    "ahead0",
    "crossed",
    "rv5_bps",
    "h_s",
    "deep",
    "sub",
    "n_seeds",
];

fn rule_cols(name: &str) -> Vec<String> {
    let mut v = vec![format!("{name}_first"), format!("{name}_full")];
    v.extend(HS.iter().map(|h| format!("{name}_filled_{h}")));
    v
}

fn main() {
    let a: Vec<String> = std::env::args().skip(1).collect();
    let opt = |k: &str| a.iter().position(|x| x == k).map(|i| a[i + 1].clone());
    let need = |k: &str| opt(k).unwrap_or_else(|| panic!("missing {k}"));
    if a.len() < 2 {
        eprintln!("usage: exp5 DAY_DIR SYM --model m3 --params P.json [--agents A.json] --out STEM [options]");
        std::process::exit(2);
    }
    let (day, sym) = (PathBuf::from(&a[0]), a[1].clone());
    let date = day.file_name().unwrap().to_string_lossy().into_owned();
    let model = need("--model");
    let params_path = PathBuf::from(need("--params"));
    let stem = PathBuf::from(need("--out"));
    let num = |k: &str, d: usize| opt(k).map_or(d, |x| x.parse().unwrap());
    let n_entries = num("--entries", 3000);
    let n_sub = num("--sub", 300);
    let seeds = num("--seeds", 8);
    let seeds_sub = num("--seeds-sub", 256);
    let procs = num("--procs", 1).max(1);
    let max_entries = num("--max-entries", usize::MAX);
    let from = parse_t(&opt("--from").unwrap_or("09:45".into()));
    let to = parse_t(&opt("--to").unwrap_or("15:38".into()));
    let h = opt("--h").map_or(60.0, |x| x.parse().unwrap());
    let h_deep = opt("--h-deep").map_or(300.0, |x| x.parse().unwrap());
    let ref_only = a.iter().any(|x| x == "--ref-only");
    let no_order = a.iter().any(|x| x == "--no-order");
    // --shard I/N: simulate only the entries with id % N == I (the reference table is complete in every shard)
    let (shard, n_shard) = opt("--shard").map_or((0, 1), |x| {
        let (i, n) = x.split_once('/').expect("--shard I/N");
        (i.parse::<usize>().unwrap(), n.parse::<usize>().unwrap())
    });
    assert!(shard < n_shard, "--shard I/N needs I < N");
    let t0 = Instant::now();
    let prof = Profile::nasdaq_equity();
    let table = day.join(format!("{sym}.arrow"));

    // ---- reference
    let d = load_day(&table);
    let key = format!("exp5/{sym}/{date}");
    let mut es = draw_entries(&d, &prof, &key, n_entries, from, to);
    entry_state(&d, &mut es);
    design(&mut es, n_sub, &key, h, h_deep);
    es.truncate(max_entries.min(es.len()));
    let mut cols: Vec<String> = ENTRY_COLS.iter().map(|s| s.to_string()).collect();
    for r in ["exact", "strict", "upper", "mbp1", "mbp2", "mbp3"] {
        cols.extend(rule_cols(r));
    }
    cols.extend(["touch".to_string(), "through".to_string()]);
    cols.extend(HS.iter().map(|h| format!("ahead_{h}")));
    cols.push("mid_dec".into());
    cols.extend(HS.iter().map(|h| format!("mid_{h}")));
    cols.extend(MK.iter().map(|h| format!("mk_{h}")));
    cols.extend(attr_cols());
    let mut rows = vec![];
    for e in &es {
        let r = scan(&d, e);
        let ns = if e.sub { seeds_sub.max(seeds) } else { seeds };
        rows.extend([
            e.id as f64,
            e.stratum as f64,
            e.t_e as f64,
            e.t_a as f64,
            e.side as f64,
            e.q_idx as f64,
            e.q as f64,
            e.place as f64,
            e.lat_idx as f64,
            e.price as f64,
            e.tick as f64,
            e.spread_ticks,
            e.bid as f64,
            e.ask as f64,
            e.ahead0 as f64,
            e.crossed as u8 as f64,
            e.rv5,
            e.h_s,
            e.deep as u8 as f64,
            e.sub as u8 as f64,
            ns as f64,
        ]);
        for ru in [&r.exact, &r.strict, &r.upper, &r.mbp[0], &r.mbp[1], &r.mbp[2]] {
            rows.extend([ru.first, ru.full]);
            rows.extend(ru.filled);
        }
        rows.extend([r.touch, r.through]);
        rows.extend(r.ahead);
        rows.push(d.mid(e.t_e));
        rows.extend(HS.iter().map(|&h| if h <= e.h_s { d.mid(e.t_a + (h * 1e9) as i64) } else { f64::NAN }));
        let f = r.exact.first;
        rows.extend(MK.iter().map(|&h| {
            if f.is_finite() && f + h <= e.h_s + TAIL_S {
                d.mid(e.t_a + ((f + h) * 1e9) as i64)
            } else {
                f64::NAN
            }
        }));
        rows.extend(attr_real(&d, e).row());
    }
    write_npy(&stem.with_extension("entries.npy"), es.len(), cols.len(), &rows);
    let e4r = e4_real(&d, from, to + (h_deep as i64 + 10) * NS);
    let n_events = d.t.len();
    let med_add = d.med_add;
    drop(d);
    let t_ref = t0.elapsed().as_secs_f64();
    eprintln!("{sym} {date}: {} entries, {} events, median ADD {med_add}, reference {t_ref:.1} s", es.len(), n_events);

    // ---- simulation
    let mut summary = serde_json::json!({
        "symbol": sym, "date": date, "model": model, "params": params_path.display().to_string(),
        "entry_cols": cols, "sim_cols": SIM_COLS.iter().map(|s| s.to_string()).chain(attr_cols()).collect::<Vec<_>>(), "horizons": HS, "markouts": MK, "latencies_ns": LAT,
        "q": [100, med_add, 5 * med_add], "median_add": med_add, "n_events": n_events, "n_entries": es.len(),
        "e4_edges": E4_EDGES, "e4_stats": ["n", "cost", "cost2", "levels", "qty", "hidden", "post1", "n_post1",
        "post10", "n_post10"], "e4_real": e4r, "reference_s": t_ref, "from": from, "to": to,
    });
    if !ref_only {
        let text = std::fs::read_to_string(&params_path).unwrap();
        let p: M1Params = serde_json::from_str(&text).unwrap_or_else(|e| panic!("{}: {e}", params_path.display()));
        let blocks = (p.cancel.best.is_some(), p.hawkes.is_some());
        let expect = match model.as_str() {
            "m1" => (false, false),
            "m2" => (true, false),
            "m3" => (true, true),
            m => panic!("unknown model {m}"),
        };
        assert!(blocks == expect, "--model {model} but (at-best hazard, excitation) = {blocks:?}");
        let agents: Option<mscl_agents::AgentsConfig> = opt("--agents").map(|f| {
            serde_json::from_str(&std::fs::read_to_string(&f).unwrap()).unwrap_or_else(|e| panic!("{f}: {e}"))
        });
        let mut sim = Sim::new(prof.clone(), SimConfig { seed: 0, run: 0, start_ns: 0, first_order_id: 1 });
        sim.add_replay(Box::new(ItchSource::open(&table, None).unwrap()));
        sim.set_publish();
        let k = Key::new(0, 0);
        let [s0, s1, s2, s3, s4, s5] = streams_for(&k);
        let bg = Rc::new(RefCell::new(M1::new(p, prof.clone(), s0, s1, s2, s3, [s4, s5]).unwrap()));
        let stats = bg.borrow().stats.clone();
        sim.add_background(Box::new(SharedBg(bg.clone())));
        // the run list and its shared result slots
        let mine = |e: &&Entry| e.id % n_shard == shard;
        let runs: Vec<(usize, u64)> = es
            .iter()
            .filter(mine)
            .flat_map(|e| (0..(if e.sub { seeds_sub.max(seeds) } else { seeds }) as u64).map(|s| (e.id, s)))
            .collect();
        let n_runs = runs.len();
        let bytes = n_runs * SIM_W * 8;
        let shm = unsafe {
            libc::mmap(
                std::ptr::null_mut(),
                bytes.max(8),
                libc::PROT_READ | libc::PROT_WRITE,
                libc::MAP_SHARED | libc::MAP_ANONYMOUS,
                -1,
                0,
            )
        };
        assert!(shm != libc::MAP_FAILED, "mmap failed");
        let res: &mut [f64] = unsafe { std::slice::from_raw_parts_mut(shm as *mut f64, n_runs * SIM_W) };
        res.fill(f64::NAN);
        let mut running = 0usize;
        let mut crashed = 0usize;
        let reap = |block: bool, running: &mut usize, crashed: &mut usize| -> bool {
            let mut st: libc::c_int = 0;
            let pid = unsafe { libc::waitpid(-1, &mut st, if block { 0 } else { libc::WNOHANG }) };
            if pid > 0 {
                *running -= 1;
                if !(libc::WIFEXITED(st) && libc::WEXITSTATUS(st) == 0) {
                    *crashed += 1;
                }
                true
            } else {
                false
            }
        };
        let mut slot = 0;
        let t_sim = Instant::now();
        for e in es.iter().filter(mine) {
            sim.warm_advance(e.t_e);
            let ns = if e.sub { seeds_sub.max(seeds) } else { seeds };
            for s in 0..ns as u64 {
                while running >= procs {
                    reap(true, &mut running, &mut crashed);
                }
                let pid = unsafe { libc::fork() };
                assert!(pid >= 0, "fork failed");
                if pid == 0 {
                    let out = &mut res[slot * SIM_W..(slot + 1) * SIM_W];
                    out[0] = e.id as f64;
                    out[1] = s as f64;
                    let ok = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
                        let mut tmp = [f64::NAN; SIM_W];
                        tmp[E4_0..].fill(0.0);
                        let opts = RunOpts { e4: (s as usize) < seeds, place: !no_order };
                        run_child(&mut sim, &bg, agents.as_ref(), e, s, opts, &mut tmp);
                        tmp
                    }));
                    match ok {
                        Ok(tmp) => {
                            out[3..].copy_from_slice(&tmp[3..]);
                            out[2] = 1.0;
                            unsafe { libc::_exit(0) };
                        }
                        Err(_) => {
                            out[2] = 2.0;
                            unsafe { libc::_exit(3) };
                        }
                    }
                }
                running += 1;
                slot += 1;
                while reap(false, &mut running, &mut crashed) {}
            }
            if e.id / n_shard % 100 == 99 {
                eprintln!(
                    "{sym} {date} shard {shard}/{n_shard}: entry {} / {}, {slot} / {n_runs} runs, {:.0} s",
                    e.id + 1,
                    es.len(),
                    t_sim.elapsed().as_secs_f64()
                );
            }
        }
        while running > 0 {
            reap(true, &mut running, &mut crashed);
        }
        let mut e4s = vec![0.0; E4_NB * E4_NS];
        let mut tab = Vec::with_capacity(n_runs * E4_0);
        let mut bad = 0;
        for r in 0..n_runs {
            let row = &res[r * SIM_W..(r + 1) * SIM_W];
            if row[2] != 1.0 {
                bad += 1;
            }
            if row[2] == 1.0 && (row[1] as usize) < seeds {
                for (k, x) in row[E4_0..].iter().enumerate() {
                    e4s[k] += x;
                }
            }
            tab.extend_from_slice(&row[..E4_0]);
        }
        write_npy(&stem.with_extension("sim.npy"), n_runs, E4_0, &tab);
        let o = summary.as_object_mut().unwrap();
        o.insert("n_runs".into(), n_runs.into());
        o.insert("failed_runs".into(), bad.into());
        o.insert("crashed_children".into(), crashed.into());
        o.insert("e4_sim".into(), serde_json::json!(e4s));
        o.insert("sim_s".into(), t_sim.elapsed().as_secs_f64().into());
        o.insert("procs".into(), procs.into());
        o.insert("shard".into(), serde_json::json!([shard, n_shard]));
        o.insert("seeds".into(), seeds.into());
        o.insert("seeds_sub".into(), seeds_sub.into());
        o.insert("agents".into(), opt("--agents").into());
        o.insert("no_order".into(), no_order.into());
        o.insert("warm_model_stats".into(), serde_json::to_value(&*stats.borrow()).unwrap());
        assert!(running == 0 && runs.len() == n_runs);
    }
    summary.as_object_mut().unwrap().insert("seconds".into(), t0.elapsed().as_secs_f64().into());
    std::fs::write(stem.with_extension("json"), serde_json::to_string(&summary).unwrap()).unwrap();
    println!(
        "{{\"symbol\": \"{sym}\", \"date\": \"{date}\", \"entries\": {}, \"runs\": {}, \"failed\": {}, \"seconds\": {:.1}}}",
        es.len(),
        summary["n_runs"],
        summary["failed_runs"],
        t0.elapsed().as_secs_f64()
    );
}
