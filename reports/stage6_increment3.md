# Stage 6, increment 3: Python bindings

**Date:** 1 Dec 2026.

**Scope:** the `mscl-py` crate of roadmap Stage 6. Python strategies run inside the Rust simulation through PyO3.

**Delivered:**
* the extension module `mscl_v2._core`: `Simulation`, `Context`, `BookView`, `MarketData`, `TradePrint`,
  `ExecReport`;
* the Python package `mscl_v2` (helpers, `Strategy` protocol);
* a build through maturin, and a locked development environment;
* tests P-1…P-13 with two negative controls;
* a cost measurement of Python strategies.

**Not in this increment.** Stage 8 adds the rest of the strategy API on top of these bindings: `OpenOrders`,
`Position` and accounting (T-18), risk checks, reference strategies and the Gymnasium adapter. Still open in
Stage 6: `mscl-io` and `mscl-replay` with T-D1.

## 1. What was built

| Component | Location | Content |
|---|---|---|
| Bindings | `crates/mscl-py/src/lib.rs` | `Simulation`: build a run (profile, seed, run id, start time); add Python strategies, test background, Rust test agents and scripted messages; `run_until` / `run_for` / `finish`; `stats`, `config` (run record), `log_hash` (SHA-256 of the event log), `strategy_log`, `audit_expected` (test oracle) |
| Strategy side | `crates/mscl-py/src/agent.rs` | `Context` (local time, `book`, `rng`, `submit`, `cancel`, `replace`, `modify_qty_down`, `mass_cancel`, `set_timer`, `log`); `BookView` (`best`, `levels`, `orders_at`, `mid`, `session`, `last_trade`, `feed_seq`); `PyAgent`, the kernel `Agent` that drives a Python object |
| Messages | `crates/mscl-py/src/objects.rs` | `MarketData` (add / execute / reduce / delete / trade / session / level / bbo / snapshot), `TradePrint` (every execution, with aggressor side and hidden flag), `ExecReport` (ack / reject / fill / cancel_ack / cancel_reject / replace_ack / expired) |
| Package | `python/mscl_v2/__init__.py`, `pyproject.toml` | Re-exports, `price()` / `dollars()`, `OPEN_NS` / `CLOSE_NS`, `Strategy` protocol; maturin build into `mscl_v2._core` |
| Environment | `.venv` (not committed), `python/requirements-dev.lock` | Python 3.12.3, maturin 1.16.0, numpy 2.5.5, pytest 9.2.0 |
| Tests | `python/tests/test_bindings.py`, `python/tests/twin_quoter.py` | P-1…P-13 and controls (§3) |
| Kernel additions | `crates/mscl-kernel` | `Fanout` and shared (`Rc<RefCell<…>>`) recorders; `Sim::advance_to`, `is_started`, `n_agents`; `testkit::TwinQuoter`, `AuditRecorder`, `digest_hash` |

**Usage:**
```python
import mscl_v2 as m

class Taker:
    def on_start(self, ctx):
        self.ctx = ctx
        ctx.set_timer(1_000_000, "tick")
    def on_timer(self, t_ns, tag):
        ask = self.ctx.book.best("S")
        if ask:
            self.ctx.submit("B", 100, price=ask[0], tif="IOC")
        self.ctx.set_timer(5_000_000, "tick")
    def on_execution_report(self, r):
        print(r)

sim = m.Simulation(seed=1)
sim.add_noise_background(20_000, m.price(100))            # test traffic, not calibrated
sim.add_strategy(Taker(), latency="colo_typical", subscription="mbo")
sim.run_for(10 * m.NS_PER_S)
sim.finish()
```

## 2. Design decisions

