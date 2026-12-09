//! Python objects for market data, trade prints and execution reports, and the string forms of enums.

use mscl_core::*;
use mscl_kernel::{ExecReport as KReport, MdMsg, Report};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use serde::Serialize;

pub fn side_str(s: Side) -> &'static str {
    match s {
        Side::Buy => "B",
        Side::Sell => "S",
    }
}

pub fn parse_side(s: &str) -> PyResult<Side> {
    match s.to_ascii_lowercase().as_str() {
        "b" | "buy" | "bid" => Ok(Side::Buy),
        "s" | "sell" | "ask" | "offer" => Ok(Side::Sell),
        _ => Err(PyValueError::new_err(format!("side must be 'B' or 'S', got {s:?}"))),
    }
}

pub fn session_str(s: SessionState) -> &'static str {
    match s {
        SessionState::Closed => "closed",
        SessionState::Continuous => "continuous",
        SessionState::Halted => "halted",
    }
}

/// Variant name of a reason enum (its serde name, e.g. "PostOnlyWouldTake").
pub fn enum_name<T: Serialize>(x: &T) -> String {
    serde_json::to_value(x).ok().and_then(|v| v.as_str().map(str::to_owned)).unwrap_or_default()
}

/// A market-data message (book change, BBO, level, snapshot, trade or session), as delivered to the strategy.
#[pyclass(frozen, module = "mscl_v2._core", name = "MarketData")]
pub struct MarketData {
    /// "add", "execute", "reduce", "delete", "trade", "session", "level", "bbo" or "snapshot".
    #[pyo3(get)]
    kind: &'static str,
    #[pyo3(get)]
    side: Option<&'static str>,
    #[pyo3(get)]
    order_id: Option<u64>,
    #[pyo3(get)]
    price: Option<i64>,
    #[pyo3(get)]
    qty: Option<u64>,
    /// Number of displayed orders at the level (MBP "level" messages).
    #[pyo3(get)]
    count: Option<u32>,
    #[pyo3(get)]
    trade_id: Option<u64>,
    #[pyo3(get)]
    hidden: Option<bool>,
    #[pyo3(get)]
    state: Option<&'static str>,
    #[pyo3(get)]
    bid: Option<(i64, u64)>,
    #[pyo3(get)]
    ask: Option<(i64, u64)>,
    #[pyo3(get)]
    bids: Option<Vec<(i64, u64, u32)>>,
    #[pyo3(get)]
    asks: Option<Vec<(i64, u64, u32)>>,
}

impl MarketData {
    fn empty(kind: &'static str) -> Self {
        MarketData {
            kind,
            side: None,
            order_id: None,
            price: None,
            qty: None,
            count: None,
            trade_id: None,
            hidden: None,
            state: None,
            bid: None,
            ask: None,
            bids: None,
            asks: None,
        }
    }

    pub fn from_msg(m: &MdMsg) -> Self {
        match m {
            MdMsg::Add { id, side, price, qty } => MarketData {
                side: Some(side_str(*side)),
                order_id: Some(*id),
                price: Some(*price),
                qty: Some(*qty),
                ..Self::empty("add")
            },
            MdMsg::Execute { id, side, price, qty, trade } => MarketData {
                side: Some(side_str(*side)),
                order_id: Some(*id),
                price: Some(*price),
                qty: Some(*qty),
                trade_id: Some(*trade),
                hidden: Some(false),
                ..Self::empty("execute")
            },
            MdMsg::Reduce { id, side, price, qty } => MarketData {
                side: Some(side_str(*side)),
                order_id: Some(*id),
                price: Some(*price),
                qty: Some(*qty),
                ..Self::empty("reduce")
            },
            MdMsg::Delete { id, side, price } => MarketData {
                side: Some(side_str(*side)),
                order_id: Some(*id),
                price: Some(*price),
                ..Self::empty("delete")
            },
            MdMsg::Trade { side, price, qty, trade, hidden } => MarketData {
                side: Some(side_str(*side)),
                price: Some(*price),
                qty: Some(*qty),
                trade_id: Some(*trade),
                hidden: Some(*hidden),
                ..Self::empty("trade")
            },
            MdMsg::Session { state } => MarketData { state: Some(session_str(*state)), ..Self::empty("session") },
            MdMsg::Level { side, price, qty, count } => MarketData {
                side: Some(side_str(*side)),
                price: Some(*price),
                qty: Some(*qty),
                count: Some(*count),
                ..Self::empty("level")
            },
            MdMsg::Bbo { bid, ask } => MarketData { bid: *bid, ask: *ask, ..Self::empty("bbo") },
            MdMsg::Snapshot { bids, asks } => {
                MarketData { bids: Some(bids.clone()), asks: Some(asks.clone()), ..Self::empty("snapshot") }
            }
        }
    }
}

