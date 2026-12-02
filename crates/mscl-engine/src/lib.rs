//! Deterministic matching engine (`matching_engine_specification.md`).
//!
//! The engine is a pure function of (profile, book state, inbound message): `process` consumes one inbound message
//! and returns the resulting outbound events, each stamped with the message time and a consecutive engine sequence
//! number. There is no clock, randomness, I/O or participant access in here (guarantees 1–5 of the spec).
//!
//! Two entry points:
//! * `process` — matching mode (strategies and the background population send orders; the engine matches them);
//! * `replay` — replay mode M1 (`simulator_architecture.md` §3): already-matched real messages (LOBSTER / ITCH
//!   semantics) are applied by order id, so the book can be checked against published snapshots (RC-1, RC-2).
//!
//! Event order per inbound message (shared contract with the Python reference engine):
//! * new order: `Reject` | (`Ack`, then per match [`MdExecute`|`MdHiddenTrade`, resting `Fill`, aggressor `Fill`,
//!   optional reserve-refresh `MdAdd`], then `MdAdd` (rests) | `Expired` (IOC / market remainder));
//! * cancels and expiries: private report first, then the public `MdDelete` / `MdReduce`.

pub mod testgen;

use mscl_book::{Book, Node};
use mscl_core::*;
use mscl_profile::{Profile, StpMode};
use rustc_hash::FxHashMap;
use serde::Serialize;

/// Replay-mode messages: real, already-matched order-book events (LOBSTER types 1–5).
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
pub enum ReplayMsg {
    /// Type 1: a new displayed order came to rest (it did not trade on arrival).
    Add { id: OrderId, side: Side, price: Price, qty: Qty },
    /// Type 2: partial cancellation (keeps priority).
    Reduce { id: OrderId, side: Side, price: Price, qty: Qty },
    /// Type 3: deletion; `qty` = remaining size deleted.
    Delete { id: OrderId, side: Side, price: Price, qty: Qty },
    /// Type 4: execution of a resting visible order (by id, not by priority).
    Execute { id: OrderId, side: Side, price: Price, qty: Qty },
    /// Type 5: execution against hidden interest (no visible book change).
    HiddenTrade { side: Side, price: Price, qty: Qty },
    /// Types 6, 7 and anything without a book effect.
    Nop,
}

#[derive(Clone, Debug, Default, Serialize)]
pub struct EngineStats {
    pub inbound: u64,
    pub events: u64,
    pub trades: u64,
    pub rejects: u64,
    /// Replay: volume and orders synthesised for unknown (pre-data) order ids.
    pub seeded_qty: u64,
    pub seed_orders: u64,
    /// Replay: messages inconsistent with the book (size larger than resting, side / price mismatch, duplicate add).
    pub replay_anomalies: u64,
    /// M2 (`replay_m2`): real execution volume redirected to simulated orders with priority over the target.
    pub m2_redirected_qty: u64,
    /// M2: real execution volume above what was left of a consumed order, moved to the next order in the queue.
    pub m2_excess_moved_qty: u64,
    /// M2: such volume dropped because the level was empty.
    pub m2_excess_dropped_qty: u64,
    /// M2: real cancels / deletes of orders already consumed (dropped), and cancelled shares no longer resting.
    pub m2_cancels_dropped: u64,
    pub m2_cancel_qty_dropped: u64,
    /// M2: simulated volume left on a real order when the real stream ended it (removed with the order).
    pub m2_phantom_removed_qty: u64,
    /// M2: real adds that crossed resting simulated liquidity, and the volume they executed against it.
    pub m2_crossing_adds: u64,
    pub m2_crossing_qty: u64,
}

pub struct Engine {
    profile: Profile,
    book: Book,
    session: SessionState,
    band_lo: Option<Price>,
    band_hi: Option<Price>,
    seq: Seq,
    trade_id: TradeId,
    entry: i64,
    seed_entry: i64,
    seed_id: OrderId,
    /// Finished order ids → owner (for `TooLate` answers and duplicate-id rejection).
    done: FxHashMap<OrderId, OwnerId>,
    /// M2: remaining size of each live real order according to the real stream.
    real_left: FxHashMap<OrderId, Qty>,
    ts: TsNs,
    out: Vec<Envelope>,
    pub stats: EngineStats,
}

/// The incoming order while it is being matched.
struct Aggr {
    id: OrderId,
    owner: OwnerId,
    side: Side,
    limit: Price,
    rem: Qty,
    stp: Option<u32>,
}

