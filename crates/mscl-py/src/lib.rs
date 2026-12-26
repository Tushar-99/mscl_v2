//! Python bindings for MSCL v2 (`software_architecture.md` §2, `strategy_interface.md`).
//!
//! Exposed as `mscl_v2._core`:
//! * `Simulation`: builds and runs one simulation (engine, kernel, publisher, strategies, background, scripts);
//! * `Context`, `BookView`: what a strategy holds;
//! * `MarketData`, `TradePrint`, `ExecReport`: delivered messages.
//!
//! **Firewall.** No object here returns the engine's book or the publisher's state. While `run_until` runs, the
//! `Simulation` is mutably borrowed, so a strategy that keeps a reference to it cannot call into it. Test-only
//! oracles (`audit_expected`) return hashes, and only when the simulation was created with `audit=True`.

mod account;
mod agent;
mod ext;
mod objects;

use agent::{sub_str, BookView, Context, PyAgent};
use mscl_core::*;
use mscl_io::{manifest, ArrowRecorder, IoOptions, OutputFile};
use mscl_kernel::latency::LatencyProfile;
use mscl_kernel::rng::streams;
use mscl_kernel::testkit::{AuditRecorder, ChaosAgent, PoissonNoise, TwinQuoter};
use mscl_kernel::{AgentCfg, Fanout, HashRecorder, Recorder, Sim, SimConfig, Subscription};
use mscl_profile::Profile;
use objects::{ExecReport, MarketData, TradePrint};
use pyo3::exceptions::{PyOSError, PyRuntimeError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList, PyString};
use serde_json::json;
use std::cell::RefCell;
use std::path::PathBuf;
use std::rc::Rc;

fn value_err(e: impl std::fmt::Display) -> PyErr {
    PyValueError::new_err(e.to_string())
}

/// A str, or any JSON-serialisable Python object (dict, list) converted with `json.dumps`.
fn json_arg(py: Python<'_>, x: &Bound<'_, PyAny>) -> PyResult<String> {
    if let Ok(s) = x.cast::<PyString>() {
        return Ok(s.to_str()?.to_owned());
    }
    py.import("json")?.getattr("dumps")?.call1((x,))?.extract()
}

/// A JSON argument given as a dict / list, its JSON text, or a path (str or `os.PathLike`) to a JSON file. Returns the
/// text and the path when one was given.
fn json_or_path(py: Python<'_>, x: &Bound<'_, PyAny>) -> PyResult<(String, Option<String>)> {
    let path = if let Ok(s) = x.cast::<PyString>() {
        let s = s.to_str()?;
        (!s.trim_start().starts_with('{') && !s.trim_start().starts_with('[')).then(|| s.to_owned())
    } else if x.hasattr("__fspath__")? {
        Some(py.import("os")?.getattr("fspath")?.call1((x,))?.extract::<String>()?)
    } else {
        None
    };
    match path {
        Some(p) => {
            let text = std::fs::read_to_string(&p).map_err(|e| PyOSError::new_err(format!("{p}: {e}")))?;
            Ok((text, Some(p)))
        }
        None => Ok((json_arg(py, x)?, None)),
    }
}

fn to_py(py: Python<'_>, v: &serde_json::Value) -> PyResult<Py<PyAny>> {
    Ok(py.import("json")?.getattr("loads")?.call1((v.to_string(),))?.unbind())
}

fn parse_subscription(s: &str) -> PyResult<Subscription> {
    let s = s.trim().to_ascii_lowercase();
    let parts: Vec<&str> = s.split(':').collect();
    let num = |x: &str| x.parse::<i64>().map_err(|_| value_err(format!("bad number {x:?} in subscription {s:?}")));
    let sub = match parts.as_slice() {
        ["none"] => Subscription::None,
        ["l1"] => Subscription::L1,
        ["mbo"] => Subscription::Mbo,
        ["mbp", d] => Subscription::Mbp { depth: num(d)? as u16 },
        ["snapshot", d, e] => Subscription::Snapshot { depth: num(d)? as u16, every_ns: num(e)? },
        _ => {
            return Err(value_err(format!(
                "subscription must be none, l1, mbo, mbp:N or snapshot:N:EVERY_NS, got {s:?}"
            )))
        }
    };
    match sub {
        Subscription::Mbp { depth: 0 } | Subscription::Snapshot { depth: 0, .. } => {
            Err(value_err("subscription depth must be positive"))
        }
        Subscription::Snapshot { every_ns, .. } if every_ns <= 0 => Err(value_err("snapshot interval must be > 0")),
        s => Ok(s),
    }
}

/// Latency profile: a built-in name, "constant:NS" (labelled ablations / tests), a JSON string or a dict.
fn parse_latency(py: Python<'_>, x: &Bound<'_, PyAny>) -> PyResult<LatencyProfile> {
    let s = json_arg(py, x)?;
    let t = s.trim();
    if t.starts_with('{') {
        return LatencyProfile::from_json(t).map_err(value_err);
    }
    if let Some(ns) = t.strip_prefix("constant:") {
        let ns: i64 = ns.parse().map_err(|_| value_err(format!("bad constant latency {t:?}")))?;
        if ns < 0 {
            return Err(value_err("latency must be >= 0"));
        }
        return Ok(LatencyProfile::constant(ns));
    }
    LatencyProfile::builtin(t).map_err(value_err)
}

/// numpy.random.Generator(Philox) on the kernel stream (STRATEGY_BASE + owner, sub 0) of this run.
fn strategy_rng(py: Python<'_>, seed: u64, run: u64, owner: u32) -> PyResult<Py<PyAny>> {
    let npr = py.import("numpy.random")?;
    let key: u128 = (seed as u128) | ((run as u128) << 64);
    let stream = (streams::STRATEGY_BASE + owner as u64).into_pyobject(py)?;
    // NumPy increments the counter before each block: start one below (n = 0, stream, sub = 0)
    let counter = stream.call_method1("__lshift__", (128,))?.call_method1("__sub__", (1,))?;
    let kw = PyDict::new(py);
    kw.set_item("key", key)?;
    kw.set_item("counter", counter)?;
    let bg = npr.getattr("Philox")?.call((), Some(&kw))?;
    Ok(npr.getattr("Generator")?.call1((bg,))?.unbind())
}