| Id | Decision | Reason |
|---|---|---|
| P-D1 | **Actions are buffered during a callback** and handed to the kernel in order when it returns. `Context` allocates the client ids with the same counter as the kernel, and every hand-over checks it | Python never holds a reference into kernel state, so no unsafe code is needed. The order and timing are those of a Rust strategy (P-1) |
| P-D2 | **`BookView` is the strategy's own reconstruction** (`LocalBook`) from the messages delivered to it | It cannot reach the engine or the publisher (firewall). P-2 checks that it equals the publisher's view after every packet |
| P-D3 | **`ctx.rng` is a `numpy.random.Generator(Philox)`** on the kernel's strategy stream (100 + owner) | Python strategies get NumPy's distributions. Their draws are the kernel stream word for word (P-3), and independent of every other component |
| P-D4 | **Latency and subscription are required arguments** of `add_strategy` | DR-12: every result must state its latency profile. `"constant:NS"` exists for tests and labelled ablations |
| P-D5 | **Every execution reaches `on_trade` exactly once** at every subscription level. On an MBO feed a displayed execution also reaches `on_market_data` (`execute`) as a book change. `on_packet(msgs)` is the optional per-packet mode | One consistent trade stream (e.g. for VWAP) whatever the data level |
| P-D6 | **Errors stop the run.** A Python exception is raised from `run_until` at the failing event; the simulation then refuses to continue | A strategy failure is never silent and never leaves a half-valid run |
| P-D7 | **Misuse guards:** `Context` actions outside callbacks raise `RuntimeError`. A strategy that calls the `Simulation` during a run is refused, because the object is borrowed. No method returns engine or publisher state; test oracles return hashes, and only with `audit=True` | Firewall at the language boundary (`strategy_interface.md` §4) |
| P-D8 | **`config()` records** the seed, run, profile, every component with its latency profile and subscription, the Python version and `PYTHONHASHSEED` | Run record (P-04). A strategy that iterates over sets of strings is reproducible only with a fixed hash seed |
| P-D9 | **The extension never links `libpython`** (PyO3 `extension-module` is always on) | `cargo build` / `test` / `clippy` work in the workspace without Python development libraries |

## 3. Test results (`runs/stage6_inc3/pytest.log`: 18 passed)

| Test | What it checks | Result |
|---|---|---|
| P-1 Twin equivalence (4 seeds) | `TwinQuoter`, a strategy with fixed logic written in Rust and line for line in Python. 3 twins (MBO, L1, MBP-5; latency `colo_fast`, `colo_typical` and a mixed cubic / empirical / lognormal profile) plus a Rust chaos agent and test background, 10 s per seed. Over the 4 seeds: ≈ 4.0 M kernel events, 283 k twin actions, 570 k reports, 2.5 M delivered messages | **SHA-256 of the full event log identical**; kernel counters identical |
| P-2 View check (core of T-19) | Python strategies in packet mode on MBO, L1, MBP-5, Snapshot(3, 1 ms) and no subscription, with a halt and resume: `BookView` after every delivered packet equals the publisher's state after the same feed batch | **pass** (> 1,000 packets per subscription; the no-subscription strategy got exactly the 2 session messages) |
| P-3 RNG | `ctx.rng` is a NumPy `Generator`; its first 1,001 raw words equal the kernel stream (100 + owner) from `rng-dump`, for 2 owners × 2 (seed, run) keys | **identical** |
| P-4 Errors | A `ValueError` in `on_timer` is raised by `run_until`, the clock stops at the failing event, and later runs are refused | **pass** |
| P-5 Misuse | `Context` use outside a callback raises; a strategy calling `Simulation.run_until` from a callback is refused | **pass** |
| P-6 Validation | Bad subscription, unknown or incomplete latency profile, batch mode without `on_packet`, missing latency or subscription argument, unknown market profile, limit order without a price, adding components after the start | **all rejected** |
| P-7 Race sequence | Kernel test K-7 through Python: L1 updates at +4 µs, ack at +7 µs, two fills, `TooLate`, `Unknown` for a never-sent id, with every report field | **exact** |
| P-8 Determinism | A strategy using the NumPy `Generator` API: same seed → same hash and same `ctx.log` records; another seed → different | **pass** |
| P-9 Sessions | `on_session` receives halt and resume; an order sent into the halt is rejected (`Session`) | **pass** |
| P-10 API surface | The public attributes of `Simulation`, `Context` and `BookView` are exactly the documented ones (guard against accidental exposure of engine state) | **pass** |
| P-11 Run record | `config()` contains seed, run, strategy class, subscription, latency profile, and the test background flagged "not calibrated" | **pass** |
| P-12 Objects | Field and `repr` checks; L1 subscribers receive only `bbo` book messages; aggressor ≠ resting side | **pass** |
| P-13 Processes | The same run in two fresh interpreters with `PYTHONHASHSEED` 0 and 12345 gives the in-process hash | **identical** |
| Control for P-1 | A Python twin changed in one statement (modify-down to 2/3 instead of 1/2) | **hash differs** (the test has power) |
| Control for P-2 | Views compared with another subscription's oracle | **mismatch detected** |
| Rust regression | All workspace tests (49 + 2 long runs ignored), `clippy --all-targets`, `fmt --check` | **pass, clean** |

