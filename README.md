# MSCL v2: realistic limit order book simulator for pre-deployment strategy testing

**What this folder is.** The research and design foundation (roadmap Stages 1–5) for an empirically calibrated,
order-level LOB simulator. Its purpose is to expose how trading strategies behave under realistic order-book
conditions before real capital is used.
* No simulator code has been written yet, by design (brief §13).
* Small exploratory probes on real Nasdaq data (`analysis/`) test the design's key assumptions.
* `mscl_lob` was only read, never modified.

**Design principle.** Build a realistic order book first, a credible execution environment second, and a
strategy-testing framework third. Optimise for exposing strategy weaknesses, never for making strategies look
profitable.

## Key empirical findings (`analysis/empirical_evidence.md`)

Nasdaq TotalView-ITCH, 8 Dec 2025: AMD and MSFT (small-tick), INTC and NVDA (large-tick).

* **Naive fill rules mis-state fills by up to a factor of 2–3**, in directions that depend on the tick regime
  (EV-06). This was measured with a never-cancelling 100-share order joining the best queue, replayed against real
  MBO data:
  * the "price touched my limit" rule doubles the 1-s full-fill probability on small-tick names (0.22 vs 0.10–0.11);
  * the trade-through rule cuts it to a third on INTC (0.09 vs 0.27).
* **Small-tick names have median spreads of 5–7 ticks** (EV-04). The previous coarse-tick representation merged 5–7
  real price levels.
* **Hidden executions are 19–35 % of executed volume** (EV-02).
* **18–36 % of messages share a nanosecond timestamp** with the previous one (EV-03).
* **Strict FIFO explains 92–99.9 % of executions** (EV-07); priority classes are needed.
* **27–46 % of cancelled orders live under 1 ms** (EV-08).
* **Real orders' fill rates are confounded by their owners' cancellations** (EV-09), so execution must be validated
  with hypothetical-order replay.

## Answers to the brief's seven questions

1. **What does the literature establish?**
   * State-dependent (queue-reactive) intensities, multi-scale clustering (Hawkes, near-critical), long memory from
     order splitting, OFI- and imbalance-driven price formation, concave and partly transient metaorder impact.
   * Distinct large- and small-tick regimes.
   * Queue-reactive models need extra feedback to produce impact [noble2026bridging].
   * Matching engines change generated flow [jericevich2021simulation].
   * → `literature_survey.md` §11.
2. **What is missing in existing simulators?**
   * Order-level execution validated against a model-free reference.
   * Impact that is emergent *and* checked against identifiable quantities.
   * Validated small-tick statistical generators; hidden liquidity and priority classes; realistic latency.
   * Acceptance criteria tied to real day-to-day variability; calibration through the engine.
   * → `literature_survey.md` §11, `existing_simulator_comparison.md`.
3. **Most defensible architecture.**
   * An exact MBO matching engine on the real tick grid, driven by market profiles.
   * A calibrated state-dependent marked point-process background, with a signed-flow memory that makes impact
     emergent.
   * A minimal population: statistical flow, plus a metaorder layer, plus optional market makers for stress.
   * Strategies as ordinary orders behind an information firewall with explicit latency and fees.
   * Four modes (replay, replay + injection, generative, warm start).
   * A Rust core with Python bindings.
   * → `simulator_architecture.md` (decision register DR-01…DR-22).
4. **How to calibrate.**
   * Likelihood for identified components on blocked calibration days.
   * Indirect inference *through the engine* to remove closed-loop bias.
   * Simulated moments only for unidentified parts: hidden flow, background layers.
   * Day-block bootstrap uncertainty propagated to every result; untouched confirmation days.
   * **Requires acquiring contiguous MBO data**; the 23 sample days on hand are development-grade.
   * → `calibration_methodology.md`, `dataset_comparison.md`.
5. **How to establish credible fills.** An evidence ladder:
   * exact engine mechanics;
   * small passive orders vs exact-queue MBO replay (model-free);
   * queue-advance and cancel-position checks;
   * marketable cost vs real aggressors;
   * reaction checks on identifiable impact quantities;
   * strategy-level consistency;
   * finally, shadow trading against the user's own fills.
   * → `execution_validation.md`, Experiment 5.
6. **How to stress-test strategies.**
   * 15 scenarios, each with its magnitude taken from empirical quantiles, real episodes or exchange mechanisms
     (non-grounded ones labelled "sensitivity").
   * A robustness grid with variance decomposition and failure-region search.
   * A gated path: simulation → shadow → small live.
   * → `stress_testing.md`, `strategy_testing.md`.
