//! Market-data publisher (`software_architecture.md` §3–4, `strategy_interface.md` §3).
//!
//! * **Input:** the engine's public events (`Event::Md*`) of one inbound message, called a *batch*. All events of a
//!   batch share the engine timestamp, like one ITCH / MDP packet.
//! * **Output:** one message list per subscription level:
//!   * `Mbo`: order-level pass-through with anonymous order ids and hidden-trade prints (ITCH-like);
//!   * `Mbp{depth}`: trade prints, then level updates for the top `depth` levels, computed once per batch (CME
//!     MDP3-like). A price that leaves the window is sent with quantity 0;
//!   * `L1`: trade prints, then the best bid and offer when it changed;
//!   * `Snapshot{depth, every_ns}`: trade prints and session changes live, plus a full top-`depth` snapshot every
//!     `every_ns` (the kernel schedules the snapshots).
//! * **Firewall by construction.** This crate depends on `mscl-core` only. Its `PublicBook` is rebuilt from public
//!   events, so nothing here can expose hidden orders, owners or the engine's internal state.
//! * **Public order ids.** The engine numbers orders with one counter shared by every participant, hidden orders
//!   included; gaps between ids would tell a subscriber how many orders it did not see. Everything published carries
//!   a keyed pseudo-random permutation of the engine id instead (`PublicIds`; Stage 8 increment 2).
//! * **Subscriber side.** `LocalBook` is what a strategy sees: the same reconstruction, applied to the messages
//!   delivered to it after its feed latency.

use mscl_core::*;
use rustc_hash::FxHashMap;
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;
use std::rc::Rc;

/// Data subscription of one subscriber (observation level, I-02).
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "level")]
pub enum Subscription {
    /// Session messages only.
    None,
    L1,
    Mbp {
        depth: u16,
    },
    Mbo,
    Snapshot {
        depth: u16,
        every_ns: TsNs,
    },
}

/// One level: price, displayed quantity, number of displayed orders.
pub type LevelQ = (Price, Qty, u32);

/// Best bid and best offer (price, displayed quantity); `None` = empty side.
pub type Bbo = (Option<(Price, Qty)>, Option<(Price, Qty)>);

/// A message on the simulated feed. Order ids are the engine's anonymous ids; nothing identifies an owner.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "m")]
pub enum MdMsg {
    /// MBO: a displayed order (or a reserve refresh tranche) joined the tail of its price level.
    Add {
        id: OrderId,
        side: Side,
        price: Price,
        qty: Qty,
    },
    /// MBO: a displayed resting order executed (this is also the trade print on an MBO feed).
    Execute {
        id: OrderId,
        side: Side,
        price: Price,
        qty: Qty,
        trade: TradeId,
    },
    /// MBO: displayed quantity reduced without a trade.
    Reduce {
        id: OrderId,
        side: Side,
        price: Price,
        qty: Qty,
    },
    /// MBO: order removed from the visible book.
    Delete {
        id: OrderId,
        side: Side,
        price: Price,
    },
    /// Trade print. `side` is the resting side (the aggressor is the other side). `hidden`: executed against
    /// non-displayed interest (ITCH `P`). MBO subscribers get only the hidden prints (displayed ones are `Execute`).
    Trade {
        side: Side,
        price: Price,
        qty: Qty,
        trade: TradeId,
        hidden: bool,
    },
    Session {
        state: SessionState,
    },
    /// MBP: new state of one price level in the subscriber's window; `qty` 0 = the price left the window.
    Level {
        side: Side,
        price: Price,
        qty: Qty,
        count: u32,
    },
    /// L1: best bid and offer after the batch (`None` = empty side).
    Bbo {
        bid: Option<(Price, Qty)>,
        ask: Option<(Price, Qty)>,
    },
    /// Periodic top-N snapshot, best first.
    Snapshot {
        bids: Vec<LevelQ>,
        asks: Vec<LevelQ>,
    },
}

/// One public order as seen on the feed.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct PubOrder {
    side: Side,
    price: Price,
    qty: Qty,
    /// Arrival rank on the feed (queue order as an outside observer can infer it).
    rank: u64,
}

