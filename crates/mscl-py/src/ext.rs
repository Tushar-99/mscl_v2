//! External background: order flow drawn outside the simulator (a neural event generator in Python) and applied
//! to the engine one event at a time, with the semantics of the neural baselines' own book
//! (`python/mscl_v2/baselines/neural.py`, `apply`):
//!
//! * add (type 0 / 1, buy / sell): a displayed day limit order at `off` ticks behind the same-side best (negative =
//!   inside the spread), never crossing (at most one tick from the opposite best); skipped when the side is empty;
//! * cancel (2 / 3): the first price level holding background volume at a distance in [`off_lo`, `off_hi`) ticks
//!   from the same-side best; there, the background order of the closest size, newest first (among the last 200);
//!   an order of the same size bucket is cancelled whole (the cancel then ends if the order held at least half the
//!   size), a smaller one is cancelled and the rest taken from the next, a larger one reduced (volume conserving);
//!   strategy orders are never cancelled;
//! * market order (4 / 5, buy / sell): of the drawn size, walks the opposite side.
//!
//! Every event of another owner that reaches the book (a strategy's order resting, executing, cancelled or
//! replaced) is reported as a token (time, type, ticks from the same-side best before it, size) so that the
//! generator conditions on it; the driver then discards its pending draw and draws again (`Simulation.ext_advance`).

use mscl_core::*;
use mscl_kernel::{Background, BgView, IdAlloc};
use std::cell::RefCell;
use std::collections::HashMap;
use std::rc::Rc;

/// One drawn event waiting for its time.
#[derive(Clone, Copy, Debug)]
pub struct ExtEv {
    pub t: TsNs,
    pub ty: u8,
    pub off_lo: i64,
    pub off_hi: i64,
    pub size: Qty,
}

/// State shared by the background and the driver.
#[derive(Default)]
pub struct ExtShared {
    pub pending: Option<ExtEv>,
    /// The pending event fired; whether it changed the book.
    pub fired: Option<bool>,
    /// Tokens of other owners' events since the driver last took them.
    pub foreign: Vec<(TsNs, u8, i64, Qty)>,
    pub applied: u64,
    pub skipped: u64,
}

pub struct ExtBg {
    pub sh: Rc<RefCell<ExtShared>>,
    size_edges: Vec<Qty>,
    /// Engine batches still to come from the last wake (each message is processed as its own batch).
    own_batches: usize,
    /// Same-side bests after the last batch (the state before the next one).
    best: [Option<Price>; 2],
    tick: [Price; 2],
    /// Resting orders of other owners: id -> (side, price, displayed qty).
    foreign_orders: HashMap<OrderId, (Side, Price, Qty)>,
}

const CLASSES: [PriorityClass; 2] = [PriorityClass::EloDisplayed, PriorityClass::Displayed];

impl ExtBg {
    pub fn new(sh: Rc<RefCell<ExtShared>>, size_edges: Vec<Qty>) -> Self {
        ExtBg { sh, size_edges, own_batches: 0, best: [None, None], tick: [100, 100], foreign_orders: HashMap::new() }
    }

    fn bucket(&self, q: Qty) -> usize {
        self.size_edges.partition_point(|e| *e <= q)
    }

