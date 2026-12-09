//! Strategy-side order state, accounting and pre-trade risk checks (Stage 8; `strategy_interface.md` §5–§7).
//!
//! The kernel keeps one [`Account`] per strategy, updated from what the strategy itself knows:
//! * its actions at decision time (orders become `PendingNew`, `PendingCancel`, …);
//! * its execution reports at delivery time (after the ack latency), just before the strategy's callback.
//!
//! So `orders` is the acknowledged state, which may be stale, and fills are booked when the strategy learns of
//! them. Nothing here reads the engine.
//!
//! **Units.** Prices are integers in the profile's price unit (1e-4 $ for `nasdaq_equity`). Cash, fees and P&L are
//! kept exactly as integers in thousandths of a price unit per share (`_milli`), so fee schedules such as
//! $0.00295 / share are exact.
//!
//! **Risk checks** (§7) run at decision time, before the computation delay and the entry latency. A blocked action is
//! never sent; the strategy receives `Report::RiskReject` locally, with no latency, as from a broker's pre-trade
//! check. Cancels, modify-downs and mass cancels are never blocked.

use crate::{Action, ClOrdId, ExecReport, Report};
use mscl_core::{Liquidity, OrdType, OrderId, Price, Qty, Side, TsNs};
use serde::{Deserialize, Serialize};
use std::collections::{BTreeMap, VecDeque};

// ===================================================================================================== fees

/// Per-share fees by liquidity flag, in thousandths of a price unit (`lob_mechanics.md` §2: values must come from
/// the published schedule for the simulated date; none are shipped as defaults).
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct FeeSchedule {
    /// Paid by the aggressor (liquidity `Remove`).
    pub take_fee_milli: i64,
    /// Received by a resting displayed order (`Add`); negative means the maker pays.
    pub make_rebate_milli: i64,
    /// Received by a resting non-displayed order (`HiddenAdd`).
    pub hidden_make_rebate_milli: i64,
    /// Where the numbers come from (e.g. "Nasdaq price list 2025-12, tier 3"); "none" for the zero schedule.
    pub source: String,
}

impl Default for FeeSchedule {
    fn default() -> Self {
        FeeSchedule { take_fee_milli: 0, make_rebate_milli: 0, hidden_make_rebate_milli: 0, source: "none".into() }
    }
}

impl FeeSchedule {
    /// Net fee of a fill (positive = paid), in milli price units.
    pub fn fee_milli(&self, liq: Liquidity, qty: Qty) -> i128 {
        let q = qty as i128;
        match liq {
            Liquidity::Remove => self.take_fee_milli as i128 * q,
            Liquidity::Add => -(self.make_rebate_milli as i128) * q,
            Liquidity::HiddenAdd => -(self.hidden_make_rebate_milli as i128) * q,
        }
    }
}

// ===================================================================================================== orders

/// Order status as the strategy knows it.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub enum OrdStatus {
    /// Sent, no ack yet.
    PendingNew,
    /// Acknowledged and resting (possibly partly filled).
    Live,
    Filled,
    Cancelled,
    Rejected,
    /// IOC / FOK / market remainder expired.
    Expired,
    /// Replaced by another order (`replaced_by`).
    Replaced,
    /// Blocked by a risk check; never sent.
    RiskRejected,
}

impl OrdStatus {
    pub fn is_open(self) -> bool {
        matches!(self, OrdStatus::PendingNew | OrdStatus::Live)
    }
    pub fn name(self) -> &'static str {
        match self {
            OrdStatus::PendingNew => "pending_new",
            OrdStatus::Live => "live",
            OrdStatus::Filled => "filled",
            OrdStatus::Cancelled => "cancelled",
            OrdStatus::Rejected => "rejected",
            OrdStatus::Expired => "expired",
            OrdStatus::Replaced => "replaced",
            OrdStatus::RiskRejected => "risk_rejected",
        }
    }
}