#[derive(Clone, Debug, Default, PartialEq, Eq)]
struct PubLevel {
    qty: Qty,
    /// rank → id, in feed arrival order.
    orders: BTreeMap<u64, OrderId>,
}

/// Visible order book reconstructed from MBO messages only.
#[derive(Clone, Debug, Default)]
pub struct PublicBook {
    orders: FxHashMap<OrderId, PubOrder>,
    levels: [BTreeMap<Price, PubLevel>; 2],
    rank: u64,
    session: Option<SessionState>,
    /// Messages inconsistent with the reconstruction (unknown id, size above resting). Must stay 0.
    pub anomalies: u64,
}

impl PartialEq for PublicBook {
    fn eq(&self, o: &Self) -> bool {
        self.levels == o.levels && self.session == o.session
    }
}

impl PublicBook {
    pub fn new() -> Self {
        Self::default()
    }

    fn add(&mut self, id: OrderId, side: Side, price: Price, qty: Qty) {
        if qty == 0 || self.orders.contains_key(&id) {
            self.anomalies += 1;
            return;
        }
        self.rank += 1;
        self.orders.insert(id, PubOrder { side, price, qty, rank: self.rank });
        let l = self.levels[side.idx()].entry(price).or_default();
        l.qty += qty;
        l.orders.insert(self.rank, id);
    }

    /// Remove `qty` from order `id` (all of it when `qty` is None); drop the order when nothing is left.
    fn take(&mut self, id: OrderId, qty: Option<Qty>) {
        let Some(o) = self.orders.get_mut(&id) else {
            self.anomalies += 1;
            return;
        };
        let q = qty.unwrap_or(o.qty);
        if q > o.qty {
            self.anomalies += 1;
        }
        let q = q.min(o.qty);
        o.qty -= q;
        let (side, price, rank, left) = (o.side, o.price, o.rank, o.qty);
        let lv = self.levels[side.idx()].get_mut(&price).expect("level of a live order");
        lv.qty -= q;
        if left == 0 {
            lv.orders.remove(&rank);
            self.orders.remove(&id);
            if lv.orders.is_empty() {
                self.levels[side.idx()].remove(&price);
            }
        }
    }

    /// Apply one MBO message; non-book messages (trades, levels, BBO, snapshots) are ignored, sessions recorded.
    pub fn apply(&mut self, m: &MdMsg) {
        match *m {
            MdMsg::Add { id, side, price, qty } => self.add(id, side, price, qty),
            MdMsg::Execute { id, qty, .. } | MdMsg::Reduce { id, qty, .. } => self.take(id, Some(qty)),
            MdMsg::Delete { id, .. } => self.take(id, None),
            MdMsg::Session { state } => self.session = Some(state),
            _ => {}
        }
    }

    pub fn session(&self) -> Option<SessionState> {
        self.session
    }
    pub fn n_orders(&self) -> usize {
        self.orders.len()
    }
    /// Displayed quantity of a visible order.
    pub fn order_qty(&self, id: OrderId) -> Option<Qty> {
        self.orders.get(&id).map(|o| o.qty)
    }