7. **What remains between simulation and live performance.**
   * Strategy-specific market reaction; adaptation of other participants; model risk outside the validated envelope;
     non-stationarity; tails beyond the data; fragmentation (single venue); infrastructure; hidden and pegged
     liquidity; auctions; costs outside the book; statistical uncertainty.
   * → `assumptions_and_limitations.md` §3.

## Document index

| Group | Files |
|---|---|
| Literature and audit | [`literature_survey.md`](literature_survey.md), [`literature_matrix.csv`](literature_matrix.csv), [`key_references.bib`](key_references.bib), [`existing_mscl_lob_audit.md`](existing_mscl_lob_audit.md), [`existing_simulator_comparison.md`](existing_simulator_comparison.md) |
| Simulator design | [`simulator_requirements.md`](simulator_requirements.md), [`simulator_architecture.md`](simulator_architecture.md), [`lob_mechanics.md`](lob_mechanics.md), [`matching_engine_specification.md`](matching_engine_specification.md), [`order_flow_models.md`](order_flow_models.md), [`queue_dynamics_and_execution.md`](queue_dynamics_and_execution.md), [`price_formation.md`](price_formation.md), [`background_agents.md`](background_agents.md), [`strategy_interface.md`](strategy_interface.md), [`mathematical_models.md`](mathematical_models.md) |
| Data and calibration | [`data_requirements.md`](data_requirements.md), [`dataset_comparison.md`](dataset_comparison.md), [`calibration_methodology.md`](calibration_methodology.md), [`parameter_estimation.md`](parameter_estimation.md), [`assumptions_and_limitations.md`](assumptions_and_limitations.md) |
| Benchmarks and experiments | [`benchmark_design.md`](benchmark_design.md), [`benchmark_metrics.md`](benchmark_metrics.md), [`experimental_protocol.md`](experimental_protocol.md), [`execution_validation.md`](execution_validation.md), [`statistical_fidelity.md`](statistical_fidelity.md), [`stress_testing.md`](stress_testing.md), [`strategy_testing.md`](strategy_testing.md), [`ablation_and_sensitivity.md`](ablation_and_sensitivity.md), [`reproducibility_protocol.md`](reproducibility_protocol.md) |
| Implementation planning | [`software_architecture.md`](software_architecture.md), [`implementation_roadmap.md`](implementation_roadmap.md), [`computational_requirements.md`](computational_requirements.md), [`validation_checklist.md`](validation_checklist.md) |
| Evidence | [`analysis/empirical_evidence.md`](analysis/empirical_evidence.md), `analysis/empirical_probe.py`, `analysis/hypothetical_fill_probe.py`, and their JSON outputs |

## Identifier scheme (used across documents)

| Prefix | Meaning | Defined in |
|---|---|---|
| AUD-xx | Audit finding on `mscl_lob` | `existing_mscl_lob_audit.md` |
| EV-xx | Empirical evidence from probes | `analysis/empirical_evidence.md` |
| DR-xx | Design decision | `simulator_architecture.md` §2 |
| AS-xx, LD-x, GAP-x | Assumption, data limitation, simulation-to-live gap | `assumptions_and_limitations.md` |
| F-, R-, X-, I-, C-, V-, S-, P-, G- | Requirements | `simulator_requirements.md` |
| T-n, INV-n, RC-n | Engine tests, invariants, replay conformance | `matching_engine_specification.md` |
| M-OF/BS/EX/PR/LQ/TM/CV/CD/DG-xx | Benchmark metrics | `benchmark_metrics.md` |
| EXP-n | Experiments | `experimental_protocol.md` |
| ST-xx | Stress scenarios | `stress_testing.md` |
| A-xx | Ablations | `ablation_and_sensitivity.md` |
| T-D1, T-M1, … | Open tasks | `implementation_roadmap.md` |

## Status and decisions needed (3 Dec 2026)

* **Delivered:** Stages 1–5 (documents) and the exploratory probes.
* **Stage 6 increment 1** (`reports/stage6_increment1.md`):
  * Rust matching engine and core LOB (`crates/`);
  * Python reference engine (`python/`);
  * tests: conformance, 10⁸-message fuzz, differential (identical on 1.9 M messages), cross-machine determinism;
  * replay conformance with 0 mismatches over 530 real stock-days (915.6 M messages);
  * throughput: 5–10 M msg/s replay, 3–4 M msg/s matching, per core.
* **Stage 6 increment 2** (`reports/stage6_increment2.md`):
  * event kernel (`crates/mscl-kernel`): keyed Philox RNG streams (identical to NumPy), latency layers and profiles,
    FIFO order-entry, report and feed channels, anonymous exchange ids, strategy and background interfaces;
  * market-data publisher (`crates/mscl-md`): MBO, MBP-N, L1 and snapshot feeds; subscriber books built only from
    delivered messages;
  * tests K-1…K-12 and a 32-seed soak (92 M kernel events, 0 violations); full simulation bitwise identical across
    machines.