#[pymethods]
impl MarketData {
    fn __repr__(&self) -> String {
        let mut f = vec![format!("kind={:?}", self.kind)];
        macro_rules! opt {
            ($n:ident) => {
                if let Some(v) = &self.$n {
                    f.push(format!("{}={:?}", stringify!($n), v));
                }
            };
        }
        opt!(side);
        opt!(order_id);
        opt!(price);
        opt!(qty);
        opt!(count);
        opt!(trade_id);
        opt!(hidden);
        opt!(state);
        opt!(bid);
        opt!(ask);
        opt!(bids);
        opt!(asks);
        format!("MarketData({})", f.join(", "))
    }
}

/// A public trade print: every execution, displayed or hidden, at every subscription level.
#[pyclass(frozen, module = "mscl_v2._core", name = "TradePrint")]
pub struct TradePrint {
    #[pyo3(get)]
    price: i64,
    #[pyo3(get)]
    qty: u64,
    #[pyo3(get)]
    trade_id: u64,
    /// Side of the resting order; the aggressor is the other side.
    #[pyo3(get)]
    resting_side: &'static str,
    #[pyo3(get)]
    aggressor_side: &'static str,
    /// Executed against non-displayed interest.
    #[pyo3(get)]
    hidden: bool,
}

impl TradePrint {
    pub fn from_msg(m: &MdMsg) -> Option<Self> {
        let (side, price, qty, trade, hidden) = match *m {
            MdMsg::Execute { side, price, qty, trade, .. } => (side, price, qty, trade, false),
            MdMsg::Trade { side, price, qty, trade, hidden } => (side, price, qty, trade, hidden),
            _ => return None,
        };
        Some(TradePrint {
            price,
            qty,
            trade_id: trade,
            resting_side: side_str(side),
            aggressor_side: side_str(side.opposite()),
            hidden,
        })
    }
}

#[pymethods]
impl TradePrint {
    fn __repr__(&self) -> String {
        format!(
            "TradePrint(price={}, qty={}, trade_id={}, aggressor_side={:?}, hidden={})",
            self.price,
            self.qty,
            self.trade_id,
            self.aggressor_side,
            if self.hidden { "True" } else { "False" }
        )
    }
}

/// An execution report for one of the strategy's orders.
#[pyclass(frozen, module = "mscl_v2._core", name = "ExecReport")]
pub struct ExecReport {
    /// "ack", "reject", "fill", "cancel_ack", "cancel_reject", "replace_ack", "expired", or "risk_reject" (blocked
    /// locally by the strategy's own risk limits; `reason` names the rule).
    #[pyo3(get)]
    kind: &'static str,
    #[pyo3(get)]
    cl_ord_id: u64,
    /// Public exchange order id (as on the MBO feed: a keyed permutation of the engine id); None for rejects.
    #[pyo3(get)]
    order_id: Option<u64>,
    /// Engine time of the event; the strategy receives it later (ack latency).
    #[pyo3(get)]
    engine_ts: i64,
    /// Sequence number on the strategy's own order-entry session (1, 2, …); 0 for local risk rejects.
    #[pyo3(get)]
    seq: u64,
    #[pyo3(get)]
    reason: Option<String>,
    #[pyo3(get)]
    trade_id: Option<u64>,
    #[pyo3(get)]
    price: Option<i64>,
    /// Fill: executed quantity; cancel_ack: cancelled quantity; expired: expired quantity.
    #[pyo3(get)]
    qty: Option<u64>,
    #[pyo3(get)]
    leaves: Option<u64>,
    /// "add", "hidden_add" (resting) or "remove" (aggressor).
    #[pyo3(get)]
    liquidity: Option<&'static str>,
    /// replace_ack: the replacement; cancel_reject of a replace: the replacement that was never created.
    #[pyo3(get)]
    new_cl_ord_id: Option<u64>,
    #[pyo3(get)]
    new_order_id: Option<u64>,
}