    fn iter_side(&self, side: Side) -> Box<dyn Iterator<Item = (&Price, &PubLevel)> + '_> {
        match side {
            Side::Buy => Box::new(self.levels[0].iter().rev()),
            Side::Sell => Box::new(self.levels[1].iter()),
        }
    }

    pub fn best(&self, side: Side) -> Option<(Price, Qty)> {
        self.iter_side(side).next().map(|(p, l)| (*p, l.qty))
    }

    /// Top `n` levels from the best: (price, displayed qty, number of orders).
    pub fn top(&self, side: Side, n: usize, out: &mut Vec<LevelQ>) {
        out.clear();
        out.extend(self.iter_side(side).take(n).map(|(p, l)| (*p, l.qty, l.orders.len() as u32)));
    }

    /// Visible orders at (side, price) in feed arrival order: (id, displayed qty).
    pub fn orders_at(&self, side: Side, price: Price) -> Vec<(OrderId, Qty)> {
        self.levels[side.idx()]
            .get(&price)
            .map(|l| l.orders.values().map(|id| (*id, self.orders[id].qty)).collect())
            .unwrap_or_default()
    }

    /// All levels of one side, best first.
    pub fn all_levels(&self, side: Side) -> Vec<LevelQ> {
        let mut v = Vec::new();
        self.top(side, usize::MAX, &mut v);
        v
    }

    /// Levels of one side from the best outward, without allocating: (price, displayed qty, number of orders).
    pub fn levels_iter(&self, side: Side) -> impl Iterator<Item = LevelQ> + '_ {
        self.iter_side(side).map(|(p, l)| (*p, l.qty, l.orders.len() as u32))
    }

    /// Displayed quantity at one price (0 when the level is empty).
    pub fn level_qty(&self, side: Side, price: Price) -> Qty {
        self.levels[side.idx()].get(&price).map_or(0, |l| l.qty)
    }

    /// A visible order: (side, price, displayed qty).
    pub fn order(&self, id: OrderId) -> Option<(Side, Price, Qty)> {
        self.orders.get(&id).map(|o| (o.side, o.price, o.qty))
    }

    /// Queue position of a visible order in feed arrival order: (displayed qty ahead, orders ahead, level qty,
    /// orders at the level). The level totals include the order itself.
    pub fn queue_position(&self, id: OrderId) -> Option<(Qty, u32, Qty, u32)> {
        let o = self.orders.get(&id)?;
        let l = self.levels[o.side.idx()].get(&o.price)?;
        let (mut q, mut n) = (0, 0u32);
        for oid in l.orders.range(..o.rank).map(|(_, id)| id) {
            q += self.orders[oid].qty;
            n += 1;
        }
        Some((q, n, l.qty, l.orders.len() as u32))
    }
}

/// Translate one engine event into its MBO feed message (None for private events).
pub fn mbo_of(ev: &Event) -> Option<MdMsg> {
    Some(match *ev {
        Event::MdAdd { id, side, price, qty } => MdMsg::Add { id, side, price, qty },
        Event::MdExecute { id, side, price, qty, trade } => MdMsg::Execute { id, side, price, qty, trade },
        Event::MdReduce { id, side, price, qty } => MdMsg::Reduce { id, side, price, qty },
        Event::MdDelete { id, side, price } => MdMsg::Delete { id, side, price },
        Event::MdHiddenTrade { side, price, qty, trade } => MdMsg::Trade { side, price, qty, trade, hidden: true },
        Event::MdSession { state } => MdMsg::Session { state },
        _ => return None,
    })
}

/// The per-level message lists of one batch. Lists are shared (`Rc`) among subscribers of the same level.
#[derive(Clone, Debug)]
pub struct Batch {
    /// Feed sequence number of the batch (1, 2, …), like a MoldUDP64 packet sequence.
    pub id: u64,
    pub ts: TsNs,
    pub mbo: Rc<[MdMsg]>,
    /// Trade prints and session messages only (snapshot subscribers; also the head of L1 / MBP lists).
    pub trades: Rc<[MdMsg]>,
    pub l1: Rc<[MdMsg]>,
    /// (depth, list) for each registered MBP depth.
    pub mbp: Vec<(u16, Rc<[MdMsg]>)>,
}

impl Batch {
    /// Messages for a subscription; empty when the batch carries nothing for that level.
    pub fn for_sub(&self, s: &Subscription) -> Option<Rc<[MdMsg]>> {
        let v = match s {
            Subscription::None => {
                let only_session: Vec<MdMsg> =
                    self.trades.iter().filter(|m| matches!(m, MdMsg::Session { .. })).cloned().collect();
                Rc::from(only_session)
            }
            Subscription::L1 => self.l1.clone(),
            Subscription::Mbo => self.mbo.clone(),
            Subscription::Snapshot { .. } => self.trades.clone(),
            Subscription::Mbp { depth } => {
                self.mbp.iter().find(|(d, _)| d == depth).map(|(_, v)| v.clone()).expect("depth registered")
            }
        };
        (!v.is_empty()).then_some(v)
    }
}

