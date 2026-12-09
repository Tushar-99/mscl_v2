//! A Python strategy as a kernel agent (`strategy_interface.md` §1–2).
//!
//! * The strategy holds a `Context`. Its actions are buffered during a callback and handed to the kernel when the
//!   callback returns, in order, with the client ids that `Context` already returned to the strategy.
//! * `BookView` is the strategy's own reconstruction of the market from the messages delivered to it (the same
//!   `LocalBook` code the kernel uses). It never touches the engine's book.
//! * A Python exception stops the strategy and is raised from `Simulation.run_until`.

use crate::account::{Order, Position};
use crate::objects::{parse_side, session_str, ExecReport, MarketData, TradePrint};
use mscl_core::*;
use mscl_kernel::account::Account;
use mscl_kernel::testkit::{digest_hash, digest_local};
use mscl_kernel::{Agent, ClOrdId, Ctx, ExecReport as KReport, LocalBook, MdMsg, OrderSpec, Subscription};
use pyo3::exceptions::{PyRuntimeError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList};
use std::cell::RefCell;
use std::collections::HashMap;
use std::rc::Rc;

pub fn sub_str(s: &Subscription) -> String {
    match s {
        Subscription::None => "none".into(),
        Subscription::L1 => "l1".into(),
        Subscription::Mbo => "mbo".into(),
        Subscription::Mbp { depth } => format!("mbp:{depth}"),
        Subscription::Snapshot { depth, every_ns } => format!("snapshot:{depth}:{every_ns}"),
    }
}

/// The strategy's market view, built only from messages delivered to it (lags the true book by the feed latency).
#[pyclass(unsendable, module = "mscl_v2._core", name = "BookView")]
pub struct BookView {
    pub(crate) inner: LocalBook,
}

#[pymethods]
impl BookView {
    /// Best (price, displayed qty) on a side, or None.
    fn best(&self, side: &str) -> PyResult<Option<(i64, u64)>> {
        Ok(self.inner.best(parse_side(side)?))
    }
    /// Up to `n` levels from the best: (price, displayed qty, number of orders; 0 when unknown at L1).
    #[pyo3(signature = (side, n = 10))]
    fn levels(&self, side: &str, n: usize) -> PyResult<Vec<(i64, u64, u32)>> {
        Ok(self.inner.levels(parse_side(side)?, n))
    }
    /// MBO only: visible orders at a price in feed arrival order, (order_id, displayed qty). The strategy's
    /// estimate of queue priority (hidden orders and ELO classes are invisible, as for a real participant).
    fn orders_at(&self, side: &str, price: i64) -> PyResult<Vec<(u64, u64)>> {
        Ok(self.inner.orders_at(parse_side(side)?, price))
    }
    /// Mid price in price units (float), when both sides are known.
    fn mid(&self) -> Option<f64> {
        match (self.inner.best(Side::Buy), self.inner.best(Side::Sell)) {
            (Some((b, _)), Some((a, _))) => Some((b + a) as f64 / 2.0),
            _ => None,
        }
    }
    #[getter]
    fn session(&self) -> Option<&'static str> {
        self.inner.session().map(session_str)
    }
    #[getter]
    fn last_trade(&self) -> Option<(i64, u64)> {
        self.inner.last_trade()
    }
    /// Feed sequence number of the last delivered packet (0 = none yet).
    #[getter]
    fn feed_seq(&self) -> u64 {
        self.inner.feed_seq
    }
    #[getter]
    fn subscription(&self) -> String {
        sub_str(&self.inner.subscription())
    }
    /// Hash of the full view (audit tests compare it with the publisher's state; T-19).
    fn digest(&self) -> u64 {
        digest_hash(&digest_local(&self.inner))
    }
}

pub(crate) enum PyAct {
    Submit(OrderSpec, ClOrdId),
    Cancel(ClOrdId),
    Modify(ClOrdId, Qty),
    Replace(ClOrdId, Price, Qty, ClOrdId),
    Mass(Option<Side>),
    Timer(TsNs, u64),
}

/// The strategy's only handle on the simulation (`strategy_interface.md` §2).
#[pyclass(unsendable, module = "mscl_v2._core", name = "Context")]
pub struct Context {
    now_ns: i64,
    owner: u32,
    in_cb: bool,
    next_cl: u64,
    pub(crate) acts: Vec<PyAct>,
    book: Py<BookView>,
    rng: Py<PyAny>,
    tags: Vec<String>,
    tag_ids: HashMap<String, u64>,
    pub(crate) logs: Py<PyList>,
    acct: Option<Rc<RefCell<Account>>>,
    order_tags: HashMap<u64, String>,
}