/// Best bid and best ask (price, displayed quantity), either side possibly empty.
type Bbo = (Option<(Price, Qty)>, Option<(Price, Qty)>);

/// The public BBO after every feed batch that changed it, and every trade print, at engine time (evaluation only:
/// execution metrics need the true public mid at fill times and horizons; `Simulation(record_bbo=True)`).
#[derive(Default)]
struct BboRecorder {
    ts: Vec<i64>,
    bid: Vec<Option<i64>>,
    ask: Vec<Option<i64>>,
    bid_qty: Vec<u64>,
    ask_qty: Vec<u64>,
    tr_ts: Vec<i64>,
    tr_px: Vec<i64>,
    tr_qty: Vec<u64>,
    tr_hidden: Vec<bool>,
    last: Bbo,
}

impl Recorder for BboRecorder {
    fn wants_md(&self) -> bool {
        true
    }
    fn md_batch(&mut self, b: &mscl_kernel::Batch, book: &mscl_kernel::PublicBook) {
        for m in b.trades.iter() {
            if let mscl_kernel::MdMsg::Trade { price, qty, hidden, .. } = *m {
                self.tr_ts.push(b.ts);
                self.tr_px.push(price);
                self.tr_qty.push(qty);
                self.tr_hidden.push(hidden);
            }
        }
        let now = (book.best(Side::Buy), book.best(Side::Sell));
        if now != self.last || self.ts.is_empty() {
            self.last = now;
            self.ts.push(b.ts);
            self.bid.push(now.0.map(|x| x.0));
            self.ask.push(now.1.map(|x| x.0));
            self.bid_qty.push(now.0.map_or(0, |x| x.1));
            self.ask_qty.push(now.1.map_or(0, |x| x.1));
        }
    }
}

/// One simulation run. Prices are integers in 1e-4 currency units; times are ns since midnight (exchange clock).
#[pyclass(unsendable, module = "mscl_v2._core", name = "Simulation")]
pub struct Simulation {
    sim: Sim,
    seed: u64,
    run: u64,
    start_ns: i64,
    profile: Profile,
    err: Rc<RefCell<Option<PyErr>>>,
    failed: bool,
    finished: bool,
    hash: Option<Rc<RefCell<HashRecorder>>>,
    audit_on: bool,
    audit: Option<Rc<RefCell<AuditRecorder>>>,
    subs: Vec<(OwnerId, Subscription)>,
    ctxs: Vec<(OwnerId, Py<Context>)>,
    components: Vec<serde_json::Value>,
    out_dir: Option<PathBuf>,
    warm: bool,
    arrow: Option<Rc<RefCell<ArrowRecorder>>>,
    manifest: Option<serde_json::Value>,
    /// (stream, sub-stream) pairs taken by backgrounds: two components must never share a random stream.
    streams_used: Vec<(u64, u64)>,
    /// Model statistics of each flow background, read on demand.
    flow_stats: Vec<Box<dyn Fn() -> serde_json::Value>>,
    agents: Option<mscl_agents::Installed>,
    bbo: Option<Rc<RefCell<BboRecorder>>>,
    /// One per flow background: reseeds it from a new run key (fork drivers, `reseed`).
    reseeders: Vec<Box<dyn Fn(&mscl_kernel::rng::Key)>>,
    /// External background (`add_external_background`), shared with the driver.
    ext: Option<Rc<RefCell<ext::ExtShared>>>,
}

/// A background shared with the binding so that a forked copy can reseed it.
struct SharedBg<T: mscl_kernel::Background>(Rc<RefCell<T>>);

impl<T: mscl_kernel::Background> mscl_kernel::Background for SharedBg<T> {
    fn next_wake(&mut self, now: TsNs, v: &mscl_kernel::BgView) -> Option<TsNs> {
        self.0.borrow_mut().next_wake(now, v)
    }
    fn wake(&mut self, t: TsNs, v: &mscl_kernel::BgView, ids: &mut mscl_kernel::IdAlloc, out: &mut Vec<Inbound>) {
        self.0.borrow_mut().wake(t, v, ids, out)
    }
    fn on_events(&mut self, evs: &[Envelope]) {
        self.0.borrow_mut().on_events(evs)
    }
}

impl Simulation {
    fn before_start(&self) -> PyResult<()> {
        if self.sim.is_started() {
            Err(PyRuntimeError::new_err("components must be added before the simulation starts"))
        } else {
            Ok(())
        }
    }

    fn healthy(&self) -> PyResult<()> {
        if self.failed {
            Err(PyRuntimeError::new_err("the simulation stopped after a strategy error; create a new one"))
        } else {
            Ok(())
        }
    }

    fn take_err(&mut self) -> PyResult<()> {
        if let Some(e) = self.err.borrow_mut().take() {
            self.failed = true;
            return Err(e);
        }
        Ok(())
    }

    fn start_if_needed(&mut self) -> PyResult<()> {
        if self.sim.is_started() {
            return Ok(());
        }
        let mut recs: Vec<Box<dyn Recorder>> = Vec::new();
        if let Some(h) = &self.hash {
            recs.push(Box::new(h.clone()));
        }
        if let Some(d) = &self.out_dir {
            let a = ArrowRecorder::create(d, IoOptions::default()).map_err(PyOSError::new_err)?;
            let a = Rc::new(RefCell::new(a));
            self.arrow = Some(a.clone());
            recs.push(Box::new(a));
        }
        if self.audit_on {
            let mut au = AuditRecorder::new(self.subs.clone());
            au.skip_warm = self.warm;
            let a = Rc::new(RefCell::new(au));
            self.audit = Some(a.clone());
            recs.push(Box::new(a));
        }
        if let Some(b) = &self.bbo {
            recs.push(Box::new(b.clone()));
        }
        if !recs.is_empty() {
            self.sim.set_recorder(Box::new(Fanout(recs)));
        }
        self.sim.start();
        // a warm start records the public best quotes at the start time, so that a run forked after a warm pass
        // (whose recorder never saw the warm phase) has the arrival quotes too; a no-op for a fresh run, whose
        // recorder saw the same quotes during the warm phase
        if let (Some(b), true) = (&self.bbo, self.warm) {
            let book = self.sim.publisher().book();
            let now = (book.best(Side::Buy), book.best(Side::Sell));
            let mut b = b.borrow_mut();
            if now != b.last || b.ts.is_empty() {
                b.last = now;
                b.ts.push(self.sim.now());
                b.bid.push(now.0.map(|x| x.0));
                b.ask.push(now.1.map(|x| x.0));
                b.bid_qty.push(now.0.map_or(0, |x| x.1));
                b.ask_qty.push(now.1.map_or(0, |x| x.1));
            }
        }
        self.take_err()
    }

