# Software architecture

This is the deliverable for brief §11. It covers the technology choice, module structure, event kernel, data flow,
configuration, logging, testing and parallel execution. Functional requirements are in `simulator_requirements.md`
and the engine contract in `matching_engine_specification.md`.

## 1. Technology evaluation

| Option | Correctness | Performance | Maintainability | Research workflow fit | Precedent | Verdict |
|---|---|---|---|---|---|---|
| **Pure Python** (ABIDES-style) | Easy to read; dynamic typing hides errors | Too slow for 10⁹–10¹⁰ events per experiment (Experiments 5, 10) | High for researchers | Excellent | ABIDES (`mscl_lob` ran it as CPU arrays) | Reference engine only |
| **Python + numba** | Order-level structures (hash maps, linked queues) are awkward in nopython mode | Good for array kernels; poor for pointer-heavy books | Medium | Good | `mscl_lob` hawkes / replay | Estimators and analysis |
| **JAX / GPU batched** (JAX-LOB, `mscl_lob` engine) | Fixed-capacity arrays; branching is masked | Excellent for many identical small books; `mscl_lob` was latency-bound (1–33 % SM activity, memory note) | Medium–low | Good for RL | JAX-LOB, `mscl_lob` | Rejected for the core (variable-length MBO, exactness, determinism) |
| **C++** | Fast; memory-safety risks; UB can break determinism | Excellent | Medium (build systems) | pybind11 OK | El Karmi 2025, MAXE | Viable alternative |
| **Rust** | Memory safety without GC; deterministic; no UB in safe code | Excellent (comparable to C++) | Good (cargo, clippy, tests) | PyO3 / maturin; arrow-rs, polars | NautilusTrader, hftbacktest | **Chosen (DR-15)** |
| Julia | Good | Good | Medium | Smaller ecosystem in this group | CoinTossX agents | Not chosen |

* **Decision.** Rust for the engine, kernel, market-data publisher, background flow sampler, replay and I/O. Python
  for strategies (through bindings), calibration, benchmark, experiment orchestration and analysis. A pure-Python
  reference engine (ported from `mscl_lob/baselines/common/lobbook.py`) supports differential testing.
* **Fallback.** If Rust capacity is a constraint, Stage 6 starts with the Python reference engine plus a numba
  sampler. It accepts lower throughput and re-targets EXP-13. The interfaces below are language-neutral, so the core
  can be swapped later.

## 2. Repository structure

```
mscl_v2/
├── crates/                      Rust workspace
│   ├── mscl-core/               primitive types (Price i64, Qty u32, OrderId u64, Side, TsNs i64, Seq u64), messages
│   ├── mscl-book/               MBO book: price ladder + far map, priority classes, intrusive queues, MBP views
│   ├── mscl-engine/             matching, validation, STP, sessions, LULD; profile-driven
│   ├── mscl-profile/            market-profile schema, tick / lot tables, fee schedules (serde + validation)
│   ├── mscl-kernel/             discrete-event kernel: event queue, clocks, latency models, RNG streams
│   ├── mscl-md/                 market-data publisher: MBO feed, MBP-N / L1 builders, per-subscriber delivery
│   ├── mscl-flow/               background population: intensities, thinning, marks, cancel models, L-B, L-C; since Stage 7 increment 1 the flow observer (`observe`, `tables`) and the M0 baseline (`m0`)
│   ├── mscl-replay/             MBO replay sources (LOBSTER / ITCH-derived Arrow), M2 injection, hypothetical tracker; implemented in Stage 6 increment 5 as `mscl-data` (ITCH decoding, tables, replay source, LOBSTER export), kernel replay sources with warm start, and `Engine::replay_m2`
│   ├── mscl-io/                 Arrow IPC writers / readers, run manifests, hashing
│   └── mscl-py/                 PyO3 bindings (Simulation, Context, messages, replay utilities); implemented in Stage 6 increment 3 as `mscl_v2._core` (maturin, `pyproject.toml`)
├── python/mscl_v2/
│   ├── api/                     Strategy protocol, Context wrapper, reference strategies, Gymnasium adapter
│   ├── data/                    ingestion → event tables, integrity checks, manifests (pipeline steps 1–5)
│   ├── calib/                   seasonality, EM (QR + Hawkes), flow memory, marks, Cox / competing risks, SMM, bootstrap (increment 1: `m0.py`; increment 2: `m1.py`; increment 3: `hawkes.py`)
│   ├── bench/                   metric implementations (M-*), R2R bands, scorecards, plots (increment 1: `tables.py`, `metrics.py`, `r2r.py`; increment 2: M-OF-01s)
│   ├── exp/                     experiment drivers EXP-1…13, pre-registration helpers (increment 1: `m0_screen.py`, `m0_recovery.py`; increment 2: `m1_screen.py`, `m1_recovery.py`; increment 3: `m3_recovery.py`)
│   ├── ref_engine/              pure-Python reference matching engine (oracle)
│   └── cluster/                 SLURM array launchers, task pools (patterns from mscl_lob/scripts)
├── configs/                     profiles/, latency/, fees/, experiments/
├── tests/                       Rust + Python tests, conformance vectors, golden replay files
├── analysis/                    exploratory probes (EV-xx)
└── docs (this folder's *.md)
```