## 4. Cost of Python strategies (`scripts/bench_python.py`, `runs/stage6_inc3/bench_python.jsonl`)

Setup: login node, 1 core; test background at 20,000 msg/s; 60 simulated seconds; latency `colo_typical`.

| Case | Wall time | Simulated s per wall s | Strategy callbacks |
|---|---|---|---|
| Background only | 0.52 s | 115 | 0 |
| 3 Rust twins, MBO | 3.42 s | 17.5 | 5.77 M |
| 3 Python twins, MBO | 8.47 s | 7.1 | 5.77 M |
| 3 Rust twins, L1 | 2.38 s | 25.2 | 4.51 M |
| 3 Python twins, L1 | 6.56 s | 9.1 | 4.51 M |
| 1 Python strategy, MBO, no market-data callbacks | 1.78 s | 33.6 | 1.37 M |
| 1 Python strategy, MBO, `on_market_data` counter | 2.09 s | 28.7 | 1.37 M |
| 1 Python strategy, MBO, `on_packet` counter | 2.16 s | 27.7 | 1.37 M |
| 1 Python strategy, L1, `on_market_data` counter | 1.24 s | 48.3 | 0.73 M |

**Reading:**
* **Same logic, both languages:** a Python strategy costs 2.5–2.8× the wall time of the Rust strategy.
* **Per message:** about 0.2–0.4 µs on top of the Rust path, mostly object creation and the call.
* **Speed:** even three active Python strategies on the full MBO feed run 7× faster than real time on one core.
* **Packet mode** does not help here, because the test background's packets hold about one message. It will matter
  for sweeps and for snapshot subscriptions.

## 5. Updates to the design documents

* `strategy_interface.md` §12: the API as implemented, and its differences from the §2 sketch.
* `software_architecture.md` §2: `mscl-py` status.
* `reproducibility_protocol.md` §3: the Python environment lock and the determinism rules for Python strategies.
* `validation_checklist.md` (V-API-1, V-REPRO-2), `implementation_roadmap.md`, `README.md` (Python quick start).

## 6. Remaining Stage 6 work (gate G6)

| Item | Status |
|---|---|
| `mscl-kernel`, `mscl-md` | ✓ increment 2 |
| `mscl-py` (PyO3 bindings: `Simulation`, `Context`, messages; NumPy `Philox` for the strategy stream) | ✓ this increment |
| `mscl-io` (Arrow event logs, run manifests with config, code and data hashes) | **next** |
| `mscl-replay` (M1 / M2 sources in the kernel; hypothetical-order tracker) and T-D1 (converter from 04:00 with U links, C prices, MPID, NOII, LULD) | next |
| Differential testing at 10⁷ messages; JSONL conformance vectors; MR-1 | open |

## 7. Reproduce

```bash
cd mscl_v2
python3 -m venv .venv && .venv/bin/python -m pip install -r python/requirements-dev.lock
export PATH=$HOME/.cargo/bin:$PATH
.venv/bin/maturin develop --release                     # builds mscl_v2._core into .venv
cargo build --release -p mscl-tools                     # rng-dump, used by P-3
.venv/bin/python -m pytest python/tests -v              # P-1…P-13, controls
.venv/bin/python scripts/bench_python.py 60             # §4
```