    fn stats_value(&self) -> serde_json::Value {
        let agents: Vec<_> =
            (1..=self.sim.n_agents() as u32).map(|o| json!({"owner": o, "stats": self.sim.agent_stats(o)})).collect();
        json!({
            "now_ns": self.sim.now(), "kernel": self.sim.stats, "engine": self.sim.engine().stats,
            "feed_batches": self.sim.publisher().batches(), "agents": agents,
        })
    }

    fn config_value(&self, py: Python<'_>) -> PyResult<serde_json::Value> {
        // Python strategies are reproducible only if they do not depend on str-hash order (sets of str):
        // the interpreter version and PYTHONHASHSEED are part of the record.
        let version: String = py.import("sys")?.getattr("version")?.extract()?;
        let hashseed: Option<String> =
            py.import("os")?.getattr("environ")?.call_method1("get", ("PYTHONHASHSEED",))?.extract()?;
        Ok(json!({
            "seed": self.seed, "run": self.run, "start_ns": self.start_ns, "profile": self.profile,
            "components": self.components, "hash": self.hash.is_some(), "audit": self.audit_on,
            "mscl_v2_version": env!("CARGO_PKG_VERSION"),
            "python": {"version": version, "PYTHONHASHSEED": hashseed},
        }))
    }

    /// Close the event log, write the strategies' `ctx.log` records and `manifest.json`.
    fn write_run(&mut self, py: Python<'_>) -> PyResult<()> {
        let (Some(a), Some(dir)) = (self.arrow.clone(), self.out_dir.clone()) else { return Ok(()) };
        let mut outputs = a.borrow_mut().finish().map_err(PyOSError::new_err)?;
        // strategy logs: one JSON object per line, {"owner": o, ...fields}, keys sorted
        let dumps = py.import("json")?.getattr("dumps")?;
        let kw = PyDict::new(py);
        kw.set_item("sort_keys", true)?;
        let mut text = String::new();
        let mut rows = 0u64;
        for (owner, c) in &self.ctxs {
            for rec in c.bind(py).borrow().logs.bind(py).iter() {
                let d = PyDict::new(py);
                d.set_item("owner", owner)?;
                d.update(rec.cast::<PyDict>()?.as_mapping())?;
                let line: String = dumps.call((d,), Some(&kw))?.extract()?;
                text.push_str(&line);
                text.push('\n');
                rows += 1;
            }
        }
        let p = dir.join("strategy_logs.jsonl");
        std::fs::write(&p, &text).map_err(|e| PyOSError::new_err(e.to_string()))?;
        outputs.push(OutputFile {
            name: "strategy_logs".into(),
            path: "strategy_logs.jsonl".into(),
            rows,
            bytes: text.len() as u64,
            sha256: manifest::sha256_bytes(text.as_bytes()),
        });
        let config = self.config_value(py)?;
        let stats = self.stats_value();
        let h = self.hash.as_ref().map(|h| h.borrow().hex());
        let m = manifest::write_manifest(
            &dir,
            manifest::ManifestInput {
                config: &config,
                outputs: &outputs,
                event_log_sha256: h.as_deref(),
                stats: &stats,
                extra: json!({}),
            },
        )
        .map_err(PyOSError::new_err)?;
        self.manifest = Some(m);
        Ok(())
    }

    fn check_owner(&self, owner: u32) -> PyResult<()> {
        if owner == 0 || owner as usize > self.sim.n_agents() {
            return Err(value_err(format!("no agent with owner {owner}")));
        }
        Ok(())
    }

    /// Fails if a (stream, sub-stream) pair is already taken. Pairs are taken by `streams_used.extend` once the
    /// component is built, so a failed call takes nothing.
    fn check_streams(&self, pairs: &[(u64, u64)]) -> PyResult<()> {
        if let Some(p) = pairs.iter().find(|p| self.streams_used.contains(p)) {
            return Err(value_err(format!(
                "random stream {p:?} is already used by another background component; give a different `component`"
            )));
        }
        Ok(())
    }

    fn add_agent_box(&mut self, agent: Box<dyn mscl_kernel::Agent>, lat: LatencyProfile, sub: Subscription) -> OwnerId {
        let owner = self.sim.add_agent(agent, AgentCfg { latency: lat, sub });
        self.subs.push((owner, sub));
        owner
    }
}

#[pymethods]
impl Simulation {
    /// `profile`: None / "nasdaq_equity" or a JSON market profile. `hash=True` keeps a SHA-256 of the full event
    /// log (determinism checks). `audit=True` records the expected view of every subscriber (tests only).
    /// `record_bbo=True` keeps the public BBO and trade prints for evaluation after the run (`bbo_series`,
    /// `trade_series`); it does not change the run.
    #[new]
    #[pyo3(signature = (profile=None, seed=0, run=0, start_ns=34_200_000_000_000, first_order_id=1, hash=false, audit=false, out_dir=None, record_bbo=false))]
    #[allow(clippy::too_many_arguments)]
    fn new(
        profile: Option<&str>,
        seed: u64,
        run: u64,
        start_ns: i64,
        first_order_id: u64,
        hash: bool,
        audit: bool,
        out_dir: Option<PathBuf>,
        record_bbo: bool,
    ) -> PyResult<Self> {
        let profile = match profile.map(str::trim) {
            None | Some("nasdaq_equity") => Profile::nasdaq_equity(),
            Some(s) if s.starts_with('{') => Profile::from_json(s).map_err(value_err)?,
            Some(s) => return Err(value_err(format!("unknown market profile {s:?}"))),
        };
        if first_order_id == 0 || first_order_id >= SEED_ID_BASE {
            return Err(value_err("first_order_id out of range"));
        }
        let cfg = SimConfig { seed, run, start_ns, first_order_id };
        Ok(Simulation {
            sim: Sim::new(profile.clone(), cfg),
            seed,
            run,
            start_ns,
            profile,
            err: Rc::default(),
            failed: false,
            finished: false,
            hash: hash.then(|| Rc::new(RefCell::new(HashRecorder::default()))),
            audit_on: audit,
            audit: None,
            subs: Vec::new(),
            ctxs: Vec::new(),
            components: Vec::new(),
            out_dir,
            warm: false,
            arrow: None,
            manifest: None,
            streams_used: Vec::new(),
            flow_stats: Vec::new(),
            agents: None,
            bbo: record_bbo.then(|| Rc::new(RefCell::new(BboRecorder::default()))),
            reseeders: Vec::new(),
            ext: None,
        })
    }