impl ExecReport {
    pub fn from_report(r: &KReport) -> Self {
        let mut o = ExecReport {
            kind: "",
            cl_ord_id: 0,
            order_id: None,
            engine_ts: r.engine_ts,
            seq: r.seq,
            reason: None,
            trade_id: None,
            price: None,
            qty: None,
            leaves: None,
            liquidity: None,
            new_cl_ord_id: None,
            new_order_id: None,
        };
        match &r.r {
            Report::Ack { cl, id } => {
                o.kind = "ack";
                o.cl_ord_id = *cl;
                o.order_id = Some(*id);
            }
            Report::Reject { cl, reason } => {
                o.kind = "reject";
                o.cl_ord_id = *cl;
                o.reason = Some(enum_name(reason));
            }
            Report::Fill { cl, id, trade, price, qty, leaves, liq } => {
                o.kind = "fill";
                o.cl_ord_id = *cl;
                o.order_id = Some(*id);
                o.trade_id = Some(*trade);
                o.price = Some(*price);
                o.qty = Some(*qty);
                o.leaves = Some(*leaves);
                o.liquidity = Some(match liq {
                    Liquidity::Add => "add",
                    Liquidity::HiddenAdd => "hidden_add",
                    Liquidity::Remove => "remove",
                });
            }
            Report::CancelAck { cl, id, qty } => {
                o.kind = "cancel_ack";
                o.cl_ord_id = *cl;
                o.order_id = Some(*id);
                o.qty = Some(*qty);
            }
            Report::CancelReject { cl, reason, new_cl } => {
                o.kind = "cancel_reject";
                o.cl_ord_id = *cl;
                o.reason = Some(enum_name(reason));
                o.new_cl_ord_id = *new_cl;
            }
            Report::ReplaceAck { cl, new_cl, new_id } => {
                o.kind = "replace_ack";
                o.cl_ord_id = *cl;
                o.new_cl_ord_id = Some(*new_cl);
                o.new_order_id = Some(*new_id);
            }
            Report::Expired { cl, id, qty, reason } => {
                o.kind = "expired";
                o.cl_ord_id = *cl;
                o.order_id = Some(*id);
                o.qty = Some(*qty);
                o.reason = Some(enum_name(reason));
            }
            Report::RiskReject { cl, rule } => {
                o.kind = "risk_reject";
                o.cl_ord_id = *cl;
                o.reason = Some(rule.name().to_owned());
            }
        }
        o
    }
}

#[pymethods]
impl ExecReport {
    fn __repr__(&self) -> String {
        let mut f = vec![format!("kind={:?}", self.kind), format!("cl_ord_id={}", self.cl_ord_id)];
        macro_rules! opt {
            ($n:ident) => {
                if let Some(v) = &self.$n {
                    f.push(format!("{}={:?}", stringify!($n), v));
                }
            };
        }
        opt!(order_id);
        opt!(reason);
        opt!(trade_id);
        opt!(price);
        opt!(qty);
        opt!(leaves);
        opt!(liquidity);
        opt!(new_cl_ord_id);
        opt!(new_order_id);
        f.push(format!("engine_ts={}", self.engine_ts));
        format!("ExecReport({})", f.join(", "))
    }
}