    fn side_of(ty: u8) -> Side {
        if ty & 1 == 0 {
            Side::Buy
        } else {
            Side::Sell
        }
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

    /// Ticks of `price` behind the same-side best `own` (negative = better than it).
    fn ticks_behind(side: Side, own: Price, price: Price, tick: Price) -> i64 {
        let d = match side {
            Side::Buy => own - price,
            Side::Sell => price - own,
        };
        d.div_euclid(tick.max(1))
    }

    fn draw(&mut self, e: ExtEv, v: &BgView, ids: &mut IdAlloc, out: &mut Vec<Inbound>) -> bool {
        let side = Self::side_of(e.ty);
        let book = v.book;
        match e.ty >> 1 {
            0 => {
                let Some(own) = book.best_displayed(side) else { return false };
                let tick = v.profile.tick_at(own);
                let mut p = match side {
                    Side::Buy => own - e.off_lo * tick,
                    Side::Sell => own + e.off_lo * tick,
                };
                match side {
                    Side::Buy => {
                        if let Some(a) = book.best_displayed(Side::Sell) {
                            p = p.min(v.profile.tick_below(a));
                        }
                    }
                    Side::Sell => {
                        if let Some(b) = book.best_displayed(Side::Buy) {
                            p = p.max(v.profile.tick_above(b));
                        }
                    }
                }
                if p <= 0 || e.size == 0 {
                    return false;
                }
                out.push(Self::new_order(ids.next_id(), side, OrdType::Limit, Some(p), e.size, Tif::Day));
                true
            }
            1 => {
                let Some(own) = book.best_displayed(side) else { return false };
                let tick = v.profile.tick_at(own);
                // the first level at a distance in [off_lo, off_hi) with background volume
                let mut lvl: Option<Vec<(OrderId, Qty)>> = None;
                for k in e.off_lo..e.off_hi {
                    let p = match side {
                        Side::Buy => own - k * tick,
                        Side::Sell => own + k * tick,
                    };
                    if p <= 0 {
                        break;
                    }
                    let mut q: Vec<(OrderId, Qty)> = Vec::new();
                    for c in CLASSES {
                        for n in book.queue_nodes(side, p, c) {
                            if n.owner == BACKGROUND_OWNER && n.disp > 0 {
                                q.push((n.id, n.disp));
                            }
                        }
                    }
                    if !q.is_empty() {
                        lvl = Some(q);
                        break;
                    }
                    if k > 4000 {
                        break;
                    }
                }
                let Some(mut q) = lvl else { return false };
                let mut r = e.size;
                while r > 0 && !q.is_empty() {
                    // closest size, newest first, among the last 200
                    let lo = q.len().saturating_sub(200);
                    let mut bi = q.len() - 1;
                    let mut bd = Qty::MAX;
                    for i in (lo..q.len()).rev() {
                        let d = q[i].1.abs_diff(r);
                        if d < bd {
                            bd = d;
                            bi = i;
                        }
                        if d == 0 {
                            break;
                        }
                    }
                    let (id, x) = q[bi];
                    if x <= r || self.bucket(x) == self.bucket(r) {
                        out.push(Inbound::Cancel { owner: BACKGROUND_OWNER, id });
                        q.remove(bi);
                        r = if 2 * x >= r { 0 } else { r - x };
                    } else {
                        out.push(Inbound::ModifyQtyDown { owner: BACKGROUND_OWNER, id, qty: x - r });
                        r = 0;
                    }
                }
                true
            }
            _ => {
                if book.best_displayed(side.opposite()).is_none() || e.size == 0 {
                    return false;
                }
                out.push(Self::new_order(ids.next_id(), side, OrdType::Market, None, e.size, Tif::Ioc));
                true
            }
        }
    }
}

impl Background for ExtBg {
    fn next_wake(&mut self, _now: TsNs, v: &BgView) -> Option<TsNs> {
        for s in [Side::Buy, Side::Sell] {
            self.best[s.idx()] = v.book.best_displayed(s);
            if let Some(p) = self.best[s.idx()] {
                self.tick[s.idx()] = v.profile.tick_at(p);
            }
        }
        let sh = self.sh.borrow();
        if sh.fired.is_some() {
            return None;
        }
        sh.pending.map(|e| e.t)
    }

    fn wake(&mut self, _t: TsNs, v: &BgView, ids: &mut IdAlloc, out: &mut Vec<Inbound>) {
        let Some(e) = self.sh.borrow_mut().pending.take() else { return };
        let n0 = out.len();
        let ok = v.session == SessionState::Continuous && self.draw(e, v, ids, out);
        self.own_batches = out.len() - n0;
        let mut sh = self.sh.borrow_mut();
        sh.fired = Some(ok);
        if ok {
            sh.applied += 1;
        } else {
            sh.skipped += 1;
        }
    }

    fn on_events(&mut self, evs: &[Envelope]) {
        if self.own_batches > 0 {
            self.own_batches -= 1;
            // strategy orders consumed by our market order or cancelled by nobody else: keep their sizes current
            for e in evs {
                if let Event::MdExecute { id, qty, .. } = e.ev {
                    if let Some(o) = self.foreign_orders.get_mut(&id) {
                        o.2 = o.2.saturating_sub(qty);
                    }
                }
            }
            return;
        }
        let mut mkt: [Qty; 2] = [0, 0];
        let mut t_last = 0;
        let mut toks: Vec<(TsNs, u8, i64, Qty)> = Vec::new();
        for e in evs {
            match e.ev {
                Event::MdAdd { id, side, price, qty } => {
                    self.foreign_orders.insert(id, (side, price, qty));
                    let own = self.best[side.idx()].unwrap_or(price);
                    let off = Self::ticks_behind(side, own, price, self.tick[side.idx()]);
                    toks.push((e.ts, side.idx() as u8, off, qty));
                }
                Event::MdExecute { id, side, qty, .. } => {
                    // a resting order of `side` executed: the aggressor is on the other side
                    mkt[side.opposite().idx()] += qty;
                    t_last = e.ts;
                    if let Some(o) = self.foreign_orders.get_mut(&id) {
                        o.2 = o.2.saturating_sub(qty);
                    }
                }
                Event::MdReduce { id, side, price, qty } => {
                    if let Some(o) = self.foreign_orders.get_mut(&id) {
                        o.2 = o.2.saturating_sub(qty);
                    }
                    let own = self.best[side.idx()].unwrap_or(price);
                    let off = Self::ticks_behind(side, own, price, self.tick[side.idx()]).max(0);
                    toks.push((e.ts, 2 + side.idx() as u8, off, qty));
                }
                Event::MdDelete { id, side, price } => {
                    let q = self.foreign_orders.remove(&id).map_or(0, |o| o.2);
                    let own = self.best[side.idx()].unwrap_or(price);
                    let off = Self::ticks_behind(side, own, price, self.tick[side.idx()]).max(0);
                    if q > 0 {
                        toks.push((e.ts, 2 + side.idx() as u8, off, q));
                    }
                }
                _ => {}
            }
        }
        for s in [Side::Buy, Side::Sell] {
            if mkt[s.idx()] > 0 {
                toks.push((t_last, 4 + s.idx() as u8, 0, mkt[s.idx()]));
            }
        }
        if !toks.is_empty() {
            self.sh.borrow_mut().foreign.extend(toks);
        }
    }
}