* **Stage 6 increment 3** (`reports/stage6_increment3.md`): Python bindings (`mscl_v2._core`). Python strategies
  run inside the Rust simulation; a Python twin of a Rust strategy gives a bitwise-identical event log.
* **Stage 6 increment 4** (`reports/stage6_increment4.md`): event logs (Arrow IPC, byte-identical across machines)
  and run manifests (configuration hash, code identity, outputs with SHA-256). `mscl-log verify` replays a log through
  the engine.
* **Stage 6 increment 5** (`reports/stage6_increment5.md`): data pipeline for Nasdaq ITCH (T-D1), replay with
  injection (M2) and warm start, LOBSTER export.
  * 20 raw days decoded (11.4 billion messages) and replayed from the start of the feed: 491 clean symbol-days.
  * Every one of 751.8 M LOBSTER rows and books equals the independent BRACE rebuild.
  * Strategies can trade against a real day from Python (`Simulation.add_itch_replay`).
* **Stage 7 increment 1** (`reports/stage7_increment1.md`): the measurement layer for the background flow and the
  first model, end to end.
  * Flow observer (`crates/mscl-flow`): one implementation turns a real replay or a simulation into event,
    order-lifetime and book-grid tables; identical tables for a run observed live and replayed.
  * Flow tables for all 491 real symbol-days; 12 benchmark metrics with real-to-real bands on 4 development stocks.
  * M0 (Poisson baseline): generator, estimator, recovery through the engine, and a development screen. M0 fails
    the lifetime, timing, sweep and cancel-position metrics, as a baseline should.
* **Stage 7 increment 2** (`reports/stage7_increment2.md`): M1, the queue-reactive baseline, end to end.
  * Arrivals on book-state cells with seasonality, cancellation by age and birth position (with its fleeting part),
    replace marks and hidden adds; exact simulation with common random numbers; warm start that adopts the real
    resting orders with their ages.
  * M1 beats M0 on held-out days in every stock and era (+0.7 to +2.7 nats per event), mostly through cancellations.
  * In closed loop it repairs order lifetimes and sweeps, not clustering, and its L1 queues grow too long: the
    targets of increments 3 and 4.
* **Stage 7 increment 3** (`reports/stage7_increment3.md`): what makes the closed loop realistic.
  * The planned state-dependent marks did not help and were dropped. The queue drift of increment 2 was a cancellation
    problem: M2 stratifies the cancellation hazard by location (at the best, behind it) with covariates for queue
    position, imbalance, size and distance, Gamma-shrunk, and replace marks by location (EV-15 … EV-17).
  * M3 adds Hawkes excitation of adds and market orders (10 µs … 1 s, EM accelerated by SQUAREM): +2.8 to +4.1 nats per
    arrival on held-out days in every stock and era.
  * Out of sample the M3 family fails 15–16 Tier A checks of 64 against 22 for M1; clustering and the closed-loop event
    level (0.84–2.6 × real by cell) remain: the target of increment 4.
* **Next:** Stage 7 increment 4 (closed-loop calibration by simulated moments; excited cancellations; M4 flow memory).
  Stage 6 leftovers (IEX / CHI-X converters, conformance vector files, MR-1) remain open.
* **Decisions for the user** (`implementation_roadmap.md`):
  1. data acquisition for calibrated claims (G4);
  2. Rust core vs Python fallback;
  3. CME closed-book validation profile;
  4. first external strategy and its live or paper logs for shadow validation.

## Build and test (Stage 6)

```bash
cd mscl_v2 && export PATH=$HOME/.cargo/bin:$PATH     # Rust 1.100.1, pinned in rust-toolchain.toml
cargo test --release                                  # conformance, fuzz, determinism, kernel K-1…K-12
cargo build --release -p mscl-tools
python3 python/tests/diff_engines.py                  # Rust engine vs Python reference engine
/home/s24124/mscl_lob/.venv/bin/python python/tests/rng_crosscheck.py   # kernel RNG vs NumPy
./target/release/mscl-sim 2026 30 20000 4 mbo colo_typical             # simulation with test traffic: hash, throughput
# real data (T-D1): raw ITCH day -> per-symbol Arrow tables -> replay from the feed start (integrity, trades, LOBSTER)
./target/release/itch-ingest RAW.gz 2019-12-30 data/nasdaq/itch AAPL AMD INTC PEP
./target/release/itch-replay data/nasdaq/itch/2019-12-30 PEP --m2-check --lobster-csv /tmp/lobster
./target/release/replay-check /home/s24124/mscl_lob/data/lobster_src/AMD_2025-12-08_lob10.npz
# background flow (Stage 7): real day -> flow tables; M0 / M1 fit; closed loop from the real 09:45 book
./target/release/flow-extract data/nasdaq/itch/2019-12-30 PEP data/flow/real/2019-12-30
./target/release/flow-sim data/nasdaq/itch/2019-12-30 PEP --model m0 --params M0.json --from 09:45 --to 15:45 --seed 1 --out /tmp/pep_m0
./target/release/flow-sim data/nasdaq/itch/2019-12-30 PEP --model m1 --params M1.json --from 09:45 --to 15:45 --seed 1 --out /tmp/pep_m1
```