impl Engine {
    pub fn new(profile: Profile) -> Self {
        profile.validate().expect("invalid profile");
        let session = if profile.start_open { SessionState::Continuous } else { SessionState::Closed };
        Engine {
            profile,
            book: Book::new(),
            session,
            band_lo: None,
            band_hi: None,
            seq: 0,
            trade_id: 0,
            entry: 0,
            seed_entry: 0,
            seed_id: SEED_ID_BASE,
            done: FxHashMap::default(),
            real_left: FxHashMap::default(),
            ts: 0,
            out: Vec::with_capacity(64),
            stats: EngineStats::default(),
        }
    }

    pub fn book(&self) -> &Book {
        &self.book
    }
    pub fn profile(&self) -> &Profile {
        &self.profile
    }
    pub fn session(&self) -> SessionState {
        self.session
    }
    pub fn last_seq(&self) -> Seq {
        self.seq
    }

    // ================================================================== matching mode

    /// Process one inbound message arriving at `ts`; returns the outbound events it caused.
    pub fn process(&mut self, ts: TsNs, msg: &Inbound) -> &[Envelope] {
        self.out.clear();
        self.ts = ts;
        self.stats.inbound += 1;
        match msg {
            Inbound::New(o) => self.on_new(o),
            Inbound::Cancel { owner, id } => self.on_cancel(*owner, *id),
            Inbound::ModifyQtyDown { owner, id, qty } => self.on_modify(*owner, *id, *qty),
            Inbound::Replace { owner, id, new_id, price, qty } => self.on_replace(*owner, *id, *new_id, *price, *qty),
            Inbound::MassCancel { owner, side } => self.on_mass_cancel(*owner, *side),
            Inbound::Session { cmd } => self.on_session(*cmd),
            Inbound::SetBand { lo, hi } => {
                self.band_lo = *lo;
                self.band_hi = *hi;
            }
        }
        self.stats.events += self.out.len() as u64;
        &self.out
    }

    #[inline]
    fn emit(&mut self, ev: Event) {
        self.seq += 1;
        self.out.push(Envelope { ts: self.ts, seq: self.seq, ev });
    }

    #[inline]
    fn next_entry(&mut self) -> i64 {
        self.entry += 1;
        self.entry
    }

    fn track_done(&self, owner: OwnerId) -> bool {
        owner != BACKGROUND_OWNER || self.profile.track_done_ids_for_background
    }

    fn mark_done(&mut self, id: OrderId, owner: OwnerId) {
        if self.track_done(owner) {
            self.done.insert(id, owner);
        }
    }

    fn id_in_use(&self, id: OrderId) -> bool {
        id >= SEED_ID_BASE || self.book.get(id).is_some() || self.done.contains_key(&id)
    }

    fn reject(&mut self, id: OrderId, owner: OwnerId, reason: RejectReason) {
        self.stats.rejects += 1;
        self.emit(Event::Reject { id, owner, reason });
    }

    /// Price-band violation for a limit price on `side` (LULD; orders outside the band are rejected).
    fn violates_band(&self, side: Side, price: Price) -> bool {
        match side {
            Side::Buy => self.band_hi.is_some_and(|h| price > h),
            Side::Sell => self.band_lo.is_some_and(|l| price < l),
        }
    }

    fn check_limit_price(&self, side: Side, price: Option<Price>) -> Result<Price, RejectReason> {
        let p = match price {
            Some(p) if p > 0 => p,
            _ => return Err(RejectReason::InvalidPrice),
        };
        if !self.profile.on_grid(p) {
            return Err(RejectReason::Tick);
        }
        if self.violates_band(side, p) {
            return Err(RejectReason::PriceBand);
        }
        Ok(p)
    }

    /// Effective limit of a market order: best opposite ± collar, capped by the price band.
    fn market_limit(&self, side: Side, best_opp: Price) -> Price {
        let delta = best_opp.saturating_mul(self.profile.market_collar_bps) / 10_000;
        match side {
            Side::Buy => {
                let mut l = self.profile.floor_to_tick(best_opp + delta);
                if let Some(h) = self.band_hi {
                    l = l.min(self.profile.floor_to_tick(h));
                }
                l
            }
            Side::Sell => {
                let mut l = self.profile.ceil_to_tick(best_opp - delta);
                if let Some(lo) = self.band_lo {
                    l = l.max(self.profile.ceil_to_tick(lo));
                }
                l
            }
        }
    }