    /// Add a Python strategy; returns its owner id. `latency` and `subscription` are required: every result must
    /// state its latency profile and data subscription. `batch=True` delivers each packet to `on_packet(msgs)`.
    /// `fees`: per-share fees in price units with their `source` (default: none, recorded as such). `risk`: pre-trade
    /// limits (`strategy_interface.md` §7; default: none, recorded as such).
    #[pyo3(signature = (strategy, latency, subscription, batch=false, fees=None, risk=None))]
    #[allow(clippy::too_many_arguments)]
    fn add_strategy(
        &mut self,
        py: Python<'_>,
        strategy: Py<PyAny>,
        latency: &Bound<'_, PyAny>,
        subscription: &str,
        batch: bool,
        fees: Option<&Bound<'_, PyDict>>,
        risk: Option<&Bound<'_, PyDict>>,
    ) -> PyResult<u32> {
        self.before_start()?;
        let lat = parse_latency(py, latency)?;
        let sub = parse_subscription(subscription)?;
        let fees = account::parse_fees(fees)?;
        let limits = account::parse_risk(risk)?;
        let owner = self.sim.n_agents() as u32 + 1;
        let rng = strategy_rng(py, self.seed, self.run, owner)?;
        let ty = strategy.bind(py).get_type();
        let name: String = ty.name()?.extract()?;
        let module: Option<String> = ty.getattr("__module__").ok().and_then(|m| m.extract().ok());
        // the strategy's source file and its SHA-256 identify the strategy code in the run record
        let file: Option<String> =
            py.import("inspect")?.getattr("getsourcefile")?.call1((ty,)).ok().and_then(|f| f.extract().ok());
        let src_sha = file.as_ref().and_then(|f| std::fs::read(f).ok()).map(|b| manifest::sha256_bytes(&b));
        let (agent, ctx) = PyAgent::new(py, strategy, owner, sub, rng, batch, self.err.clone())?;
        let got = self.add_agent_box(Box::new(agent), lat.clone(), sub);
        debug_assert_eq!(got, owner);
        self.sim.set_account(owner, fees.clone(), limits.clone());
        ctx.bind(py).borrow_mut().set_account(self.sim.account(owner));
        self.ctxs.push((owner, ctx));
        self.components.push(json!({
            "kind": "python_strategy", "owner": owner, "class": name, "module": module, "source_file": file,
            "source_sha256": src_sha, "subscription": sub_str(&sub), "batch": batch, "latency": lat,
            "fees": fees, "risk": limits,
        }));
        Ok(owner)
    }

    /// Test traffic, not a calibrated model: Poisson arrivals of adds near the best quotes, cancels and
    /// marketable IOC orders (`mscl_kernel::testkit::PoissonNoise`).
    #[pyo3(signature = (rate_per_s, center_price, component=0))]
    fn add_noise_background(&mut self, rate_per_s: f64, center_price: i64, component: u64) -> PyResult<usize> {
        self.before_start()?;
        if rate_per_s <= 0.0 || center_price <= 0 {
            return Err(value_err("rate and center price must be positive"));
        }
        let pairs = [(streams::LA_ARRIVALS, component), (streams::LA_MARKS, component)];
        self.check_streams(&pairs)?;
        self.streams_used.extend_from_slice(&pairs);
        let k = self.sim.key();
        let nz = PoissonNoise::new(
            k.stream(streams::LA_ARRIVALS, component),
            k.stream(streams::LA_MARKS, component),
            rate_per_s,
            center_price,
        );
        let i = self.sim.add_background(Box::new(nz));
        self.components.push(json!({
            "kind": "test_background_poisson_noise", "rate_per_s": rate_per_s, "center_price": center_price,
            "component": component, "note": "test traffic, not calibrated",
        }));
        Ok(i)
    }