/// Order ids as subscribers see them: a keyed pseudo-random permutation of the engine's ids below `SEED_ID_BASE`
/// (8-round Feistel network on 62 bits, cycle-walked so that 0 is never produced); seed ids and 0 are unchanged.
///
/// Why: the engine numbers every order from one counter (backgrounds and strategies, hidden orders included), so the
/// difference between two published ids would count the orders a subscriber never saw, hidden ones among them (found
/// by the T-19 audit). A real venue numbers orders across thousands of symbols, so one symbol's gaps carry next to
/// no information; the permutation removes it entirely. Ids remain unique and stable for the life of an order;
/// queue order is the feed arrival order, not the id. Without a key (`PublicIds::default()`) ids are unchanged.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct PublicIds {
    key: Option<[u64; 2]>,
}

const ID_BITS: u32 = 62;
const HALF: u32 = ID_BITS / 2;
const HALF_MASK: u64 = (1 << HALF) - 1;
const ROUNDS: u64 = 8;

fn mix64(mut z: u64) -> u64 {
    z = (z ^ (z >> 30)).wrapping_mul(0xbf58_476d_1ce4_e5b9);
    z = (z ^ (z >> 27)).wrapping_mul(0x94d0_49bb_1331_11eb);
    z ^ (z >> 31)
}

impl PublicIds {
    pub fn keyed(key: [u64; 2]) -> Self {
        PublicIds { key: Some(key) }
    }

    pub fn is_keyed(&self) -> bool {
        self.key.is_some()
    }

    fn round(k: [u64; 2], r: u64, x: u64) -> u64 {
        mix64(x ^ k[(r & 1) as usize].rotate_left(8 * r as u32) ^ r.wrapping_mul(0x9e37_79b9_7f4a_7c15)) & HALF_MASK
    }

    fn forward(k: [u64; 2], x: u64) -> u64 {
        let (mut l, mut r) = (x >> HALF, x & HALF_MASK);
        for i in 0..ROUNDS {
            (l, r) = (r, l ^ Self::round(k, i, r));
        }
        (l << HALF) | r
    }

    fn backward(k: [u64; 2], y: u64) -> u64 {
        let (mut l, mut r) = (y >> HALF, y & HALF_MASK);
        for i in (0..ROUNDS).rev() {
            (l, r) = (r ^ Self::round(k, i, l), l);
        }
        (l << HALF) | r
    }

    /// Engine id → public id.
    pub fn map(&self, id: OrderId) -> OrderId {
        match self.key {
            Some(k) if id != 0 && id < SEED_ID_BASE => {
                let mut y = Self::forward(k, id);
                while y == 0 {
                    y = Self::forward(k, y);
                }
                y
            }
            _ => id,
        }
    }

    /// Public id → engine id (analysis and tests; strategies have no key).
    pub fn unmap(&self, id: OrderId) -> OrderId {
        match self.key {
            Some(k) if id != 0 && id < SEED_ID_BASE => {
                let mut x = Self::backward(k, id);
                while x == 0 {
                    x = Self::backward(k, x);
                }
                x
            }
            _ => id,
        }
    }

    /// The same message with public ids.
    pub fn apply(&self, m: MdMsg) -> MdMsg {
        if self.key.is_none() {
            return m;
        }
        match m {
            MdMsg::Add { id, side, price, qty } => MdMsg::Add { id: self.map(id), side, price, qty },
            MdMsg::Execute { id, side, price, qty, trade } => {
                MdMsg::Execute { id: self.map(id), side, price, qty, trade }
            }
            MdMsg::Reduce { id, side, price, qty } => MdMsg::Reduce { id: self.map(id), side, price, qty },
            MdMsg::Delete { id, side, price } => MdMsg::Delete { id: self.map(id), side, price },
            m => m,
        }
    }
}

/// Builds the feed from engine batches.
#[derive(Default)]
pub struct Publisher {
    ids: PublicIds,
    book: PublicBook,
    /// Registered MBP depths with the last published window per side.
    mbp: Vec<(u16, [Vec<LevelQ>; 2])>,
    bbo: Bbo,
    next_id: u64,
    scratch: Vec<LevelQ>,
}

impl Publisher {
    pub fn new() -> Self {
        Self::default()
    }