impl Context {
    fn check(&self) -> PyResult<()> {
        if self.in_cb {
            Ok(())
        } else {
            Err(PyRuntimeError::new_err("Context actions are only valid inside a strategy callback"))
        }
    }
    fn cl(&mut self) -> ClOrdId {
        self.next_cl += 1;
        self.next_cl
    }
    pub(crate) fn tag_name(&self, id: u64) -> &str {
        &self.tags[id as usize]
    }
    pub(crate) fn set_account(&mut self, a: Rc<RefCell<Account>>) {
        self.acct = Some(a);
    }
    pub(crate) fn order_tags(&self) -> &HashMap<u64, String> {
        &self.order_tags
    }
    fn acct(&self) -> PyResult<std::cell::Ref<'_, Account>> {
        self.acct.as_ref().map(|a| a.borrow()).ok_or_else(|| PyRuntimeError::new_err("no account attached"))
    }
}

#[pymethods]
impl Context {
    /// Local time (ns since midnight, exchange clock): delivery time of the current callback's message.
    #[getter]
    fn now_ns(&self) -> i64 {
        self.now_ns
    }
    #[getter]
    fn owner(&self) -> u32 {
        self.owner
    }
    #[getter]
    fn book(&self, py: Python<'_>) -> Py<BookView> {
        self.book.clone_ref(py)
    }
    /// numpy.random.Generator on the strategy's own kernel stream (Philox, stream 100 + owner).
    #[getter]
    fn rng(&self, py: Python<'_>) -> Py<PyAny> {
        self.rng.clone_ref(py)
    }

    /// Position, cash, fees and P&L from the fills delivered so far (a snapshot).
    #[getter]
    fn position(&self) -> PyResult<Position> {
        let a = self.acct()?;
        Ok(Position::from_account(&a))
    }

    /// Own open orders (pending or live) as known from own actions and delivered reports; may be stale.
    #[getter]
    fn orders(&self) -> PyResult<Vec<Order>> {
        let a = self.acct()?;
        Ok(a.open_orders().map(|o| Order::from_rec(o, &self.order_tags)).collect())
    }

    /// One own order by client id (any status), or None.
    fn order(&self, cl_ord_id: u64) -> PyResult<Option<Order>> {
        Ok(self.acct()?.order(cl_ord_id).map(|o| Order::from_rec(o, &self.order_tags)))
    }

    /// Risk limits in force, whether the kill switch is engaged, and the number of blocked actions.
    #[getter]
    fn risk(&self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        let a = self.acct()?;
        let v = serde_json::json!({"limits": a.limits, "killed": a.killed, "blocked": a.risk_events.len()});
        Ok(py.import("json")?.getattr("loads")?.call1((v.to_string(),))?.unbind())
    }

    /// Submit an order; returns its client order id. Prices are integers in 1e-4 currency units. `tag`: a label kept
    /// with the order (and its replacements) in `ctx.orders` and the run record.
    #[pyo3(signature = (side, qty, price=None, tif="DAY", r#type="LIMIT", post_only=false, display_qty=None, hidden=false, stp=false, tag=None))]
    #[allow(clippy::too_many_arguments)]
    fn submit(
        &mut self,
        side: &str,
        qty: u64,
        price: Option<i64>,
        tif: &str,
        r#type: &str,
        post_only: bool,
        display_qty: Option<u64>,
        hidden: bool,
        stp: bool,
        tag: Option<String>,
    ) -> PyResult<u64> {
        self.check()?;
        let side = parse_side(side)?;
        let mut spec = match r#type.to_ascii_uppercase().as_str() {
            "LIMIT" => {
                let p = price.ok_or_else(|| PyValueError::new_err("a limit order needs a price"))?;
                OrderSpec::limit(side, p, qty)
            }
            "MARKET" => {
                if price.is_some() {
                    return Err(PyValueError::new_err("a market order takes no price"));
                }
                OrderSpec::market(side, qty)
            }
            t => return Err(PyValueError::new_err(format!("type must be LIMIT or MARKET, got {t:?}"))),
        };
        if spec.ord_type == OrdType::Limit {
            spec.tif = match tif.to_ascii_uppercase().as_str() {
                "DAY" => Tif::Day,
                "IOC" => Tif::Ioc,
                "FOK" => Tif::Fok,
                t => return Err(PyValueError::new_err(format!("tif must be DAY, IOC or FOK, got {t:?}"))),
            };
        }
        spec.post_only = post_only;
        spec.display = display_qty;
        spec.non_displayed = hidden;
        spec.stp = stp;
        let cl = self.cl();
        self.acts.push(PyAct::Submit(spec, cl));
        if let Some(t) = tag {
            self.order_tags.insert(cl, t);
        }
        Ok(cl)
    }

    fn cancel(&mut self, cl_ord_id: u64) -> PyResult<()> {
        self.check()?;
        self.acts.push(PyAct::Cancel(cl_ord_id));
        Ok(())
    }

    /// Reduce the order's total quantity to `new_qty` (keeps priority; 0 cancels).
    fn modify_qty_down(&mut self, cl_ord_id: u64, new_qty: u64) -> PyResult<()> {
        self.check()?;
        self.acts.push(PyAct::Modify(cl_ord_id, new_qty));
        Ok(())
    }

    /// Cancel/replace (new priority); returns the replacement's client order id.
    fn replace(&mut self, cl_ord_id: u64, new_price: i64, new_qty: u64) -> PyResult<u64> {
        self.check()?;
        let n = self.cl();
        self.acts.push(PyAct::Replace(cl_ord_id, new_price, new_qty, n));
        Ok(n)
    }

    #[pyo3(signature = (side=None))]
    fn mass_cancel(&mut self, side: Option<&str>) -> PyResult<()> {
        self.check()?;
        let s = side.map(parse_side).transpose()?;
        self.acts.push(PyAct::Mass(s));
        Ok(())
    }

    /// Call `on_timer(t_ns, tag)` after `delay_ns` of local time (no network latency).
    #[pyo3(signature = (delay_ns, tag=""))]
    fn set_timer(&mut self, delay_ns: i64, tag: &str) -> PyResult<()> {
        self.check()?;
        if delay_ns < 0 {
            return Err(PyValueError::new_err("delay_ns must be >= 0"));
        }
        let id = match self.tag_ids.get(tag) {
            Some(&i) => i,
            None => {
                let i = self.tags.len() as u64;
                self.tags.push(tag.to_owned());
                self.tag_ids.insert(tag.to_owned(), i);
                i
            }
        };
        self.acts.push(PyAct::Timer(delay_ns, id));
        Ok(())
    }

    /// Strategy-side diagnostics, kept in the run record: `Simulation.strategy_log(owner)`.
    #[pyo3(signature = (**fields))]
    fn log(&self, py: Python<'_>, fields: Option<&Bound<'_, PyDict>>) -> PyResult<()> {
        let d = PyDict::new(py);
        d.set_item("t_ns", self.now_ns)?;
        if let Some(f) = fields {
            d.update(f.as_mapping())?;
        }
        self.logs.bind(py).append(d)
    }
}