    fn on_new(&mut self, o: &NewOrder) {
        // ---- validation (spec §4), in this order
        if self.id_in_use(o.id) {
            return self.reject(o.id, o.owner, RejectReason::DuplicateId);
        }
        if self.session != SessionState::Continuous {
            return self.reject(o.id, o.owner, RejectReason::Session);
        }
        if o.qty == 0 {
            return self.reject(o.id, o.owner, RejectReason::Size);
        }
        if o.qty > self.profile.max_order_qty {
            return self.reject(o.id, o.owner, RejectReason::MaxSize);
        }
        if let Some(d) = o.display {
            if d == 0 || d > o.qty {
                return self.reject(o.id, o.owner, RejectReason::Size);
            }
        }
        let opp = o.side.opposite();
        let best_opp = self.book.best_any(opp);
        // limit: None = market order facing an empty opposite side
        let mut limit: Option<Price> = match o.ord_type {
            OrdType::Limit => match self.check_limit_price(o.side, o.price) {
                Ok(p) => Some(p),
                Err(r) => return self.reject(o.id, o.owner, r),
            },
            OrdType::Market => best_opp.map(|b| self.market_limit(o.side, b)),
        };
        if o.ord_type == OrdType::Limit && o.post_only {
            let p = limit.expect("limit orders have a price");
            if let Some(b) = best_opp {
                if o.side.crosses(p, b) {
                    if !self.profile.post_only_slide {
                        return self.reject(o.id, o.owner, RejectReason::PostOnlyWouldTake);
                    }
                    let slid = match o.side {
                        Side::Buy => self.profile.tick_below(b),
                        Side::Sell => self.profile.tick_above(b),
                    };
                    if o.side.crosses(slid, b) {
                        return self.reject(o.id, o.owner, RejectReason::PostOnlyWouldTake);
                    }
                    limit = Some(slid);
                }
            }
        }
        if o.tif == Tif::Fok {
            let avail = limit.map_or(0, |l| self.book.executable_qty(o.side, l));
            if avail < o.qty {
                return self.reject(o.id, o.owner, RejectReason::FokUnfillable);
            }
        }
        self.emit(Event::Ack { id: o.id, owner: o.owner });
        let Some(limit) = limit else {
            self.emit(Event::Expired { id: o.id, owner: o.owner, qty: o.qty, reason: ExpireReason::NoLiquidity });
            self.mark_done(o.id, o.owner);
            return;
        };
        let mut a = Aggr { id: o.id, owner: o.owner, side: o.side, limit, rem: o.qty, stp: o.stp };
        let stp_stopped = self.match_aggressor(&mut a);
        if stp_stopped {
            self.mark_done(o.id, o.owner);
            return;
        }
        if a.rem == 0 {
            self.mark_done(o.id, o.owner);
            return;
        }
        if o.ord_type == OrdType::Market {
            self.emit(Event::Expired { id: o.id, owner: o.owner, qty: a.rem, reason: ExpireReason::MarketRemainder });
            self.mark_done(o.id, o.owner);
            return;
        }
        if o.tif != Tif::Day {
            self.emit(Event::Expired { id: o.id, owner: o.owner, qty: a.rem, reason: ExpireReason::Ioc });
            self.mark_done(o.id, o.owner);
            return;
        }
        let class = if o.non_displayed {
            PriorityClass::NonDisplayed
        } else if o.elo {
            PriorityClass::EloDisplayed
        } else {
            PriorityClass::Displayed
        };
        self.rest(o.id, o.owner, o.side, limit, a.rem, o.display.filter(|&d| d < o.qty), class, o.stp);
    }

    /// Put the remainder `rem` of an order on the book. `reserve` = display tranche of an iceberg order.
    #[allow(clippy::too_many_arguments)]
    fn rest(
        &mut self,
        id: OrderId,
        owner: OwnerId,
        side: Side,
        price: Price,
        rem: Qty,
        reserve: Option<Qty>,
        class: PriorityClass,
        stp: Option<u32>,
    ) {
        let (disp, hidden, refresh) = if !class.displayed() {
            (0, rem, 0)
        } else if let Some(d) = reserve {
            let disp = d.min(rem);
            (disp, rem - disp, d)
        } else {
            (rem, 0, 0)
        };
        let entry = self.next_entry();
        self.book.insert(Node::new(id, owner, side, price, disp, hidden, refresh, class, entry, stp, false), false);
        if disp > 0 {
            self.emit(Event::MdAdd { id, side, price, qty: disp });
        }
    }