    /// Publish public order ids (`PublicIds`) from now on; set before the first batch.
    pub fn set_public_ids(&mut self, ids: PublicIds) {
        assert_eq!(self.next_id, 0, "public ids must be set before the first batch");
        self.ids = ids;
    }

    pub fn public_ids(&self) -> PublicIds {
        self.ids
    }

    /// Make sure batches carry lists for this subscription.
    pub fn register(&mut self, s: &Subscription) {
        if let Subscription::Mbp { depth } = *s {
            assert!(depth > 0, "MBP depth must be positive");
            if !self.mbp.iter().any(|(d, _)| *d == depth) {
                let mut w: [Vec<LevelQ>; 2] = Default::default();
                self.book.top(Side::Buy, depth as usize, &mut w[0]);
                self.book.top(Side::Sell, depth as usize, &mut w[1]);
                self.mbp.push((depth, w));
            }
        }
    }

    /// The publisher's reconstruction of the visible book (equal to every zero-latency MBO subscriber's).
    pub fn book(&self) -> &PublicBook {
        &self.book
    }

    pub fn batches(&self) -> u64 {
        self.next_id
    }

    /// Publish the public events of one engine batch. Returns None when the batch has no public event.
    pub fn publish(&mut self, ts: TsNs, evs: &[Envelope]) -> Option<Batch> {
        let mut mbo = Vec::new();
        let mut trades = Vec::new();
        for e in evs {
            if let Event::MdExecute { side, price, qty, trade, .. } = e.ev {
                trades.push(MdMsg::Trade { side, price, qty, trade, hidden: false });
            }
            if let Some(m) = mbo_of(&e.ev).map(|m| self.ids.apply(m)) {
                if matches!(m, MdMsg::Trade { .. } | MdMsg::Session { .. }) {
                    trades.push(m.clone());
                }
                self.book.apply(&m);
                mbo.push(m);
            }
        }
        if mbo.is_empty() {
            return None;
        }
        // L1
        let bbo = (self.book.best(Side::Buy), self.book.best(Side::Sell));
        let mut l1 = trades.clone();
        if bbo != self.bbo {
            self.bbo = bbo;
            l1.push(MdMsg::Bbo { bid: bbo.0, ask: bbo.1 });
        }
        // MBP-N: diff of the top-N window per side
        let mut mbp = Vec::with_capacity(self.mbp.len());
        for (depth, prev) in self.mbp.iter_mut() {
            let mut out = trades.clone();
            for side in [Side::Buy, Side::Sell] {
                self.book.top(side, *depth as usize, &mut self.scratch);
                let old = &prev[side.idx()];
                for &(p, q, c) in &self.scratch {
                    if !old.contains(&(p, q, c)) {
                        out.push(MdMsg::Level { side, price: p, qty: q, count: c });
                    }
                }
                for &(p, _, _) in old {
                    if !self.scratch.iter().any(|&(np, _, _)| np == p) {
                        out.push(MdMsg::Level { side, price: p, qty: 0, count: 0 });
                    }
                }
                std::mem::swap(&mut prev[side.idx()], &mut self.scratch);
            }
            mbp.push((*depth, Rc::from(out)));
        }
        self.next_id += 1;
        Some(Batch { id: self.next_id, ts, mbo: Rc::from(mbo), trades: Rc::from(trades), l1: Rc::from(l1), mbp })
    }