/// Bound methods of the strategy object, looked up once.
struct Methods {
    start: Option<Py<PyAny>>,
    md: Option<Py<PyAny>>,
    trade: Option<Py<PyAny>>,
    report: Option<Py<PyAny>>,
    timer: Option<Py<PyAny>>,
    session: Option<Py<PyAny>>,
    end: Option<Py<PyAny>>,
    packet: Option<Py<PyAny>>,
}

pub(crate) struct PyAgent {
    ctx: Py<Context>,
    book: Py<BookView>,
    m: Methods,
    batch: bool,
    err: Rc<RefCell<Option<PyErr>>>,
    dead: bool,
}

impl PyAgent {
    pub(crate) fn new(
        py: Python<'_>,
        obj: Py<PyAny>,
        owner: u32,
        sub: Subscription,
        rng: Py<PyAny>,
        batch: bool,
        err: Rc<RefCell<Option<PyErr>>>,
    ) -> PyResult<(Self, Py<Context>)> {
        let b = obj.bind(py);
        let get = |name: &str| -> PyResult<Option<Py<PyAny>>> {
            match b.getattr(name) {
                Ok(m) if m.is_callable() => Ok(Some(m.unbind())),
                Ok(_) => Err(PyValueError::new_err(format!("strategy attribute {name} is not callable"))),
                Err(_) => Ok(None),
            }
        };
        let m = Methods {
            start: get("on_start")?,
            md: get("on_market_data")?,
            trade: get("on_trade")?,
            report: get("on_execution_report")?,
            timer: get("on_timer")?,
            session: get("on_session")?,
            end: get("on_end")?,
            packet: get("on_packet")?,
        };
        if batch && m.packet.is_none() {
            return Err(PyValueError::new_err("batch=True needs an on_packet(msgs) method"));
        }
        let book = Py::new(py, BookView { inner: LocalBook::new(sub) })?;
        let ctx = Py::new(
            py,
            Context {
                now_ns: 0,
                owner,
                in_cb: false,
                next_cl: 0,
                acts: Vec::new(),
                book: book.clone_ref(py),
                rng,
                tags: Vec::new(),
                tag_ids: HashMap::new(),
                logs: PyList::empty(py).unbind(),
                acct: None,
                order_tags: HashMap::new(),
            },
        )?;
        let a = PyAgent { ctx: ctx.clone_ref(py), book, m, batch, err, dead: false };
        Ok((a, ctx))
    }

    fn enter(&self, py: Python<'_>, cx: &Ctx) {
        let mut c = self.ctx.bind(py).borrow_mut();
        c.now_ns = cx.now();
        c.in_cb = true;
    }