/// One own order.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct OrderRec {
    pub cl: ClOrdId,
    /// Exchange id, from the ack (or the replace ack).
    pub id: Option<OrderId>,
    pub side: Side,
    pub ord_type: OrdType,
    pub price: Option<Price>,
    /// Quantity as submitted (or as replaced).
    pub qty: Qty,
    /// Open quantity as last known.
    pub leaves: Qty,
    pub filled: Qty,
    pub status: OrdStatus,
    /// A cancel, modify-down or mass cancel was sent and not yet answered.
    pub cancel_pending: bool,
    /// A replace was sent; the replacement's client id.
    pub replace_pending: Option<ClOrdId>,
    /// For a replacement: the order it replaces.
    pub replaces: Option<ClOrdId>,
    pub replaced_by: Option<ClOrdId>,
    /// Local decision time of the submit.
    pub sent_ns: TsNs,
    /// Reason of a reject or risk reject, or of an expiry.
    pub reason: Option<String>,
}

// ===================================================================================================== risk

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub enum RiskRule {
    MaxOrderQty,
    MaxPosition,
    PriceCollar,
    /// The collar needs a local mid and there is none (one side empty or no market data yet).
    NoReferencePrice,
    MessageRate,
    MaxOpenOrders,
    KillSwitch,
}

impl RiskRule {
    pub fn name(self) -> &'static str {
        match self {
            RiskRule::MaxOrderQty => "max_order_qty",
            RiskRule::MaxPosition => "max_position",
            RiskRule::PriceCollar => "price_collar",
            RiskRule::NoReferencePrice => "no_reference_price",
            RiskRule::MessageRate => "message_rate",
            RiskRule::MaxOpenOrders => "max_open_orders",
            RiskRule::KillSwitch => "kill_switch",
        }
    }
    pub fn parse(s: &str) -> Option<RiskRule> {
        Some(match s {
            "max_order_qty" => RiskRule::MaxOrderQty,
            "max_position" => RiskRule::MaxPosition,
            "price_collar" => RiskRule::PriceCollar,
            "no_reference_price" => RiskRule::NoReferencePrice,
            "message_rate" => RiskRule::MessageRate,
            "max_open_orders" => RiskRule::MaxOpenOrders,
            "kill_switch" => RiskRule::KillSwitch,
            _ => return None,
        })
    }
}

/// Pre-trade limits (§7). `None` disables a check.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct RiskLimits {
    /// Largest quantity of one new order or replacement.
    pub max_order_qty: Option<Qty>,
    /// Largest |position| the strategy could reach if every open order on that side filled.
    pub max_position: Option<u64>,
    /// Largest distance of a limit price from the local mid, in basis points of the mid. Market orders are not
    /// collared.
    pub collar_bps: Option<f64>,
    /// New orders and replacements per second (sliding 1 s window of local time).
    pub max_orders_per_s: Option<u32>,
    /// Open orders (pending or live), including the new one.
    pub max_open_orders: Option<u32>,
    /// Kill switch: once mark-to-market equity (at the local mid) has fallen this far below its running peak, in
    /// price units (e.g. 1e-4 $), every later new order and replacement is blocked.
    pub max_drawdown: Option<f64>,
}

impl RiskLimits {
    pub fn is_off(&self) -> bool {
        *self == RiskLimits::default()
    }
}

/// One blocked action.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct RiskEvent {
    pub t: TsNs,
    pub cl: ClOrdId,
    pub rule: RiskRule,
    pub detail: String,
}

// ===================================================================================================== account