    /// What a subscriber joining now receives to start its view (like Nasdaq's Glimpse service): the session state,
    /// then MBO: every visible order as an `Add`, level by level, in queue order; MBP-N: the window's levels;
    /// L1: the BBO; snapshot subscribers: a snapshot. Applied to an empty `LocalBook`, it reproduces the
    /// publisher's current view for that subscription.
    pub fn glimpse(&self, sub: &Subscription) -> Vec<MdMsg> {
        let mut v = Vec::new();
        if let Some(state) = self.book.session() {
            v.push(MdMsg::Session { state });
        }
        match *sub {
            Subscription::None => {}
            Subscription::Mbo => {
                for side in [Side::Buy, Side::Sell] {
                    for (p, _, _) in self.book.all_levels(side) {
                        for (id, qty) in self.book.orders_at(side, p) {
                            v.push(MdMsg::Add { id, side, price: p, qty });
                        }
                    }
                }
            }
            Subscription::L1 => v.push(MdMsg::Bbo { bid: self.book.best(Side::Buy), ask: self.book.best(Side::Sell) }),
            Subscription::Mbp { depth } => {
                let mut w = Vec::new();
                for side in [Side::Buy, Side::Sell] {
                    self.book.top(side, depth as usize, &mut w);
                    v.extend(w.iter().map(|&(price, qty, count)| MdMsg::Level { side, price, qty, count }));
                }
            }
            Subscription::Snapshot { depth, .. } => v.push(self.snapshot(depth)),
        }
        v
    }

    /// Top-`depth` snapshot of the visible book now.
    pub fn snapshot(&self, depth: u16) -> MdMsg {
        let (mut bids, mut asks) = (Vec::new(), Vec::new());
        self.book.top(Side::Buy, depth as usize, &mut bids);
        self.book.top(Side::Sell, depth as usize, &mut asks);
        MdMsg::Snapshot { bids, asks }
    }
}

/// A subscriber's view of the market, built only from the messages delivered to it.
#[derive(Clone, Debug)]
pub struct LocalBook {
    sub: Subscription,
    mbo: PublicBook,
    levels: [BTreeMap<Price, (Qty, u32)>; 2],
    bbo: Bbo,
    session: Option<SessionState>,
    last_trade: Option<(Price, Qty)>,
    /// Feed sequence number of the last delivered batch (0 = none yet).
    pub feed_seq: u64,
}

impl LocalBook {
    pub fn new(sub: Subscription) -> Self {
        LocalBook {
            sub,
            mbo: PublicBook::new(),
            levels: Default::default(),
            bbo: (None, None),
            session: None,
            last_trade: None,
            feed_seq: 0,
        }
    }

    pub fn subscription(&self) -> Subscription {
        self.sub
    }

    pub fn apply(&mut self, m: &MdMsg) {
        match m {
            MdMsg::Session { state } => {
                self.session = Some(*state);
                self.mbo.apply(m);
            }
            MdMsg::Trade { price, qty, .. } | MdMsg::Execute { price, qty, .. } => {
                self.last_trade = Some((*price, *qty));
                self.mbo.apply(m);
            }
            MdMsg::Add { .. } | MdMsg::Reduce { .. } | MdMsg::Delete { .. } => self.mbo.apply(m),
            MdMsg::Level { side, price, qty, count } => {
                let l = &mut self.levels[side.idx()];
                if *qty == 0 {
                    l.remove(price);
                } else {
                    l.insert(*price, (*qty, *count));
                }
            }
            MdMsg::Bbo { bid, ask } => self.bbo = (*bid, *ask),
            MdMsg::Snapshot { bids, asks } => {
                for (side, v) in [(Side::Buy, bids), (Side::Sell, asks)] {
                    let l = &mut self.levels[side.idx()];
                    l.clear();
                    l.extend(v.iter().map(|&(p, q, c)| (p, (q, c))));
                }
            }
        }
    }

    pub fn session(&self) -> Option<SessionState> {
        self.session
    }
    pub fn last_trade(&self) -> Option<(Price, Qty)> {
        self.last_trade
    }

    /// Best price and displayed size on `side`, as known to this subscriber.
    pub fn best(&self, side: Side) -> Option<(Price, Qty)> {
        match self.sub {
            Subscription::Mbo => self.mbo.best(side),
            Subscription::L1 => [self.bbo.0, self.bbo.1][side.idx()],
            Subscription::Mbp { .. } | Subscription::Snapshot { .. } => {
                let l = &self.levels[side.idx()];
                let e = match side {
                    Side::Buy => l.iter().next_back(),
                    Side::Sell => l.iter().next(),
                };
                e.map(|(p, (q, _))| (*p, *q))
            }
            Subscription::None => None,
        }
    }