    /// End of a callback: hand the buffered actions to the kernel, or stop the strategy on error.
    fn leave(&mut self, py: Python<'_>, cx: &mut Ctx, r: PyResult<()>) {
        let acts = {
            let mut c = self.ctx.bind(py).borrow_mut();
            c.in_cb = false;
            std::mem::take(&mut c.acts)
        };
        if let Err(e) = r {
            self.dead = true;
            *self.err.borrow_mut() = Some(e);
            return;
        }
        for a in acts {
            match a {
                PyAct::Submit(spec, cl) => {
                    let got = cx.submit(spec);
                    assert_eq!(got, cl, "client id out of step with the kernel");
                }
                PyAct::Cancel(cl) => cx.cancel(cl),
                PyAct::Modify(cl, q) => cx.modify_qty_down(cl, q),
                PyAct::Replace(cl, p, q, n) => {
                    let got = cx.replace(cl, p, q);
                    assert_eq!(got, n, "client id out of step with the kernel");
                }
                PyAct::Mass(s) => cx.mass_cancel(s),
                PyAct::Timer(d, tag) => cx.set_timer(d, tag),
            }
        }
    }

    fn call0(py: Python<'_>, f: &Option<Py<PyAny>>) -> PyResult<()> {
        if let Some(f) = f {
            f.call0(py)?;
        }
        Ok(())
    }

    fn dispatch_md(&self, py: Python<'_>, m: &MdMsg) -> PyResult<()> {
        if let MdMsg::Session { state } = m {
            if let Some(f) = &self.m.session {
                f.call1(py, (session_str(*state),))?;
            }
            return Ok(());
        }
        if !matches!(m, MdMsg::Trade { .. }) {
            if let Some(f) = &self.m.md {
                f.call1(py, (Py::new(py, MarketData::from_msg(m))?,))?;
            }
        }
        if let (Some(f), Some(t)) = (&self.m.trade, TradePrint::from_msg(m)) {
            f.call1(py, (Py::new(py, t)?,))?;
        }
        Ok(())
    }
}

impl Agent for PyAgent {
    fn on_start(&mut self, cx: &mut Ctx) {
        Python::attach(|py| {
            self.enter(py, cx);
            let r = match &self.m.start {
                Some(f) => f.call1(py, (self.ctx.clone_ref(py),)).map(|_| ()),
                None => Ok(()),
            };
            self.leave(py, cx, r);
        })
    }

    fn on_md(&mut self, cx: &mut Ctx, m: &MdMsg) {
        if self.dead {
            return;
        }
        Python::attach(|py| {
            self.book.bind(py).borrow_mut().inner.apply(m);
            self.book.bind(py).borrow_mut().inner.feed_seq = cx.book().feed_seq;
            self.enter(py, cx);
            let r = self.dispatch_md(py, m);
            self.leave(py, cx, r);
        })
    }

    fn batch_callbacks(&self) -> bool {
        self.batch
    }

    fn on_md_batch(&mut self, cx: &mut Ctx, ms: &[MdMsg]) {
        if self.dead {
            return;
        }
        Python::attach(|py| {
            {
                let mut b = self.book.bind(py).borrow_mut();
                for m in ms {
                    b.inner.apply(m);
                }
                b.inner.feed_seq = cx.book().feed_seq;
            }
            self.enter(py, cx);
            let r = (|| -> PyResult<()> {
                let items = ms.iter().map(|m| Py::new(py, MarketData::from_msg(m))).collect::<PyResult<Vec<_>>>()?;
                let list = PyList::new(py, items)?;
                self.m.packet.as_ref().expect("checked at add time").call1(py, (list,))?;
                Ok(())
            })();
            self.leave(py, cx, r);
        })
    }

    fn on_report(&mut self, cx: &mut Ctx, r: &KReport) {
        if self.dead {
            return;
        }
        Python::attach(|py| {
            self.enter(py, cx);
            let res = match &self.m.report {
                Some(f) => Py::new(py, ExecReport::from_report(r)).and_then(|o| f.call1(py, (o,)).map(|_| ())),
                None => Ok(()),
            };
            self.leave(py, cx, res);
        })
    }

    fn on_timer(&mut self, cx: &mut Ctx, tag: u64) {
        if self.dead {
            return;
        }
        Python::attach(|py| {
            self.enter(py, cx);
            let res = match &self.m.timer {
                Some(f) => {
                    let name = self.ctx.bind(py).borrow().tag_name(tag).to_owned();
                    f.call1(py, (cx.now(), name)).map(|_| ())
                }
                None => Ok(()),
            };
            self.leave(py, cx, res);
        })
    }

    fn on_end(&mut self, cx: &mut Ctx) {
        if self.dead {
            return;
        }
        Python::attach(|py| {
            self.enter(py, cx);
            let r = Self::call0(py, &self.m.end);
            self.leave(py, cx, r);
        })
    }
}