/// One booked fill.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct FillRec {
    /// Local time the strategy learned of it.
    pub t: TsNs,
    pub engine_ts: TsNs,
    pub cl: ClOrdId,
    pub trade: u64,
    pub side: Side,
    pub price: Price,
    pub qty: Qty,
    pub liq: Liquidity,
    pub fee_milli: i64,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Account {
    pub fees: FeeSchedule,
    pub limits: RiskLimits,
    /// Signed position (shares).
    pub position: i64,
    /// Cash: −Σ signed price·qty − Σ fees, in milli price units.
    pub cash_milli: i128,
    /// Net fees paid (rebates negative), in milli price units.
    pub fees_milli: i128,
    /// P&L realised by FIFO lot matching, before fees, in milli price units.
    pub realised_milli: i128,
    pub bought: u64,
    pub sold: u64,
    /// Open FIFO lots: (price, signed qty); all of one sign.
    pub lots: VecDeque<(Price, i64)>,
    pub orders: BTreeMap<ClOrdId, OrderRec>,
    pub fills: Vec<FillRec>,
    pub risk_events: Vec<RiskEvent>,
    pub killed: bool,
    /// Running peak of mark-to-market equity (price units) seen by the kill switch.
    pub peak_equity: Option<f64>,
    sent: VecDeque<TsNs>,
}

impl Account {
    pub fn new(fees: FeeSchedule, limits: RiskLimits) -> Self {
        Account {
            fees,
            limits,
            position: 0,
            cash_milli: 0,
            fees_milli: 0,
            realised_milli: 0,
            bought: 0,
            sold: 0,
            lots: VecDeque::new(),
            orders: BTreeMap::new(),
            fills: Vec::new(),
            risk_events: Vec::new(),
            killed: false,
            peak_equity: None,
            sent: VecDeque::new(),
        }
    }

    // ------------------------------------------------------------------------------------------- read

    pub fn cash(&self) -> f64 {
        self.cash_milli as f64 / 1000.0
    }
    pub fn fees_paid(&self) -> f64 {
        self.fees_milli as f64 / 1000.0
    }
    pub fn realised(&self) -> f64 {
        self.realised_milli as f64 / 1000.0
    }
    /// Unrealised P&L of the open lots at `mark` (price units).
    pub fn unrealised(&self, mark: f64) -> f64 {
        self.lots.iter().map(|&(p, q)| (mark - p as f64) * q as f64).sum()
    }
    /// Mark-to-market equity C + q·mark (price units).
    pub fn equity(&self, mark: f64) -> f64 {
        self.cash() + self.position as f64 * mark
    }
    pub fn open_orders(&self) -> impl Iterator<Item = &OrderRec> {
        self.orders.values().filter(|o| o.status.is_open())
    }
    pub fn order(&self, cl: ClOrdId) -> Option<&OrderRec> {
        self.orders.get(&cl)
    }
    /// Shares that open orders on `side` could still add to the position.
    fn open_qty(&self, side: Side, except: Option<ClOrdId>) -> u64 {
        self.open_orders().filter(|o| o.side == side && Some(o.cl) != except).map(|o| o.leaves).sum()
    }

    // ------------------------------------------------------------------------------------------- risk

    /// Check an action before it is sent. `mid`: the strategy's local mid, if any. Returns the rule that blocks it.
    pub fn check(&mut self, now: TsNs, a: &Action, mid: Option<f64>) -> Option<(ClOrdId, RiskRule, String)> {
        if self.limits.is_off() {
            return None;
        }
        let (cl, side, price, qty, replaced) = match a {
            Action::New { cl, spec } => (*cl, spec.side, spec.price, spec.qty, None),
            Action::Replace { cl, new_cl, price, qty } => {
                let side = self.orders.get(cl).map(|o| o.side)?;
                (*new_cl, side, Some(*price), *qty, Some(*cl))
            }
            _ => return None,
        };
        let lim = self.limits.clone();
        if let (Some(dd), Some(m)) = (lim.max_drawdown, mid) {
            let e = self.equity(m);
            let peak = self.peak_equity.map_or(e, |p| p.max(e));
            self.peak_equity = Some(peak);
            if peak - e > dd {
                self.killed = true;
            }
        }
        if self.killed {
            return Some((cl, RiskRule::KillSwitch, "kill switch engaged".into()));
        }
        if let Some(m) = lim.max_order_qty {
            if qty > m {
                return Some((cl, RiskRule::MaxOrderQty, format!("qty {qty} > {m}")));
            }
        }
        if let (Some(b), Some(p)) = (lim.collar_bps, price) {
            match mid {
                None => return Some((cl, RiskRule::NoReferencePrice, "no local mid".into())),
                Some(m) => {
                    let d = (p as f64 - m).abs() / m * 1e4;
                    if d > b {
                        return Some((cl, RiskRule::PriceCollar, format!("{d:.1} bps from mid > {b}")));
                    }
                }
            }
        }
        if let Some(m) = lim.max_position {
            let open = self.open_qty(side, replaced) + qty;
            let worst = match side {
                Side::Buy => self.position + open as i64,
                Side::Sell => self.position - open as i64,
            };
            if worst.unsigned_abs() > m {
                return Some((cl, RiskRule::MaxPosition, format!("worst-case position {worst} beyond {m}")));
            }
        }
        if let Some(m) = lim.max_open_orders {
            let n = self.open_orders().filter(|o| Some(o.cl) != replaced).count() as u32 + 1;
            if n > m {
                return Some((cl, RiskRule::MaxOpenOrders, format!("{n} open orders > {m}")));
            }
        }
        if let Some(m) = lim.max_orders_per_s {
            while self.sent.front().is_some_and(|&t| t <= now - 1_000_000_000) {
                self.sent.pop_front();
            }
            if self.sent.len() as u32 >= m {
                return Some((cl, RiskRule::MessageRate, format!("{} orders in the last second", self.sent.len())));
            }
        }
        None
    }