    /// Match an aggressor against the opposite side. Returns true if self-trade prevention ended the order.
    fn match_aggressor(&mut self, a: &mut Aggr) -> bool {
        let opp = a.side.opposite();
        while a.rem > 0 {
            let Some(px) = self.book.best_any(opp) else { break };
            if !a.side.crosses(a.limit, px) {
                break;
            }
            while a.rem > 0 {
                let Some(idx) = self.book.head(opp, px) else { break };
                let rstp = self.book.node(idx).stp;
                if a.stp.is_some() && a.stp == rstp {
                    match self.profile.stp_mode {
                        StpMode::CancelNewest => {
                            self.emit(Event::Expired {
                                id: a.id,
                                owner: a.owner,
                                qty: a.rem,
                                reason: ExpireReason::Stp,
                            });
                            a.rem = 0;
                            return true;
                        }
                        StpMode::CancelOldest => {
                            self.expire_resting(idx, ExpireReason::Stp);
                            continue;
                        }
                        StpMode::CancelBoth => {
                            self.expire_resting(idx, ExpireReason::Stp);
                            self.emit(Event::Expired {
                                id: a.id,
                                owner: a.owner,
                                qty: a.rem,
                                reason: ExpireReason::Stp,
                            });
                            a.rem = 0;
                            return true;
                        }
                    }
                }
                let (q, tr) = self.exec_begin(idx, a.rem);
                a.rem -= q;
                self.emit(Event::Fill {
                    id: a.id,
                    owner: a.owner,
                    trade: tr,
                    price: px,
                    qty: q,
                    leaves: a.rem,
                    liq: Liquidity::Remove,
                });
                self.exec_end(idx);
            }
        }
        false
    }

    /// First half of a passive execution of up to `want` shares of resting node `idx`: public print, book update,
    /// resting fill. Returns (executed quantity, trade id). The caller may emit the aggressor's fill, then must call
    /// `exec_end` (event order: print, resting fill, aggressor fill, optional reserve refresh).
    fn exec_begin(&mut self, idx: u32, want: Qty) -> (Qty, TradeId) {
        let (rid, rowner, rside, px, rclass, rdisp, rhidden) = {
            let n = self.book.node(idx);
            (n.id, n.owner, n.side, n.price, n.class, n.disp, n.hidden)
        };
        let displayed = rclass.displayed();
        let q = want.min(if displayed { rdisp } else { rhidden });
        self.trade_id += 1;
        let tr = self.trade_id;
        self.stats.trades += 1;
        if displayed {
            self.emit(Event::MdExecute { id: rid, side: rside, price: px, qty: q, trade: tr });
            self.book.reduce(idx, q, 0);
        } else {
            self.emit(Event::MdHiddenTrade { side: rside, price: px, qty: q, trade: tr });
            self.book.reduce(idx, 0, q);
        }
        let liq = if displayed { Liquidity::Add } else { Liquidity::HiddenAdd };
        let leaves = rdisp + rhidden - q;
        self.emit(Event::Fill { id: rid, owner: rowner, trade: tr, price: px, qty: q, leaves, liq });
        (q, tr)
    }

    /// Second half: remove a node with nothing left, or refresh a reserve order whose displayed tranche is gone
    /// (the new tranche joins the tail of the displayed class, AS-17).
    fn exec_end(&mut self, idx: u32) {
        let (rid, rside, px, rclass, rdisp, rhidden, rrefresh) = {
            let n = self.book.node(idx);
            (n.id, n.side, n.price, n.class, n.disp, n.hidden, n.refresh)
        };
        if rdisp + rhidden == 0 {
            let n = self.book.remove(idx);
            self.mark_done(n.id, n.owner);
        } else if rclass.displayed() && rdisp == 0 && rhidden > 0 {
            let amt = rrefresh.min(rhidden);
            self.book.reduce(idx, 0, amt);
            self.book.increase(idx, amt, 0);
            let e = self.next_entry();
            self.book.move_to_tail(idx, e);
            self.emit(Event::MdAdd { id: rid, side: rside, price: px, qty: amt });
        }
    }

    fn expire_resting(&mut self, idx: u32, reason: ExpireReason) {
        let n = self.book.remove(idx);
        self.emit(Event::Expired { id: n.id, owner: n.owner, qty: n.total(), reason });
        if n.disp > 0 {
            self.emit(Event::MdDelete { id: n.id, side: n.side, price: n.price });
        }
        self.mark_done(n.id, n.owner);
    }

    /// Live order owned by `owner`, or the reason a cancel-type request must be rejected.
    fn owned(&self, owner: OwnerId, id: OrderId) -> Result<u32, CancelRejectReason> {
        match self.book.get(id) {
            Some(idx) if self.book.node(idx).owner == owner => Ok(idx),
            Some(_) => Err(CancelRejectReason::Unknown),
            None => match self.done.get(&id) {
                Some(&o) if o == owner => Err(CancelRejectReason::TooLate),
                _ => Err(CancelRejectReason::Unknown),
            },
        }
    }