    /// Up to `n` known levels from the best (L1: at most one).
    pub fn levels(&self, side: Side, n: usize) -> Vec<LevelQ> {
        match self.sub {
            Subscription::Mbo => {
                let mut v = Vec::new();
                self.mbo.top(side, n, &mut v);
                v
            }
            Subscription::L1 => self.best(side).map(|(p, q)| vec![(p, q, 0)]).unwrap_or_default(),
            Subscription::Mbp { .. } | Subscription::Snapshot { .. } => {
                let l = &self.levels[side.idx()];
                let it: Box<dyn Iterator<Item = _>> = match side {
                    Side::Buy => Box::new(l.iter().rev()),
                    Side::Sell => Box::new(l.iter()),
                };
                it.take(n).map(|(p, (q, c))| (*p, *q, *c)).collect()
            }
            Subscription::None => Vec::new(),
        }
    }

    /// MBO only: visible orders at a price in feed arrival order (the subscriber's own queue-position estimate).
    pub fn orders_at(&self, side: Side, price: Price) -> Vec<(OrderId, Qty)> {
        match self.sub {
            Subscription::Mbo => self.mbo.orders_at(side, price),
            _ => Vec::new(),
        }
    }

    /// MBO only: the full reconstruction.
    pub fn mbo_book(&self) -> Option<&PublicBook> {
        (self.sub == Subscription::Mbo).then_some(&self.mbo)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn env(ev: Event) -> Envelope {
        Envelope { ts: 1, seq: 1, ev }
    }

    #[test]
    fn mbp_window_exit_and_entry() {
        let mut p = Publisher::new();
        let sub = Subscription::Mbp { depth: 2 };
        p.register(&sub);
        let mut lb = LocalBook::new(sub);
        let adds = [(1, 100), (2, 99), (3, 98)];
        for (id, px) in adds {
            let b = p.publish(1, &[env(Event::MdAdd { id, side: Side::Buy, price: px, qty: 10 })]).unwrap();
            for m in b.for_sub(&sub).unwrap_or_else(|| Rc::from(vec![])).iter() {
                lb.apply(m);
            }
        }
        assert_eq!(lb.levels(Side::Buy, 5), vec![(100, 10, 1), (99, 10, 1)]);
        // removing the best pulls 98 into the window
        let b = p.publish(2, &[env(Event::MdDelete { id: 1, side: Side::Buy, price: 100 })]).unwrap();
        for m in b.for_sub(&sub).unwrap().iter() {
            lb.apply(m);
        }
        assert_eq!(lb.levels(Side::Buy, 5), vec![(99, 10, 1), (98, 10, 1)]);
        // adding a better price pushes 98 out (sent with qty 0)
        let b = p.publish(3, &[env(Event::MdAdd { id: 4, side: Side::Buy, price: 101, qty: 5 })]).unwrap();
        assert!(b.for_sub(&sub).unwrap().contains(&MdMsg::Level { side: Side::Buy, price: 98, qty: 0, count: 0 }));
        for m in b.for_sub(&sub).unwrap().iter() {
            lb.apply(m);
        }
        assert_eq!(lb.levels(Side::Buy, 5), vec![(101, 5, 1), (99, 10, 1)]);
    }

    #[test]
    fn execute_to_zero_removes_and_refresh_readds_at_tail() {
        let mut b = PublicBook::new();
        b.apply(&MdMsg::Add { id: 1, side: Side::Sell, price: 50, qty: 10 });
        b.apply(&MdMsg::Add { id: 2, side: Side::Sell, price: 50, qty: 7 });
        b.apply(&MdMsg::Execute { id: 1, side: Side::Sell, price: 50, qty: 10, trade: 1 });
        b.apply(&MdMsg::Add { id: 1, side: Side::Sell, price: 50, qty: 10 }); // reserve refresh, same id, tail
        assert_eq!(b.orders_at(Side::Sell, 50), vec![(2, 7), (1, 10)]);
        assert_eq!(b.best(Side::Sell), Some((50, 17)));
        assert_eq!(b.anomalies, 0);
    }

    #[test]
    fn glimpse_reproduces_the_publisher_view() {
        let mut p = Publisher::new();
        let subs = [Subscription::Mbo, Subscription::L1, Subscription::Mbp { depth: 2 }];
        for s in &subs {
            p.register(s);
        }
        let evs = [
            Event::MdAdd { id: 1, side: Side::Buy, price: 100, qty: 10 },
            Event::MdAdd { id: 2, side: Side::Buy, price: 100, qty: 5 },
            Event::MdAdd { id: 3, side: Side::Buy, price: 99, qty: 7 },
            Event::MdAdd { id: 4, side: Side::Buy, price: 98, qty: 7 },
            Event::MdAdd { id: 5, side: Side::Sell, price: 101, qty: 3 },
            Event::MdSession { state: SessionState::Continuous },
        ];
        for e in evs {
            p.publish(1, &[env(e)]);
        }
        let mut full = LocalBook::new(Subscription::Mbo);
        for m in p.glimpse(&Subscription::Mbo) {
            full.apply(&m);
        }
        assert_eq!(full.mbo_book().unwrap(), p.book());
        assert_eq!(full.orders_at(Side::Buy, 100), vec![(1, 10), (2, 5)]);
        assert_eq!(full.session(), Some(SessionState::Continuous));
        let mut mbp = LocalBook::new(Subscription::Mbp { depth: 2 });
        for m in p.glimpse(&Subscription::Mbp { depth: 2 }) {
            mbp.apply(&m);
        }
        assert_eq!(mbp.levels(Side::Buy, 9), vec![(100, 15, 2), (99, 7, 1)]);
        let mut l1 = LocalBook::new(Subscription::L1);
        for m in p.glimpse(&Subscription::L1) {
            l1.apply(&m);
        }
        assert_eq!((l1.best(Side::Buy), l1.best(Side::Sell)), (Some((100, 15)), Some((101, 3))));
    }

    #[test]
    fn no_public_event_no_batch() {
        let mut p = Publisher::new();
        assert!(p.publish(1, &[env(Event::Ack { id: 1, owner: 1 })]).is_none());
        assert_eq!(p.batches(), 0);
    }

    /// Public ids: a bijection on [1, 2^62) with an exact inverse; 0 and seed ids unchanged; no key = identity;
    /// consecutive engine ids give unrelated public ids (no order, no gaps to count).
    #[test]
    fn public_ids_are_a_keyed_permutation() {
        let p = PublicIds::keyed([0x1234_5678_9abc_def0, 0x0fed_cba9_8765_4321]);
        let mut seen = rustc_hash::FxHashSet::default();
        let mut up = 0;
        let mut prev = 0;
        for id in 1..200_000u64 {
            let y = p.map(id);
            assert!(y != 0 && y < SEED_ID_BASE);
            assert_eq!(p.unmap(y), id);
            assert!(seen.insert(y), "collision at {id}");
            up += (y > prev) as u32;
            prev = y;
        }
        let frac = up as f64 / 199_999.0;
        assert!((frac - 0.5).abs() < 0.01, "public ids are ordered: {frac}");
        // nearby engine ids (an id shifted by a few hidden orders) give unrelated public ids: |difference| < 2^40
        // has probability 2^-21 for unrelated values, so ~0.1 expected here
        for k in [1, 37, 1_000] {
            let close = (1..200_000u64).filter(|&n| p.map(n).abs_diff(p.map(n + k)) < 1 << 40).count();
            assert!(close <= 3, "shift {k}: {close} close pairs");
        }
        for id in [SEED_ID_BASE - 1, 1 << 61, 7] {
            assert_eq!(p.unmap(p.map(id)), id);
        }
        assert_eq!(p.map(0), 0);
        assert_eq!(p.map(SEED_ID_BASE + 5), SEED_ID_BASE + 5);
        assert_eq!(PublicIds::default().map(42), 42);
        assert_ne!(PublicIds::keyed([1, 2]).map(42), PublicIds::keyed([1, 3]).map(42));
        // messages: only the id changes
        let m = MdMsg::Execute { id: 9, side: Side::Buy, price: 100, qty: 5, trade: 3 };
        assert_eq!(p.apply(m), MdMsg::Execute { id: p.map(9), side: Side::Buy, price: 100, qty: 5, trade: 3 });
    }
}