    /// Record a blocked action (and the order it would have created).
    pub fn on_blocked(&mut self, now: TsNs, a: &Action, cl: ClOrdId, rule: RiskRule, detail: String) {
        let rec = match a {
            Action::New { spec, .. } => Some((spec.side, spec.ord_type, spec.price, spec.qty)),
            Action::Replace { cl: old, price, qty, .. } => {
                self.orders.get(old).map(|o| (o.side, OrdType::Limit, Some(*price), *qty))
            }
            _ => None,
        };
        if let Some((side, ord_type, price, qty)) = rec {
            self.orders.insert(
                cl,
                OrderRec {
                    cl,
                    id: None,
                    side,
                    ord_type,
                    price,
                    qty,
                    leaves: 0,
                    filled: 0,
                    status: OrdStatus::RiskRejected,
                    cancel_pending: false,
                    replace_pending: None,
                    replaces: None,
                    replaced_by: None,
                    sent_ns: now,
                    reason: Some(rule.name().into()),
                },
            );
        }
        self.risk_events.push(RiskEvent { t: now, cl, rule, detail });
    }

    // ------------------------------------------------------------------------------------------- actions

    /// An action that was sent (after the risk check).
    pub fn on_action(&mut self, now: TsNs, a: &Action) {
        match a {
            Action::New { cl, spec } => {
                if !self.limits.is_off() {
                    self.sent.push_back(now);
                }
                self.orders.insert(
                    *cl,
                    OrderRec {
                        cl: *cl,
                        id: None,
                        side: spec.side,
                        ord_type: spec.ord_type,
                        price: spec.price,
                        qty: spec.qty,
                        leaves: spec.qty,
                        filled: 0,
                        status: OrdStatus::PendingNew,
                        cancel_pending: false,
                        replace_pending: None,
                        replaces: None,
                        replaced_by: None,
                        sent_ns: now,
                        reason: None,
                    },
                );
            }
            Action::Cancel { cl } | Action::ModifyQtyDown { cl, .. } => {
                if let Some(o) = self.orders.get_mut(cl) {
                    if o.status.is_open() {
                        o.cancel_pending = true;
                    }
                }
            }
            Action::Replace { cl, new_cl, price, qty } => {
                if !self.limits.is_off() {
                    self.sent.push_back(now);
                }
                let (side, ord_type) = match self.orders.get_mut(cl) {
                    Some(o) => {
                        if o.status.is_open() {
                            o.replace_pending = Some(*new_cl);
                        }
                        (o.side, o.ord_type)
                    }
                    None => (Side::Buy, OrdType::Limit),
                };
                self.orders.insert(
                    *new_cl,
                    OrderRec {
                        cl: *new_cl,
                        id: None,
                        side,
                        ord_type,
                        price: Some(*price),
                        qty: *qty,
                        leaves: *qty,
                        filled: 0,
                        status: OrdStatus::PendingNew,
                        cancel_pending: false,
                        replace_pending: None,
                        replaces: Some(*cl),
                        replaced_by: None,
                        sent_ns: now,
                        reason: None,
                    },
                );
            }
            Action::MassCancel { side } => {
                for o in self.orders.values_mut() {
                    if o.status.is_open() && side.is_none_or(|s| s == o.side) {
                        o.cancel_pending = true;
                    }
                }
            }
        }
    }