## 3. Event kernel

```
loop:
  (t, seq, ev) = queue.pop_min()                       # total order (time, tie_key, seq)
  match ev:
    Inbound(msg)        → engine.process(msg) → outbound messages
    BackgroundCandidate → flow.thinning_accept(t, engine.book_view()) → maybe Inbound(order)
    ScheduledCancel(id) → Inbound(Cancel(id))           # C2 planned lifetimes
    Delivery(sub, msg)  → subscriber.on_message(msg)    # after feed / ack latency
    Timer(sub, tag)     → subscriber.on_timer
    Session(cmd)        → engine.session(cmd)
  for out in outbound:
    publish to md (→ schedule Delivery per subscriber with latency draw)
    exec reports (→ schedule Delivery to owner with ack latency)
    flow.on_book_event(out)                             # update state x_t, R_{e,m}, M_t
  flow.schedule_next_candidate(t)                       # thinning bound recomputed after state change
```

* **Single-threaded per simulation.** No locks. Determinism follows from the total order and the keyed RNG streams.
* **Strategy callbacks.** Python strategies run inside the kernel loop through PyO3. The GIL is held only during the
  callback. Rust strategies are called directly.
* **Clock.** i64 nanoseconds since the session date's midnight (exchange time).
* **Implemented** (Stage 6 increment 2: `crates/mscl-kernel`, `crates/mscl-md`; `reports/stage6_increment2.md`).
  * **Events:** arrival, delivery, timer, background wake-up, scripted message, snapshot tick.
  * **Background interface:** `next_wake` / `wake` / `on_events`. A wake-up is re-queried after every engine batch,
    and stale wake-ups are dropped by a generation counter. This covers both thinning with state-dependent bounds
    and state-independent candidate streams.
  * **Order keys and channels:** the total order key, the FIFO channels, packet-level latency draws and
    kernel-assigned exchange ids are described in `matching_engine_specification.md` §5 and
    `queue_dynamics_and_execution.md` §5.5.
  * **`ScheduledCancel` and `Session`** are not separate kernel events. Planned cancels are background wake-ups, and
    session commands are scripted messages.

## 4. Interfaces between components

| Interface | Direction | Content |
|---|---|---|
| `Engine::process(InboundMsg) -> Vec<OutboundMsg>` | kernel → engine | Pure function of book state + message |
| `Engine::book_view() -> &BookView` | engine → background flow **only** | Read-only state for intensities (AS-05). Not exposed to strategies |
| `Publisher::publish(OutboundMsg)` | engine → md | Builds MBO / MBP / L1 |
| `Subscriber` trait | md / kernel → strategies | Message delivery after latency |
| `Strategy` trait / Python protocol | subscriber side | `strategy_interface.md` |
| `FlowModel` trait | kernel ↔ flow | `intensity_bound(t)`, `accept(t, view)`, `sample_event(view)`, `on_book_event(ev)` |
| `ReplaySource` trait | replay → kernel | Yields real inbound messages (M1 / M2 / M4) |

**The firewall is structural.** `book_view()` is visible only inside the Rust crate graph through `mscl-flow`.
`mscl-py` exports no accessor for it.

## 5. Data flow and logging

* **Engine event log** (ground truth). Every inbound and outbound message with (ts, seq), plus hidden-order state
  changes. Arrow IPC (zstd), written in batches of 64k rows. About 20 bytes per message compressed.
* **Per-subscriber logs.** Delivered messages (optionally sampled), actions, execution reports.
* **Metric hooks.** Streaming accumulators for the cheap metrics (rates, spread histograms), so that the full logs
  need not be re-read for every metric. Expensive metrics read the logs offline.
* **Flow tables** (Stage 7 increment 1, `crates/mscl-flow`). The flow observer reads only the public events of any
  engine stream, real replay or simulation, and writes `<stem>.flow.arrow` (one row per book-changing feed event,
  executions grouped by aggressor, with the book state before it), `<stem>.orders.arrow` (order lifetimes) and
  `<stem>.grid.arrow` (100-ms book samples), plus exact exposure integrals in `<stem>.flow.json`. Estimators and
  metrics read only these tables, so real and simulated statistics come from one implementation. As a kernel
  `Recorder` it records simulations live; `flow-extract` and `flow-sim` are the command-line front ends.
  Increment 2 adds each order's population flag, reference best and drift, and the exposures of the cancellation
  models' risk set (`data_requirements.md`, steps 3–5). The generators live beside it: `m0` (B-POI) and `m1` (B-QR:
  queue-reactive arrivals with seasonality, cancellation C2, replace marks, hidden adds; `order_flow_models.md`
  §5.1); `flow-sim --model m0|m1` runs either from a warm start. Increment 3 extends `m1` with the optional
  components of M2 (stratified cancellation at and behind the best) and M3 (excitation by branching), selected by the
  parameter file; `flow-sim --model m2|m3` runs them and refuses a parameter file whose optional blocks do not match the
  name. Event times are computed with `m0::after`, which returns "never" beyond the representable horizon. The
  excitation estimator (`calib/hawkes.py`) uses numba (pinned in `python/requirements-dev.lock`).