    fn cancel_idx(&mut self, idx: u32) {
        let n = self.book.remove(idx);
        self.emit(Event::CancelAck { id: n.id, owner: n.owner, qty: n.total() });
        if n.disp > 0 {
            self.emit(Event::MdDelete { id: n.id, side: n.side, price: n.price });
        }
        self.mark_done(n.id, n.owner);
    }

    fn on_cancel(&mut self, owner: OwnerId, id: OrderId) {
        match self.owned(owner, id) {
            Ok(idx) => self.cancel_idx(idx),
            Err(reason) => self.emit(Event::CancelReject { id, owner, reason }),
        }
    }

    fn on_modify(&mut self, owner: OwnerId, id: OrderId, qty: Qty) {
        let idx = match self.owned(owner, id) {
            Ok(i) => i,
            Err(reason) => return self.emit(Event::CancelReject { id, owner, reason }),
        };
        if qty == 0 {
            return self.cancel_idx(idx);
        }
        let (total, hidden, side, price) = {
            let n = self.book.node(idx);
            (n.total(), n.hidden, n.side, n.price)
        };
        if qty >= total {
            return self.emit(Event::CancelReject { id, owner, reason: CancelRejectReason::InvalidQty });
        }
        let cut = total - qty;
        let h = hidden.min(cut);
        let d = cut - h;
        self.book.reduce(idx, d, h);
        self.emit(Event::CancelAck { id, owner, qty: cut });
        if d > 0 {
            self.emit(Event::MdReduce { id, side, price, qty: d });
        }
    }

    fn on_replace(&mut self, owner: OwnerId, id: OrderId, new_id: OrderId, price: Price, qty: Qty) {
        let idx = match self.owned(owner, id) {
            Ok(i) => i,
            Err(reason) => return self.emit(Event::CancelReject { id, owner, reason }),
        };
        if self.id_in_use(new_id) {
            return self.reject(new_id, owner, RejectReason::DuplicateId);
        }
        if self.session != SessionState::Continuous {
            return self.reject(new_id, owner, RejectReason::Session);
        }
        if qty == 0 {
            return self.reject(new_id, owner, RejectReason::Size);
        }
        if qty > self.profile.max_order_qty {
            return self.reject(new_id, owner, RejectReason::MaxSize);
        }
        let side = self.book.node(idx).side;
        let price = match self.check_limit_price(side, Some(price)) {
            Ok(p) => p,
            Err(r) => return self.reject(new_id, owner, r),
        };
        let old = self.book.remove(idx);
        if old.disp > 0 {
            self.emit(Event::MdDelete { id: old.id, side: old.side, price: old.price });
        }
        self.mark_done(old.id, owner);
        self.emit(Event::ReplaceAck { id, new_id, owner });
        // the new order inherits class, STP group and display tranche; it loses priority and may trade on arrival
        let mut a = Aggr { id: new_id, owner, side, limit: price, rem: qty, stp: old.stp };
        if self.match_aggressor(&mut a) || a.rem == 0 {
            self.mark_done(new_id, owner);
            return;
        }
        let reserve = (old.refresh > 0 && old.refresh < qty).then_some(old.refresh);
        self.rest(new_id, owner, side, price, a.rem, reserve, old.class, old.stp);
    }

    fn on_mass_cancel(&mut self, owner: OwnerId, side: Option<Side>) {
        for idx in self.book.orders_of(owner, side) {
            self.cancel_idx(idx);
        }
    }

    fn on_session(&mut self, cmd: SessionCmd) {
        use SessionState::*;
        let next = match (self.session, cmd) {
            (Closed, SessionCmd::Open) => Continuous,
            (Continuous, SessionCmd::Halt) => Halted,
            (Halted, SessionCmd::Resume) => Continuous,
            (Continuous | Halted, SessionCmd::Close) => {
                for idx in self.book.all_orders() {
                    self.expire_resting(idx, ExpireReason::SessionClose);
                }
                Closed
            }
            _ => return, // invalid transition: ignored, no events
        };
        self.session = next;
        self.emit(Event::MdSession { state: next });
    }

    // ================================================================== replay mode (M1)