## Python quick start (Stage 6 increment 3)

```bash
cd mscl_v2
python3 -m venv .venv && .venv/bin/python -m pip install -r python/requirements-dev.lock
PATH=$HOME/.cargo/bin:$PATH .venv/bin/maturin develop --release   # builds mscl_v2._core
.venv/bin/python -m pytest python/tests -q
```

```python
import mscl_v2 as m

class Taker:                                   # any object with some of the Strategy callbacks
    def on_start(self, ctx):
        self.ctx = ctx
        ctx.set_timer(1_000_000, "tick")
    def on_timer(self, t_ns, tag):
        ask = self.ctx.book.best("S")          # the strategy's delivered view, never the true book
        if ask:
            self.ctx.submit("B", 100, price=ask[0], tif="IOC")
        self.ctx.set_timer(5_000_000, "tick")

sim = m.Simulation(seed=1)
sim.add_noise_background(20_000, m.price(100))                  # test traffic, not calibrated
sim.add_strategy(Taker(), latency="colo_typical", subscription="mbo")
sim.run_for(10 * m.NS_PER_S)
sim.finish()
print(sim.stats()["agents"], sim.config()["components"])
```

To keep the run: `m.Simulation(seed=1, out_dir="runs/my_run")`. `finish()` then writes the event log, the
strategies' `ctx.log` records and `manifest.json`. Read them with `mscl_v2.io.load_run("runs/my_run")` (needs pyarrow),
and check them with `target/release/mscl-log verify runs/my_run`.

## Reproduce the probes

```bash
cd mscl_v2/analysis
PY=/home/s24124/mscl_lob/.venv/bin/python; SRC=/home/s24124/mscl_lob/data/lobster_src
$PY empirical_probe.py $SRC empirical_probe_2025-12-08.json AMD:2025-12-08 INTC:2025-12-08 NVDA:2025-12-08 MSFT:2025-12-08
$PY hypothetical_fill_probe.py $SRC hypothetical_fill_2025-12-08.json 100 1500 AMD:2025-12-08 INTC:2025-12-08 NVDA:2025-12-08 MSFT:2025-12-08
```

## Reproduce the confirmation study (pre-registered, 10 Dec 2026)

Design and tests: `runs/confirm/PREREGISTRATION.md` (frozen before any result; SHA-256 in `runs/confirm/prereg.sha256`);
everything added later is listed, with times, in `runs/confirm/NOTES_AFTER_FREEZE.md`. On n65, from a tree with
`data/` and `.venv/` linked (`/wd/users/s24124/mscl_v2_conf`):

```bash
# new days: Nasdaq TotalView-ITCH sample files, parallel byte ranges (resumable)
python scripts/data/fetch_ranges.py <DEST_DIR> <URL> [<URL> ...] --workers 64
sbatch -c 8 --array=0-2 scripts/cluster/n65_confirm_ingest.sh                       # ingest, replay, flow tables
# 20 new instruments x 2 eras: fits (M0, M1, M2, M3, BG) and closed-loop moments, then agent calibrations
sbatch -c 12 --array=0-20 --export=ALL,KIND=prep scripts/cluster/n65_confirm.sh
sbatch -c 16 --array=0-20 --export=ALL,KIND=cal,ERA=A,FOLD=0 scripts/cluster/n65_confirm.sh   # (and A 1, C 0, C 1)
# later days: fits on the 8 era-C days, then closed-loop moments (incl. agents, both folds)
sbatch -c 8 --array=0-24 --export=ALL,KIND=oot scripts/cluster/n65_confirm.sh
sbatch -c 8 --array=0-24 --export=ALL,KIND=ootsims scripts/cluster/n65_confirm.sh
python -m mscl_v2.exp.confirm analyze runs/confirm/results        # the pre-registered tables and tests
python -m mscl_v2.exp.confirm_extra runs/confirm/sensitivity      # exploratory sensitivity
# exploratory: other venues (BX, PSX) through the same engine
sbatch -c 8 --array=0-15 scripts/cluster/n65_venues.sh && python -m mscl_v2.exp.venues runs/confirm/venues
```