* **Exports.** LOBSTER-format message + 10-level book files from any log, for LOB-Bench comparability (M-DG-02) and
  for the external-baseline scoring path inherited from `mscl_lob/baselines/common/lobbook.py`.
* **Implemented** (Stage 6 increment 4, `crates/mscl-io`; `reports/stage6_increment4.md`).
  * **Tables.** Six Arrow IPC files per run: `arrivals`, `events` (all engine output, including hidden executions),
    `batches`, `deliveries`, `actions`, `reports`. The run's `manifest.json` lists them.
  * **Compression.** LZ4 frame instead of zstd: pure Rust, so the static musl builds need no C toolchain.
  * **Size.** 20.9 bytes per engine event, which meets the estimate above.
  * **Properties.** The files are byte-identical across machines and builds. `mscl-log verify` replays the arrivals
    through the engine and checks every logged event.
  * **Not yet done.** LOBSTER export moves to the replay increment. Metric hooks come with the first Stage 7 metrics.

## 6. Configuration and experiments

* **YAML configs** validated by pydantic (Python) / serde (Rust) schemas:
  * profile;
  * parameter-set reference;
  * mode (M1–M4);
  * population layers;
  * latency;
  * strategies;
  * recorders;
  * seeds.
* **Content-addressed.** The run manifest stores the config hash (`reproducibility_protocol.md` §4).
* **Experiment drivers** (`python/mscl_v2/exp/`) expand an experiment config into run specifications, i.e.
  (stock, day, t₀, mode, draw, seed, strategy). They submit them as SLURM arrays or local process pools, and merge
  results idempotently by run_id.

## 7. Parallel simulation

* **Embarrassingly parallel.** One process per run specification. Thousands of independent runs per experiment.
* **Local.** A process pool on the login node (40 CPUs), only for small jobs.
* **Cluster.** n65 SLURM arrays with throttling (`reproducibility_protocol.md` §7).
* **GPU.** Only for optional neural components (deep QR ablation [bodor2025deep], deep baselines). Never needed by the
  core.

## 8. Performance engineering

| Concern | Approach |
|---|---|
| Book operations | Slab arena, intrusive lists, ladder + bitset, no allocation in hot paths |
| Intensity evaluation | Incremental R_{e,m} and M_t updates (O(types × decays) per event); state cell index cached and updated on book events |
| Thinning | Tight bounds per seasonality bin; rejection rate monitored (target < 50 %) |
| Logging | Batched columnar writes; optional sampling of strategy-delivered messages |
| Profiling | `cargo flamegraph` / `perf` for Rust; py-spy for Python callbacks; EXP-13 |
| Python callback overhead | Batched delivery option (`snapshot(Δ)`); Rust strategies for the throughput-critical reference strategies |

## 9. Testing pyramid

| Level | Content |
|---|---|
| Unit (Rust) | Book, engine, kernel, RNG, latency, flow components |
| Conformance | T-1…T-19 vectors (`matching_engine_specification.md` §9) |
| Property-based | proptest fuzzing of invariants INV-1…INV-10 |
| Differential | Rust engine vs Python reference engine on random and replayed streams |
| Replay golden files | RC-1 on selected real stock-days (hash of the reconstructed book sequence) |
| Statistical regression | Fixed-seed short simulations: key metric values within tolerance after each change to `mscl-flow` |
| Strategy API | Leak tests (T-19), race tests (T-17), accounting (T-18) |

## 10. Reuse of `mscl_lob` code (read-only; copied, not imported)

| Source | Becomes |
|---|---|
| `baselines/common/lobbook.py` | `python/mscl_v2/ref_engine/` (extended to classes, order types, validation) |
| `src/mscl/hawkes.py` (EM, `_full_R`, `_x_and_bounds`, simulation) | `python/mscl_v2/calib/hawkes_em.py` (generalised to state cells and marks) |
| `src/mscl/impact.py` (`fit_law`, `day_bootstrap`, C1–C5) | `python/mscl_v2/bench/impact_diag.py` |
| `src/mscl/metrics.py` (W1, L1, Hurst, sign memory) | `python/mscl_v2/bench/` (with M-14 fix) |
| `src/mscl/data.py` (strata, splits logic) | `python/mscl_v2/data/splits.py` |
| `analysis/*.py` (v2 probes) | `python/mscl_v2/data/` + `bench/` (exact-replay reference) |
| BRACE `itch_filter.c`, `itch_to_lobster.py` | Extended copies under `python/mscl_v2/data/` (task T-D1). BRACE originals untouched |