    /// Calibrated background order flow (`mscl-flow`, Stage 7). `model`: "m0", "m1", "m2" or "m3"; M2 and M3 are the
    /// M1 generator with the at-best hazard and excitation blocks, and the name must match the blocks present (as in
    /// `flow-sim`). `params`: the parameter object, its JSON text, or the path of the calibration's JSON file.
    /// Random streams: arrivals `LA_ARRIVALS` sub-stream c, marks `LA_MARKS` 5c … 5c + 4 for `component` c, so that
    /// component 0 reproduces `flow-sim`. Returns the background's index. With a warm start from a real day
    /// (`add_itch_replay(path, warm_until_ns=t0, end_ns=t0 - 1)`) the background takes over the real book at t0.
    #[pyo3(signature = (model, params, component=0))]
    fn add_flow_background(
        &mut self,
        py: Python<'_>,
        model: &str,
        params: &Bound<'_, PyAny>,
        component: u64,
    ) -> PyResult<usize> {
        use mscl_flow::m0::{M0Params, M0};
        use mscl_flow::m1::{M1Params, M1};
        self.before_start()?;
        let (text, path) = json_or_path(py, params)?;
        let c = component;
        let marks: Vec<(u64, u64)> = (0..5).map(|j| (streams::LA_MARKS, 5 * c + j)).collect();
        let mut pairs = vec![(streams::LA_ARRIVALS, c)];
        pairs.extend(if model == "m0" { &marks[..1] } else { &marks[..] });
        self.check_streams(&pairs)?;
        let k = self.sim.key();
        let (bg, stats): (Box<dyn mscl_kernel::Background>, Box<dyn Fn() -> serde_json::Value>) = match model {
            "m0" => {
                let p: M0Params = serde_json::from_str(&text).map_err(value_err)?;
                let g = M0::new(p, k.stream(streams::LA_ARRIVALS, c), k.stream(streams::LA_MARKS, 5 * c))
                    .map_err(value_err)?;
                let s = g.stats.clone();
                let g = Rc::new(RefCell::new(g));
                let h = g.clone();
                self.reseeders.push(Box::new(move |k| {
                    h.borrow_mut().reseed(k.stream(streams::LA_ARRIVALS, c), k.stream(streams::LA_MARKS, 5 * c))
                }));
                (Box::new(SharedBg(g)), Box::new(move || serde_json::to_value(&*s.borrow()).unwrap()))
            }
            "m1" | "m2" | "m3" => {
                let p: M1Params = serde_json::from_str(&text).map_err(value_err)?;
                let blocks = (p.cancel.best.is_some(), p.hawkes.is_some());
                let expect = match model {
                    "m1" => (false, false),
                    "m2" => (true, false),
                    _ => (true, true),
                };
                if blocks != expect {
                    return Err(value_err(format!(
                        "model {model:?} but the parameters have (at-best hazard, excitation) = {blocks:?}"
                    )));
                }
                let m = |j: u64| k.stream(streams::LA_MARKS, 5 * c + j);
                let g =
                    M1::new(p, self.profile.clone(), k.stream(streams::LA_ARRIVALS, c), m(0), m(1), m(2), [m(3), m(4)])
                        .map_err(value_err)?;
                let s = g.stats.clone();
                let g = Rc::new(RefCell::new(g));
                let h = g.clone();
                self.reseeders.push(Box::new(move |k| {
                    let m = |j: u64| k.stream(streams::LA_MARKS, 5 * c + j);
                    h.borrow_mut().reseed(k.stream(streams::LA_ARRIVALS, c), m(0), m(1), m(2), [m(3), m(4)])
                }));
                (Box::new(SharedBg(g)), Box::new(move || serde_json::to_value(&*s.borrow()).unwrap()))
            }
            m => return Err(value_err(format!("unknown background model {m:?} (m0, m1, m2, m3)"))),
        };
        let i = self.sim.add_background(bg);
        self.streams_used.extend_from_slice(&pairs);
        self.flow_stats.push(stats);
        self.components.push(json!({
            "kind": "flow_background", "model": model, "component": component,
            "params_sha256": manifest::sha256_bytes(text.as_bytes()), "params_path": path,
        }));
        Ok(i)
    }

    /// Agent layers L-B (metaorder executors) and L-C (market makers) of `background_agents.md`, as
    /// `flow-sim --agents`: the `AgentsConfig` object, its JSON text or a path. Must come before any strategy or test
    /// agent: the agents then hold the first owner ids, and their random streams (which follow the owner id) are the
    /// same whether or not strategies are attached, so paired runs with and without a strategy share the same
    /// background. Returns the agents' owner ids.
    fn add_background_agents(&mut self, py: Python<'_>, config: &Bound<'_, PyAny>) -> PyResult<Vec<u32>> {
        self.before_start()?;
        if self.sim.n_agents() > 0 {
            return Err(PyRuntimeError::new_err(
                "add_background_agents must come before any strategy or test agent (owner ids and random streams)",
            ));
        }
        let (text, path) = json_or_path(py, config)?;
        let c: mscl_agents::AgentsConfig = serde_json::from_str(&text).map_err(value_err)?;
        let inst = mscl_agents::install(&c, &mut self.sim).map_err(value_err)?;
        let owners: Vec<u32> = (1..=self.sim.n_agents() as u32).collect();
        self.agents = Some(inst);
        self.components.push(json!({
            "kind": "background_agents", "owners": owners, "sha256": manifest::sha256_bytes(text.as_bytes()),
            "path": path,
        }));
        Ok(owners)
    }

    /// Public BBO after every change (engine time): dict of lists `ts`, `bid`, `ask` (None when the side is empty),
    /// `bid_qty`, `ask_qty`. Requires `record_bbo=True`; evaluation only (not available to strategies during the run).
    fn bbo_series(&self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        let b = self.bbo.as_ref().ok_or_else(|| PyRuntimeError::new_err("created without record_bbo=True"))?;
        let b = b.borrow();
        let d = PyDict::new(py);
        d.set_item("ts", &b.ts)?;
        d.set_item("bid", &b.bid)?;
        d.set_item("ask", &b.ask)?;
        d.set_item("bid_qty", &b.bid_qty)?;
        d.set_item("ask_qty", &b.ask_qty)?;
        Ok(d.into_any().unbind())
    }

    /// Every trade print (engine time): dict of lists `ts`, `price`, `qty`, `hidden`. Requires `record_bbo=True`.
    fn trade_series(&self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        let b = self.bbo.as_ref().ok_or_else(|| PyRuntimeError::new_err("created without record_bbo=True"))?;
        let b = b.borrow();
        let d = PyDict::new(py);
        d.set_item("ts", &b.tr_ts)?;
        d.set_item("price", &b.tr_px)?;
        d.set_item("qty", &b.tr_qty)?;
        d.set_item("hidden", &b.tr_hidden)?;
        Ok(d.into_any().unbind())
    }

    /// Model statistics of each flow background (`add_flow_background`), as JSON objects.
    fn background_stats(&self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        let v: Vec<serde_json::Value> = self.flow_stats.iter().map(|f| f()).collect();
        to_py(py, &serde_json::Value::Array(v))
    }

    /// Statistics of the background agents (market makers, metaorders, probes); None without agents.
    fn agents_summary(&self, py: Python<'_>) -> PyResult<Option<Py<PyAny>>> {
        self.agents.as_ref().map(|a| to_py(py, &a.summary())).transpose()
    }

