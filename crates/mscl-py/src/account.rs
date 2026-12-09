//! Python views of a strategy's account (`strategy_interface.md` §5–§7; `mscl_kernel::account`).
//!
//! Every object here is a snapshot taken when it is requested; the kernel keeps updating the account.

use mscl_core::{OrdType, Side};
use mscl_kernel::account::{Account, FeeSchedule, OrderRec, RiskLimits};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::PyDict;
use std::collections::HashMap;

fn side_str(s: Side) -> &'static str {
    match s {
        Side::Buy => "B",
        Side::Sell => "S",
    }
}

/// Position, cash and P&L (price units, e.g. 1e-4 $; quantities in shares).
#[pyclass(module = "mscl_v2._core", name = "Position", frozen)]
pub struct Position {
    /// Signed position.
    #[pyo3(get)]
    qty: i64,
    /// −Σ signed price·qty − Σ fees.
    #[pyo3(get)]
    cash: f64,
    /// Net fees paid (rebates negative).
    #[pyo3(get)]
    fees: f64,
    /// FIFO-realised P&L before fees.
    #[pyo3(get)]
    realised: f64,
    #[pyo3(get)]
    bought: u64,
    #[pyo3(get)]
    sold: u64,
    #[pyo3(get)]
    n_fills: usize,
    /// Open FIFO lots: (price, signed qty).
    #[pyo3(get)]
    lots: Vec<(i64, i64)>,
}

#[pymethods]
impl Position {
    /// Unrealised P&L of the open lots at `mark`.
    fn unrealised(&self, mark: f64) -> f64 {
        self.lots.iter().map(|&(p, q)| (mark - p as f64) * q as f64).sum()
    }
    /// Mark-to-market equity C + q·mark (= realised − fees + unrealised).
    fn mtm(&self, mark: f64) -> f64 {
        self.cash + self.qty as f64 * mark
    }
    fn __repr__(&self) -> String {
        format!(
            "Position(qty={}, cash={:.1}, fees={:.1}, realised={:.1}, n_fills={})",
            self.qty, self.cash, self.fees, self.realised, self.n_fills
        )
    }
}

impl Position {
    pub fn from_account(a: &Account) -> Self {
        Position {
            qty: a.position,
            cash: a.cash(),
            fees: a.fees_paid(),
            realised: a.realised(),
            bought: a.bought,
            sold: a.sold,
            n_fills: a.fills.len(),
            lots: a.lots.iter().copied().collect(),
        }
    }
}

/// One own order as the strategy knows it.
#[pyclass(module = "mscl_v2._core", name = "Order", frozen)]
pub struct Order {
    #[pyo3(get)]
    cl_ord_id: u64,
    /// Exchange id (from the ack); None while pending.
    #[pyo3(get)]
    order_id: Option<u64>,
    /// "B" or "S".
    #[pyo3(get)]
    side: &'static str,
    /// "LIMIT" or "MARKET".
    #[pyo3(get)]
    r#type: &'static str,
    #[pyo3(get)]
    price: Option<i64>,
    #[pyo3(get)]
    qty: u64,
    #[pyo3(get)]
    leaves: u64,
    #[pyo3(get)]
    filled: u64,
    /// pending_new, live, filled, cancelled, rejected, expired, replaced or risk_rejected.
    #[pyo3(get)]
    status: &'static str,
    #[pyo3(get)]
    cancel_pending: bool,
    #[pyo3(get)]
    replace_pending: Option<u64>,
    #[pyo3(get)]
    replaces: Option<u64>,
    #[pyo3(get)]
    replaced_by: Option<u64>,
    #[pyo3(get)]
    sent_ns: i64,
    #[pyo3(get)]
    reason: Option<String>,
    #[pyo3(get)]
    tag: Option<String>,
}

#[pymethods]
impl Order {
    #[getter]
    fn is_open(&self) -> bool {
        self.status == "pending_new" || self.status == "live"
    }
    fn __repr__(&self) -> String {
        format!(
            "Order(cl_ord_id={}, side={}, price={:?}, qty={}, leaves={}, filled={}, status={})",
            self.cl_ord_id, self.side, self.price, self.qty, self.leaves, self.filled, self.status
        )
    }
}