    /// Apply one real, already-matched message (replay mode). Unknown order ids (orders resting before the data
    /// starts) are applied to a synthetic seed order at the front of the level, created or enlarged as needed.
    pub fn replay(&mut self, ts: TsNs, m: &ReplayMsg) -> &[Envelope] {
        self.out.clear();
        self.ts = ts;
        self.stats.inbound += 1;
        match *m {
            ReplayMsg::Add { id, side, price, qty } => {
                if self.book.get(id).is_some() || qty == 0 {
                    self.stats.replay_anomalies += 1;
                } else {
                    let e = self.next_entry();
                    self.book.insert(
                        Node::new(
                            id,
                            BACKGROUND_OWNER,
                            side,
                            price,
                            qty,
                            0,
                            0,
                            PriorityClass::Displayed,
                            e,
                            None,
                            false,
                        ),
                        false,
                    );
                    self.emit(Event::MdAdd { id, side, price, qty });
                }
            }
            ReplayMsg::Reduce { id, side, price, qty } => {
                if let Some(idx) = self.resolve(id, side, price, qty) {
                    let take = self.take_displayed(idx, qty);
                    let nid = self.book.node(idx).id;
                    self.emit(Event::MdReduce { id: nid, side, price, qty: take });
                    self.drop_if_empty(idx);
                }
            }
            ReplayMsg::Delete { id, side, price, qty } => {
                if let Some(idx) = self.resolve(id, side, price, qty) {
                    let (nid, seed, disp) = {
                        let n = self.book.node(idx);
                        (n.id, n.seed, n.disp)
                    };
                    if seed {
                        // a pre-data order inside the seed: remove only its share
                        let take = self.take_displayed(idx, qty);
                        self.emit(Event::MdReduce { id: nid, side, price, qty: take });
                        self.drop_if_empty(idx);
                    } else {
                        if disp != qty {
                            self.stats.replay_anomalies += 1;
                        }
                        self.book.remove(idx);
                        self.emit(Event::MdDelete { id: nid, side, price });
                    }
                }
            }
            ReplayMsg::Execute { id, side, price, qty } => {
                if let Some(idx) = self.resolve(id, side, price, qty) {
                    let take = self.take_displayed(idx, qty);
                    let nid = self.book.node(idx).id;
                    self.trade_id += 1;
                    self.stats.trades += 1;
                    let tr = self.trade_id;
                    self.emit(Event::MdExecute { id: nid, side, price, qty: take, trade: tr });
                    self.drop_if_empty(idx);
                }
            }
            ReplayMsg::HiddenTrade { side, price, qty } => {
                self.trade_id += 1;
                self.stats.trades += 1;
                let tr = self.trade_id;
                self.emit(Event::MdHiddenTrade { side, price, qty, trade: tr });
            }
            ReplayMsg::Nop => {}
        }
        self.stats.events += self.out.len() as u64;
        &self.out
    }

    /// Slot that a replay message refers to: the live order `id`, or the seed at the front of (side, price),
    /// grown by any shortfall so that it holds at least `qty`.
    fn resolve(&mut self, id: OrderId, side: Side, price: Price, qty: Qty) -> Option<u32> {
        if let Some(idx) = self.book.get(id) {
            let n = self.book.node(idx);
            if n.side != side || n.price != price {
                self.stats.replay_anomalies += 1;
            }
            return Some(idx);
        }
        if qty == 0 {
            self.stats.replay_anomalies += 1;
            return None;
        }
        let have = self.seed_at(side, price).map_or(0, |i| self.book.node(i).disp);
        if have < qty {
            self.seed_front(side, price, qty - have);
        }
        self.seed_at(side, price)
    }

    fn take_displayed(&mut self, idx: u32, qty: Qty) -> Qty {
        let disp = self.book.node(idx).disp;
        if qty > disp {
            self.stats.replay_anomalies += 1;
        }
        let take = qty.min(disp);
        self.book.reduce(idx, take, 0);
        take
    }

    fn drop_if_empty(&mut self, idx: u32) {
        if self.book.node(idx).total() == 0 {
            self.book.remove(idx);
        }
    }

    /// The seed order at the front of the displayed queue at (side, price), if any.
    pub fn seed_at(&self, side: Side, price: Price) -> Option<u32> {
        let f = self.book.front(side, price, PriorityClass::Displayed)?;
        self.book.node(f).seed.then_some(f)
    }

    /// Add `qty` of pre-data volume at the front of (side, price) (replay discovery). Enlarges the front seed if
    /// there is one, otherwise inserts a new seed ahead of every known order.
    pub fn seed_front(&mut self, side: Side, price: Price, qty: Qty) {
        if qty == 0 {
            return;
        }
        self.stats.seeded_qty += qty;
        if let Some(i) = self.seed_at(side, price) {
            self.book.increase(i, qty, 0);
            return;
        }
        self.seed_entry -= 1;
        self.seed_id += 1;
        self.stats.seed_orders += 1;
        let n = Node::new(
            self.seed_id,
            BACKGROUND_OWNER,
            side,
            price,
            qty,
            0,
            0,
            PriorityClass::Displayed,
            self.seed_entry,
            None,
            true,
        );
        self.book.insert(n, true);
    }

    // ================================================================== replay with injection (M2)