    /// Rust test agents: "chaos" (random actions, self-checking) or "twin_quoter" (the Rust twin of
    /// `python/tests/twin_quoter.py`). Returns the owner id.
    #[pyo3(signature = (kind, latency, subscription, center=1_000_000, tick=100, mean_gap_ns=1_000_000.0, snipe_p=0.2))]
    #[allow(clippy::too_many_arguments)]
    fn add_test_agent(
        &mut self,
        py: Python<'_>,
        kind: &str,
        latency: &Bound<'_, PyAny>,
        subscription: &str,
        center: i64,
        tick: i64,
        mean_gap_ns: f64,
        snipe_p: f64,
    ) -> PyResult<u32> {
        self.before_start()?;
        let lat = parse_latency(py, latency)?;
        let sub = parse_subscription(subscription)?;
        let agent: Box<dyn mscl_kernel::Agent> = match kind {
            "chaos" => Box::new(ChaosAgent::new(mean_gap_ns, center, tick, snipe_p, false)),
            "twin_quoter" => Box::new(TwinQuoter::new(center, tick)),
            k => return Err(value_err(format!("unknown test agent {k:?}"))),
        };
        let owner = self.add_agent_box(agent, lat.clone(), sub);
        self.components.push(json!({
            "kind": format!("test_agent_{kind}"), "owner": owner, "subscription": sub_str(&sub), "latency": lat,
        }));
        Ok(owner)
    }

    /// Replay a real day from an ingested ITCH symbol table (`itch-ingest`; T-D1) with M2 semantics: strategy orders
    /// trade against the real book, and the real stream is adjusted for what they consume (without strategy orders
    /// this is pure replay). `warm_until_ns`: build the book silently until then; strategies start at that time and
    /// receive a snapshot of their view (Glimpse) after their feed latency. `end_ns`: last real message time.
    #[pyo3(signature = (path, warm_until_ns=None, end_ns=None))]
    fn add_itch_replay(&mut self, path: PathBuf, warm_until_ns: Option<i64>, end_ns: Option<i64>) -> PyResult<()> {
        self.before_start()?;
        let src = mscl_data::source::ItchSource::open(&path, end_ns).map_err(PyOSError::new_err)?;
        let sha = manifest::sha256_file(&path).map_err(|e| PyOSError::new_err(e.to_string()))?;
        self.sim.add_replay(Box::new(src));
        if let Some(w) = warm_until_ns {
            self.sim.set_warm_start(w);
            self.warm = true;
        }
        self.components.push(json!({
            "kind": "itch_replay", "mode": "M2 (replay + injection)", "file": path.display().to_string(),
            "sha256": sha, "warm_until_ns": warm_until_ns, "end_ns": end_ns,
        }));
        Ok(())
    }

    /// Fork drivers (as EXP-5, `mscl_kernel::Sim::warm_advance`): apply every replay item with time < `t_ns` silently
    /// and keep the warm phase open, with market data published so that a copy that starts later has a complete
    /// book. The replay must have been added without `warm_until_ns`. Call with increasing times; fork the process
    /// (`os.fork`) at each entry time and, in the copy, call `fork_start`.
    fn warm_advance(&mut self, t_ns: i64) -> PyResult<()> {
        self.before_start()?;
        if self.warm {
            return Err(PyRuntimeError::new_err("warm_advance needs a replay added without warm_until_ns"));
        }
        self.sim.set_publish();
        self.sim.warm_advance(t_ns);
        Ok(())
    }

    /// In a forked copy, before any strategy: start the run at `t_ns` (the warm start) with the random key
    /// (`seed`, `run`), the simulation's and every flow background's streams replaced as if the simulation had been
    /// created with that key. `end_replays=True` stops the real stream at `t_ns` (closed loop, M4); False keeps it
    /// (replay with injection, M2). Equal to a fresh run warm-started at `t_ns` (`python/tests/test_fork.py`).
    #[pyo3(signature = (t_ns, seed, run, end_replays))]
    fn fork_start(&mut self, t_ns: i64, seed: u64, run: u64, end_replays: bool) -> PyResult<()> {
        self.before_start()?;
        if self.sim.n_agents() > 0 {
            return Err(PyRuntimeError::new_err("fork_start must come before any strategy or agent"));
        }
        if end_replays {
            self.sim.end_replays();
        }
        self.sim.set_warm_start(t_ns);
        self.warm = true;
        self.sim.reseed(seed, run);
        let k = mscl_kernel::rng::Key::new(seed, run);
        for r in &self.reseeders {
            r(&k);
        }
        self.seed = seed;
        self.run = run;
        self.components.push(json!({"kind": "fork_start", "t_ns": t_ns, "seed": seed, "run": run,
                                    "end_replays": end_replays}));
        Ok(())
    }

    /// Exogenous messages at fixed times: a list of {"ts": ns, "msg": {...}} (the `mscl-run` JSONL schema) or its
    /// JSON text. Session commands, LULD bands, test orders. Order ids must be below `first_order_id`.
    fn add_script(&mut self, py: Python<'_>, msgs: &Bound<'_, PyAny>) -> PyResult<usize> {
        self.before_start()?;
        let s = json_arg(py, msgs)?;
        let v: Vec<TimedInbound> = serde_json::from_str(&s).map_err(value_err)?;
        if !v.windows(2).all(|w| w[0].ts <= w[1].ts) {
            return Err(value_err("script times must be non-decreasing"));
        }
        let n = v.len();
        self.components.push(json!({"kind": "script", "messages": n}));
        self.sim.add_script(v);
        Ok(n)
    }

    /// External background (`ext.rs`): order flow drawn by a generator outside the simulator (the neural baselines)
    /// and applied one event at a time with `ext_advance`. `size_edges`: lower edges of the generator's size buckets
    /// (a cancel of the same bucket removes the whole order). Driver-only, like `bbo_series`.
    fn add_external_background(&mut self, size_edges: Vec<u64>) -> PyResult<usize> {
        self.before_start()?;
        if self.ext.is_some() {
            return Err(value_err("one external background per simulation"));
        }
        let sh = Rc::new(RefCell::new(ext::ExtShared::default()));
        let i = self.sim.add_background(Box::new(ext::ExtBg::new(sh.clone(), size_edges)));
        self.ext = Some(sh);
        self.components.push(json!({"kind": "external_background", "note": "events drawn by an external generator"}));
        Ok(i)
    }