impl Order {
    pub fn from_rec(o: &OrderRec, tags: &HashMap<u64, String>) -> Self {
        Order {
            cl_ord_id: o.cl,
            order_id: o.id,
            side: side_str(o.side),
            r#type: if o.ord_type == OrdType::Market { "MARKET" } else { "LIMIT" },
            price: o.price,
            qty: o.qty,
            leaves: o.leaves,
            filled: o.filled,
            status: o.status.name(),
            cancel_pending: o.cancel_pending,
            replace_pending: o.replace_pending,
            replaces: o.replaces,
            replaced_by: o.replaced_by,
            sent_ns: o.sent_ns,
            reason: o.reason.clone(),
            tag: tags.get(&o.cl).cloned().or_else(|| o.replaces.and_then(|r| tags.get(&r).cloned())),
        }
    }
}

// ------------------------------------------------------------------------------------------------ configuration

fn get_f64(d: &Bound<'_, PyDict>, k: &str) -> PyResult<Option<f64>> {
    match d.get_item(k)? {
        Some(v) if !v.is_none() => Ok(Some(v.extract()?)),
        _ => Ok(None),
    }
}

fn check_keys(d: &Bound<'_, PyDict>, allowed: &[&str], what: &str) -> PyResult<()> {
    for k in d.keys() {
        let k: String = k.extract()?;
        if !allowed.contains(&k.as_str()) {
            return Err(PyValueError::new_err(format!("unknown {what} key {k:?}; allowed: {allowed:?}")));
        }
    }
    Ok(())
}

/// Per-share amount in price units (e.g. 30.0 = $0.0030 at 1e-4 $) to exact thousandths.
fn milli(x: f64, k: &str) -> PyResult<i64> {
    let m = (x * 1000.0).round();
    if ((x * 1000.0) - m).abs() > 1e-6 {
        return Err(PyValueError::new_err(format!("fee {k} = {x} is finer than 1/1000 of a price unit")));
    }
    Ok(m as i64)
}

/// `fees`: {"take_fee", "make_rebate", "hidden_make_rebate"} per share in price units, and "source" (required when
/// any value is non-zero: fee numbers must come from the published schedule of the simulated date).
pub fn parse_fees(d: Option<&Bound<'_, PyDict>>) -> PyResult<FeeSchedule> {
    let Some(d) = d else { return Ok(FeeSchedule::default()) };
    check_keys(d, &["take_fee", "make_rebate", "hidden_make_rebate", "source"], "fees")?;
    let f = FeeSchedule {
        take_fee_milli: milli(get_f64(d, "take_fee")?.unwrap_or(0.0), "take_fee")?,
        make_rebate_milli: milli(get_f64(d, "make_rebate")?.unwrap_or(0.0), "make_rebate")?,
        hidden_make_rebate_milli: milli(get_f64(d, "hidden_make_rebate")?.unwrap_or(0.0), "hidden_make_rebate")?,
        source: match d.get_item("source")? {
            Some(s) => s.extract()?,
            None => "none".into(),
        },
    };
    let nonzero = f.take_fee_milli != 0 || f.make_rebate_milli != 0 || f.hidden_make_rebate_milli != 0;
    if nonzero && (f.source.trim().is_empty() || f.source == "none") {
        return Err(PyValueError::new_err("non-zero fees need a 'source' (the published schedule they come from)"));
    }
    Ok(f)
}

/// `risk`: max_order_qty, max_position, collar_bps, max_orders_per_s, max_open_orders, max_drawdown (§7).
pub fn parse_risk(d: Option<&Bound<'_, PyDict>>) -> PyResult<RiskLimits> {
    let Some(d) = d else { return Ok(RiskLimits::default()) };
    check_keys(
        d,
        &["max_order_qty", "max_position", "collar_bps", "max_orders_per_s", "max_open_orders", "max_drawdown"],
        "risk",
    )?;
    let pos = |k: &str| -> PyResult<Option<f64>> {
        match get_f64(d, k)? {
            Some(v) if v <= 0.0 || !v.is_finite() => Err(PyValueError::new_err(format!("risk {k} must be > 0"))),
            v => Ok(v),
        }
    };
    Ok(RiskLimits {
        max_order_qty: pos("max_order_qty")?.map(|v| v as u64),
        max_position: pos("max_position")?.map(|v| v as u64),
        collar_bps: pos("collar_bps")?,
        max_orders_per_s: pos("max_orders_per_s")?.map(|v| v as u32),
        max_open_orders: pos("max_open_orders")?.map(|v| v as u32),
        max_drawdown: pos("max_drawdown")?,
    })
}