    /// Apply one real message in mode M2 (replay + injection, `simulator_architecture.md` §3). Simulated orders
    /// (owner ≠ 0) rest in the same book and are matched by price-class-time priority; the real stream is adjusted:
    /// * **Execution redirect.** A real execution first fills simulated orders with priority over its target: better
    ///   price on the target's side (the sweep traded through them), or the same price ahead of the target in the
    ///   queue. These are rules (a) and (b) of the exact-queue reference (`queue_dynamics_and_execution.md` §6).
    /// * **Consumed orders.** The real remaining size of each real order is tracked. Volume of an execution above
    ///   what is left of the target moves to the next order in the queue, or is dropped if the level is empty.
    ///   Cancels of consumed volume are dropped. When the real stream ends an order, any simulated volume left on
    ///   it is removed with it.
    /// * **Crossing adds.** A real add that crosses resting simulated (or leftover) liquidity trades against it first
    ///   (rule (c)); the rest rests.
    ///
    /// With no simulated orders the output is identical to `replay` (no seeds: unknown ids are anomalies).
    pub fn replay_m2(&mut self, ts: TsNs, m: &ReplayMsg) -> &[Envelope] {
        self.out.clear();
        self.ts = ts;
        self.stats.inbound += 1;
        match *m {
            ReplayMsg::Add { id, side, price, qty } => self.m2_add(id, side, price, qty),
            ReplayMsg::Reduce { id, qty, .. } => self.m2_reduce(id, qty),
            ReplayMsg::Delete { id, .. } => self.m2_delete(id),
            ReplayMsg::Execute { id, side, price, qty } => self.m2_execute(id, side, price, qty),
            ReplayMsg::HiddenTrade { side, price, qty } => {
                self.trade_id += 1;
                self.stats.trades += 1;
                let tr = self.trade_id;
                self.emit(Event::MdHiddenTrade { side, price, qty, trade: tr });
            }
            ReplayMsg::Nop => {}
        }
        self.stats.events += self.out.len() as u64;
        &self.out
    }

    /// Real orders still live in the real stream.
    pub fn real_orders(&self) -> usize {
        self.real_left.len()
    }

    fn m2_add(&mut self, id: OrderId, side: Side, price: Price, qty: Qty) {
        if qty == 0 || self.book.get(id).is_some() || self.real_left.contains_key(&id) {
            self.stats.replay_anomalies += 1;
            return;
        }
        self.real_left.insert(id, qty);
        let mut rem = qty;
        if self.book.best_any(side.opposite()).is_some_and(|b| side.crosses(price, b)) {
            self.stats.m2_crossing_adds += 1;
            let mut a = Aggr { id, owner: BACKGROUND_OWNER, side, limit: price, rem: qty, stp: None };
            self.match_aggressor(&mut a);
            self.stats.m2_crossing_qty += qty - a.rem;
            rem = a.rem;
        }
        if rem > 0 {
            let e = self.next_entry();
            let n = Node::new(id, BACKGROUND_OWNER, side, price, rem, 0, 0, PriorityClass::Displayed, e, None, false);
            self.book.insert(n, false);
            self.emit(Event::MdAdd { id, side, price, qty: rem });
        }
    }

    /// Real-stream bookkeeping for `qty` shares of order `id` leaving the real book. Returns whether the real order
    /// ended (None for an unknown real id).
    fn m2_real_take(&mut self, id: OrderId, qty: Qty) -> Option<bool> {
        let left = self.real_left.get_mut(&id)?;
        if qty > *left {
            self.stats.replay_anomalies += 1;
        }
        *left = left.saturating_sub(qty);
        let ended = *left == 0;
        if ended {
            self.real_left.remove(&id);
        }
        Some(ended)
    }

    /// The real stream ended order `id`: remove whatever is left of it (public delete if it is still visible).
    fn m2_end_real(&mut self, idx: u32) {
        let total = self.book.node(idx).total();
        if total == 0 {
            self.book.remove(idx);
            return;
        }
        self.stats.m2_phantom_removed_qty += total;
        let n = self.book.remove(idx);
        if n.disp > 0 {
            self.emit(Event::MdDelete { id: n.id, side: n.side, price: n.price });
        }
    }

    fn m2_reduce(&mut self, id: OrderId, qty: Qty) {
        let Some(ended) = self.m2_real_take(id, qty) else {
            self.stats.replay_anomalies += 1;
            return;
        };
        let Some(idx) = self.book.get(id) else {
            self.stats.m2_cancels_dropped += 1;
            self.stats.m2_cancel_qty_dropped += qty;
            return;
        };
        let (side, price, disp) = {
            let n = self.book.node(idx);
            (n.side, n.price, n.disp)
        };
        let take = qty.min(disp);
        if take < qty {
            self.stats.m2_cancel_qty_dropped += qty - take;
        }
        if take > 0 {
            self.book.reduce(idx, take, 0);
            self.emit(Event::MdReduce { id, side, price, qty: take });
        }
        if ended {
            self.m2_end_real(idx);
        } else {
            self.drop_if_empty(idx);
        }
    }