    /// Run until the drawn event (time `t`, type `ty` 0-5 = add, cancel, market order x buy, sell; ticks `off_lo`,
    /// `off_hi`; `size`) is applied, or another owner's event reaches the book first, or `t_cap` is reached.
    /// Returns (status, applied, tokens): status 0 = the event fired (applied = it changed the book), 1 = interrupted
    /// by other owners' events (their tokens; the draw is discarded), 2 = `t_cap` reached first (the draw is kept).
    /// Tokens: (time, type, ticks from the same-side best before the event, size).
    #[pyo3(signature = (t, ty, off_lo, off_hi, size, t_cap))]
    #[allow(clippy::too_many_arguments, clippy::type_complexity)]
    fn ext_advance(
        &mut self,
        py: Python<'_>,
        t: i64,
        ty: u8,
        off_lo: i64,
        off_hi: i64,
        size: u64,
        t_cap: i64,
    ) -> PyResult<(u8, bool, Vec<(i64, u8, i64, u64)>)> {
        self.healthy()?;
        if self.finished {
            return Err(PyRuntimeError::new_err("the simulation has finished"));
        }
        let Some(sh) = self.ext.clone() else {
            return Err(PyRuntimeError::new_err("no external background"));
        };
        self.start_if_needed()?;
        {
            let mut s = sh.borrow_mut();
            s.pending = Some(ext::ExtEv { t: t.max(self.sim.now()), ty, off_lo, off_hi, size });
            s.fired = None;
            s.foreign.clear();
        }
        self.sim.reschedule_backgrounds();
        let mut n: u64 = 0;
        loop {
            match self.sim.peek_time() {
                Some(x) if x <= t_cap => {
                    self.sim.step();
                    self.take_err()?;
                }
                _ => {
                    self.sim.advance_to(t_cap);
                    return Ok((2, false, Vec::new()));
                }
            }
            let mut s = sh.borrow_mut();
            if let Some(ok) = s.fired.take() {
                let toks = std::mem::take(&mut s.foreign);
                return Ok((0, ok, toks));
            }
            if !s.foreign.is_empty() {
                s.pending = None;
                let toks = std::mem::take(&mut s.foreign);
                drop(s);
                self.sim.reschedule_backgrounds();
                return Ok((1, false, toks));
            }
            n += 1;
            if n & 0xFFFF == 0 {
                py.check_signals()?;
            }
        }
    }

    /// Book state for the generator's features: (bid, ask, displayed size at each best, displayed size within 5
    /// ticks of each best), prices 0 when a side is empty. Driver-only.
    fn ext_state(&self) -> (i64, i64, u64, u64, u64, u64) {
        let b = self.sim.engine().book();
        let mut out = [0i64; 2];
        let mut q1 = [0u64; 2];
        let mut q5 = [0u64; 2];
        for s in [Side::Buy, Side::Sell] {
            let Some(p) = b.best_displayed(s) else { continue };
            out[s.idx()] = p;
            let tick = self.profile.tick_at(p);
            for (px, l) in b.levels_from_best(s) {
                let k = match s {
                    Side::Buy => (p - *px) / tick.max(1),
                    Side::Sell => (*px - p) / tick.max(1),
                };
                if k >= 5 {
                    break;
                }
                if k == 0 {
                    q1[s.idx()] = l.disp;
                }
                q5[s.idx()] += l.disp;
            }
        }
        (out[0], out[1], q1[0], q1[1], q5[0], q5[1])
    }

    /// Displayed resting orders, per side from the best outward and in time priority within a level:
    /// (side 0 = buy / 1 = sell, price, displayed qty). For building a generator's run from a replayed book.
    /// Driver-only.
    fn book_orders(&self) -> Vec<(u8, i64, u64)> {
        let b = self.sim.engine().book();
        let mut v = Vec::new();
        for s in [Side::Buy, Side::Sell] {
            for (px, _) in b.levels_from_best(s) {
                for c in [PriorityClass::EloDisplayed, PriorityClass::Displayed] {
                    for n in b.queue_nodes(s, *px, c) {
                        if n.disp > 0 {
                            v.push((s.idx() as u8, *px, n.disp));
                        }
                    }
                }
            }
        }
        v
    }

    /// Process every event with time <= t_ns (strategies' `on_start` runs at the first call).
    fn run_until(&mut self, py: Python<'_>, t_ns: i64) -> PyResult<()> {
        self.healthy()?;
        if self.finished {
            return Err(PyRuntimeError::new_err("the simulation has finished"));
        }
        self.start_if_needed()?;
        let mut n: u64 = 0;
        while self.sim.peek_time().is_some_and(|t| t <= t_ns) {
            self.sim.step();
            self.take_err()?;
            n += 1;
            if n & 0xFFFF == 0 {
                py.check_signals()?;
            }
        }
        self.sim.advance_to(t_ns);
        Ok(())
    }

    fn run_for(&mut self, py: Python<'_>, dt_ns: i64) -> PyResult<()> {
        let t = self.sim.now() + dt_ns;
        self.run_until(py, t)
    }

    /// Call every strategy's `on_end` (at the current time). No further runs. With `out_dir`, also close the
    /// event log and write `strategy_logs.jsonl` and `manifest.json`.
    fn finish(&mut self, py: Python<'_>) -> PyResult<()> {
        self.healthy()?;
        if self.finished {
            return Ok(());
        }
        self.start_if_needed()?;
        self.sim.finish();
        self.finished = true;
        self.take_err()?;
        self.write_run(py)
    }

    /// The manifest written by `finish()` (None without `out_dir` or before `finish`).
    fn manifest(&self, py: Python<'_>) -> PyResult<Option<Py<PyAny>>> {
        match &self.manifest {
            None => Ok(None),
            Some(m) => Ok(Some(py.import("json")?.getattr("loads")?.call1((m.to_string(),))?.unbind())),
        }
    }

    #[getter]
    fn out_dir(&self) -> Option<PathBuf> {
        self.out_dir.clone()
    }