    // ------------------------------------------------------------------------------------------- reports

    /// A delivered execution report (`t`: local delivery time).
    pub fn on_report(&mut self, t: TsNs, r: &ExecReport) {
        match &r.r {
            Report::Ack { cl, id } => {
                if let Some(o) = self.orders.get_mut(cl) {
                    o.id = Some(*id);
                    if o.status == OrdStatus::PendingNew {
                        o.status = OrdStatus::Live;
                    }
                }
            }
            Report::Reject { cl, reason } => {
                let replaces = self.orders.get_mut(cl).and_then(|o| {
                    o.status = OrdStatus::Rejected;
                    o.leaves = 0;
                    o.reason = Some(format!("{reason:?}"));
                    o.replaces
                });
                if let Some(old) = replaces.and_then(|c| self.orders.get_mut(&c)) {
                    old.replace_pending = None;
                }
            }
            Report::Fill { cl, id, trade, price, qty, leaves, liq } => {
                let side = match self.orders.get_mut(cl) {
                    Some(o) => {
                        o.id.get_or_insert(*id);
                        o.filled += qty;
                        o.leaves = *leaves;
                        if o.status == OrdStatus::PendingNew {
                            o.status = OrdStatus::Live;
                        }
                        if *leaves == 0 && o.status == OrdStatus::Live {
                            o.status = OrdStatus::Filled;
                        }
                        o.side
                    }
                    None => return, // not an order of this account (cannot happen for kernel agents)
                };
                self.book_fill(t, r.engine_ts, *cl, *trade, side, *price, *qty, *liq);
            }
            Report::CancelAck { cl, qty, .. } => {
                if let Some(o) = self.orders.get_mut(cl) {
                    o.cancel_pending = false;
                    o.leaves = o.leaves.saturating_sub(*qty);
                    if o.leaves == 0 && o.status.is_open() {
                        o.status = OrdStatus::Cancelled;
                    }
                }
            }
            Report::CancelReject { cl, reason, new_cl } => {
                if let Some(o) = self.orders.get_mut(cl) {
                    o.cancel_pending = false;
                    if new_cl.is_some() {
                        o.replace_pending = None;
                    }
                }
                if let Some(n) = new_cl.and_then(|n| self.orders.get_mut(&n)) {
                    n.status = OrdStatus::Rejected;
                    n.leaves = 0;
                    n.reason = Some(format!("{reason:?}"));
                }
            }
            Report::ReplaceAck { cl, new_cl, new_id } => {
                if let Some(o) = self.orders.get_mut(cl) {
                    o.status = OrdStatus::Replaced;
                    o.leaves = 0;
                    o.replace_pending = None;
                    o.cancel_pending = false;
                    o.replaced_by = Some(*new_cl);
                }
                if let Some(n) = self.orders.get_mut(new_cl) {
                    n.id = Some(*new_id);
                    if n.status == OrdStatus::PendingNew {
                        n.status = OrdStatus::Live;
                    }
                }
            }
            Report::Expired { cl, qty, reason, .. } => {
                if let Some(o) = self.orders.get_mut(cl) {
                    o.leaves = o.leaves.saturating_sub(*qty);
                    if o.leaves == 0 && o.status.is_open() {
                        o.status = OrdStatus::Expired;
                        o.reason = Some(format!("{reason:?}"));
                    }
                }
            }
            Report::RiskReject { .. } => {}
        }
    }