    fn m2_delete(&mut self, id: OrderId) {
        if self.real_left.remove(&id).is_none() {
            self.stats.replay_anomalies += 1;
        }
        match self.book.get(id) {
            None => self.stats.m2_cancels_dropped += 1,
            Some(idx) => {
                let n = self.book.remove(idx);
                if n.disp > 0 {
                    self.emit(Event::MdDelete { id: n.id, side: n.side, price: n.price });
                }
            }
        }
    }

    /// Simulated orders on `side` that a real execution of `target` at `price` would reach first, in priority order.
    fn m2_ahead(&self, side: Side, price: Price, target: Option<u32>) -> Vec<u32> {
        use PriorityClass::*;
        let mut v = Vec::new();
        for (p, _) in self.book.levels_from_best(side) {
            if !side.better(*p, price) {
                break;
            }
            for c in [EloDisplayed, Displayed, NonDisplayed] {
                v.extend(
                    self.book.queue(side, *p, c).into_iter().filter(|&i| self.book.node(i).owner != BACKGROUND_OWNER),
                );
            }
        }
        if let Some(t) = target {
            let (tc, te) = (self.book.node(t).class, self.book.node(t).entry);
            for c in [EloDisplayed, Displayed, NonDisplayed] {
                if c.idx() > tc.idx() {
                    break;
                }
                v.extend(self.book.queue(side, price, c).into_iter().filter(|&i| {
                    let n = self.book.node(i);
                    n.owner != BACKGROUND_OWNER && (c.idx() < tc.idx() || n.entry < te)
                }));
            }
        }
        v
    }

    fn m2_execute(&mut self, id: OrderId, side: Side, price: Price, qty: Qty) {
        let target = self.book.get(id).filter(|&i| self.book.node(i).owner == BACKGROUND_OWNER);
        let ended = match self.m2_real_take(id, qty) {
            Some(e) => e,
            None => {
                self.stats.replay_anomalies += 1;
                false
            }
        };
        let mut q = qty;
        // (a), (b): simulated orders with priority over the target
        for idx in self.m2_ahead(side, price, target) {
            if q == 0 {
                break;
            }
            let (x, _) = self.exec_begin(idx, q);
            self.exec_end(idx);
            q -= x;
            self.stats.m2_redirected_qty += x;
        }
        // the target itself (exactly as in pure replay)
        if let Some(idx) = target {
            let (disp, tprice) = (self.book.node(idx).disp, self.book.node(idx).price);
            let take = q.min(disp);
            if take > 0 {
                self.trade_id += 1;
                self.stats.trades += 1;
                let tr = self.trade_id;
                self.emit(Event::MdExecute { id, side, price: tprice, qty: take, trade: tr });
                self.book.reduce(idx, take, 0);
                q -= take;
            }
            if ended {
                self.m2_end_real(idx);
            } else {
                self.drop_if_empty(idx);
            }
        }
        // volume the consumed target no longer had: the next order in the queue, or dropped
        while q > 0 {
            let Some(idx) = self.book.head(side, price) else {
                self.stats.m2_excess_dropped_qty += q;
                break;
            };
            let x = if self.book.node(idx).owner != BACKGROUND_OWNER {
                let (x, _) = self.exec_begin(idx, q);
                self.exec_end(idx);
                x
            } else {
                let (nid, disp) = (self.book.node(idx).id, self.book.node(idx).disp);
                let take = q.min(disp);
                self.trade_id += 1;
                self.stats.trades += 1;
                let tr = self.trade_id;
                self.emit(Event::MdExecute { id: nid, side, price, qty: take, trade: tr });
                self.book.reduce(idx, take, 0);
                self.drop_if_empty(idx);
                take
            };
            q -= x;
            self.stats.m2_excess_moved_qty += x;
        }
    }

    // ================================================================== invariants

    /// INV-1 (uncrossed book after every event) plus the book's structural invariants.
    pub fn check_invariants(&self) -> Result<(), String> {
        self.book.check_invariants()?;
        if let (Some(b), Some(a)) = (self.book.best_any(Side::Buy), self.book.best_any(Side::Sell)) {
            if b >= a {
                return Err(format!("INV-1: crossed or locked book (bid {b} >= ask {a})"));
            }
        }
        Ok(())
    }
}