    #[getter]
    fn now_ns(&self) -> i64 {
        self.sim.now()
    }
    #[getter]
    fn seed(&self) -> u64 {
        self.seed
    }
    #[getter]
    fn run(&self) -> u64 {
        self.run
    }

    /// Kernel, engine and per-strategy counters (aggregate counts only).
    fn stats(&self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        let v = self.stats_value();
        Ok(py.import("json")?.getattr("loads")?.call1((v.to_string(),))?.unbind())
    }

    /// Configuration record of the run (seed, profile, every component with its latency and subscription).
    fn config(&self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        let v = self.config_value(py)?;
        Ok(py.import("json")?.getattr("loads")?.call1((v.to_string(),))?.unbind())
    }

    /// SHA-256 of the event log so far (arrivals, engine events, deliveries, actions); None unless `hash=True`.
    fn log_hash(&self) -> Option<String> {
        self.hash.as_ref().map(|h| h.borrow().hex())
    }

    /// The public id (as on the feed and in execution reports) of an engine order id: a keyed permutation, so that
    /// ids do not count the orders a strategy never saw (`mscl_md::PublicIds`). Analysis only; strategies get no key.
    fn public_order_id(&self, engine_id: u64) -> u64 {
        self.sim.publisher().public_ids().map(engine_id)
    }

    /// Inverse of `public_order_id`: the engine id (as in the run record's events table) of a public id.
    fn engine_order_id(&self, public_id: u64) -> u64 {
        self.sim.publisher().public_ids().unmap(public_id)
    }

    /// Account summary of a strategy (any agent owner): position, cash, fees, realised P&L, fills, blocked actions.
    fn account(&self, py: Python<'_>, owner: u32) -> PyResult<Py<PyAny>> {
        self.check_owner(owner)?;
        let a = self.sim.account(owner);
        let a = a.borrow();
        let v = json!({
            "position": a.position, "cash": a.cash(), "fees": a.fees_paid(), "realised": a.realised(),
            "bought": a.bought, "sold": a.sold, "n_fills": a.fills.len(), "n_orders": a.orders.len(),
            "n_open_orders": a.open_orders().count(), "risk_events": a.risk_events, "killed": a.killed,
            "fee_schedule": a.fees, "risk_limits": a.limits, "lots": a.lots,
        });
        Ok(py.import("json")?.getattr("loads")?.call1((v.to_string(),))?.unbind())
    }

    /// Every booked fill of a strategy: dicts with t (local), engine_ts, cl_ord_id, trade_id, side, price, qty,
    /// liquidity and fee (price units).
    fn fills(&self, py: Python<'_>, owner: u32) -> PyResult<Py<PyList>> {
        self.check_owner(owner)?;
        let a = self.sim.account(owner);
        let out = PyList::empty(py);
        for f in &a.borrow().fills {
            let d = PyDict::new(py);
            d.set_item("t", f.t)?;
            d.set_item("engine_ts", f.engine_ts)?;
            d.set_item("cl_ord_id", f.cl)?;
            d.set_item("trade_id", f.trade)?;
            d.set_item("side", if f.side == Side::Buy { "B" } else { "S" })?;
            d.set_item("price", f.price)?;
            d.set_item("qty", f.qty)?;
            d.set_item(
                "liquidity",
                match f.liq {
                    Liquidity::Add => "add",
                    Liquidity::HiddenAdd => "hidden_add",
                    Liquidity::Remove => "remove",
                },
            )?;
            d.set_item("fee", f.fee_milli as f64 / 1000.0)?;
            out.append(d)?;
        }
        Ok(out.unbind())
    }

    /// Every order of a strategy (any status), in client-id order, with tags for Python strategies.
    fn orders(&self, owner: u32) -> PyResult<Vec<account::Order>> {
        self.check_owner(owner)?;
        let empty = std::collections::HashMap::new();
        let a = self.sim.account(owner);
        let a = a.borrow();
        let ctx = self.ctxs.iter().find(|(o, _)| *o == owner).map(|(_, c)| c);
        Python::attach(|py| {
            let c = ctx.map(|c| c.bind(py).borrow());
            let tags = c.as_ref().map_or(&empty, |c| c.order_tags());
            Ok(a.orders.values().map(|o| account::Order::from_rec(o, tags)).collect())
        })
    }

    /// T-18: the accounting identity of a strategy's account, checked exactly; raises AssertionError if it fails.
    fn audit_account(&self, owner: u32) -> PyResult<bool> {
        self.check_owner(owner)?;
        self.sim
            .account(owner)
            .borrow()
            .audit()
            .map(|_| true)
            .map_err(|e| pyo3::exceptions::PyAssertionError::new_err(format!("T-18 owner {owner}: {e}")))
    }

    /// Records written by a strategy with `ctx.log(**fields)`.
    fn strategy_log(&self, py: Python<'_>, owner: u32) -> PyResult<Py<PyList>> {
        let (_, c) = self
            .ctxs
            .iter()
            .find(|(o, _)| *o == owner)
            .ok_or_else(|| value_err(format!("no Python strategy with owner {owner}")))?;
        Ok(c.bind(py).borrow().logs.clone_ref(py))
    }

    /// Test oracle (`audit=True` only): hash of the view the subscriber `owner` should hold after feed batch
    /// `feed_seq`, from the publisher's state. Compare with `BookView.digest()`.
    fn audit_expected(&self, owner: u32, feed_seq: u64) -> PyResult<Option<u64>> {
        let a = self.audit.as_ref().ok_or_else(|| PyRuntimeError::new_err("created without audit=True"))?;
        Ok(a.borrow().expected.get(&(owner, feed_seq)).copied())
    }
}

#[pymodule]
fn _core(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<Simulation>()?;
    m.add_class::<Context>()?;
    m.add_class::<BookView>()?;
    m.add_class::<MarketData>()?;
    m.add_class::<TradePrint>()?;
    m.add_class::<ExecReport>()?;
    m.add_class::<account::Position>()?;
    m.add_class::<account::Order>()?;
    m.add("PRICE_SCALE", 10_000)?;
    m.add("__version__", env!("CARGO_PKG_VERSION"))?;
    Ok(())
}