    #[allow(clippy::too_many_arguments)]
    fn book_fill(
        &mut self,
        t: TsNs,
        engine_ts: TsNs,
        cl: ClOrdId,
        trade: u64,
        side: Side,
        price: Price,
        qty: Qty,
        liq: Liquidity,
    ) {
        let fee = self.fees.fee_milli(liq, qty);
        let sq = match side {
            Side::Buy => qty as i64,
            Side::Sell => -(qty as i64),
        };
        self.cash_milli -= sq as i128 * price as i128 * 1000 + fee;
        self.fees_milli += fee;
        self.position += sq;
        match side {
            Side::Buy => self.bought += qty,
            Side::Sell => self.sold += qty,
        }
        // FIFO: close lots of the opposite sign first, then open a lot with the rest
        let mut rest = sq;
        while rest != 0 {
            match self.lots.front_mut() {
                Some((lp, lq)) if (*lq > 0) != (rest > 0) => {
                    let m = rest.abs().min(lq.abs());
                    let closed = if *lq > 0 { m } else { -m }; // signed size of the lot part closed
                    self.realised_milli += (price - *lp) as i128 * closed as i128 * 1000;
                    *lq -= closed;
                    rest += closed;
                    if *lq == 0 {
                        self.lots.pop_front();
                    }
                }
                _ => {
                    self.lots.push_back((price, rest));
                    rest = 0;
                }
            }
        }
        self.fills.push(FillRec { t, engine_ts, cl, trade, side, price, qty, liq, fee_milli: fee as i64 });
    }

    // ------------------------------------------------------------------------------------------- T-18

    /// Accounting identity (T-18), checked exactly in integers:
    /// 1. position, cash and fees equal their recomputation from the fill list;
    /// 2. for every mark P, C + q·P = realised − fees + Σ_lots (P − p_lot)·q_lot (checked at the last fill price
    ///    and at 0);
    /// 3. the open lots sum to the position and are all of one sign;
    /// 4. no order is overfilled: filled + leaves ≤ qty.
    pub fn audit(&self) -> Result<(), String> {
        let (mut q, mut cash, mut fees) = (0i64, 0i128, 0i128);
        for f in &self.fills {
            let sq = if f.side == Side::Buy { f.qty as i64 } else { -(f.qty as i64) };
            q += sq;
            fees += f.fee_milli as i128;
            cash -= sq as i128 * f.price as i128 * 1000 + f.fee_milli as i128;
            if f.fee_milli as i128 != self.fees.fee_milli(f.liq, f.qty) {
                return Err(format!("fill {} fee {} != schedule", f.trade, f.fee_milli));
            }
        }
        if q != self.position || cash != self.cash_milli || fees != self.fees_milli {
            return Err(format!(
                "recomputed q {q} cash {cash} fees {fees} != booked {} {} {}",
                self.position, self.cash_milli, self.fees_milli
            ));
        }
        let lot_q: i64 = self.lots.iter().map(|l| l.1).sum();
        if lot_q != self.position || !(self.lots.iter().all(|l| l.1 > 0) || self.lots.iter().all(|l| l.1 < 0)) {
            return Err(format!("lots {:?} do not match position {}", self.lots, self.position));
        }
        let marks = [0, self.fills.last().map_or(0, |f| f.price)];
        for p in marks {
            let lhs = self.cash_milli + self.position as i128 * p as i128 * 1000;
            let unreal: i128 = self.lots.iter().map(|&(lp, lq)| (p - lp) as i128 * lq as i128 * 1000).sum();
            let rhs = self.realised_milli - self.fees_milli + unreal;
            if lhs != rhs {
                return Err(format!("identity fails at mark {p}: C + qP = {lhs}, realised - fees + unrealised = {rhs}"));
            }
        }
        for o in self.orders.values() {
            if o.filled + o.leaves > o.qty {
                return Err(format!("order {} overfilled: filled {} + leaves {} > qty {}", o.cl, o.filled, o.leaves, o.qty));
            }
        }
        Ok(())
    }
}
