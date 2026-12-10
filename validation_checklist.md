# Validation checklist

This is the gate-by-gate checklist referenced by the requirements (V-xx) and the roadmap (gates G1…G10). An item is ticked only
with evidence: a file, a test or a report. Status as of 2 Dec 2026 (updated after Stage 7 increment 1):
* ✓ = done;
* ◐ = partial;
* ☐ = open.

## V-LIT: literature and traceability (G1)

| # | Item | Status | Evidence |
|---|---|---|---|
| V-LIT-1 | Survey covers brief §3 A–G, with an "adopt / adapt / reject" conclusion per section | ✓ | `literature_survey.md` |
| V-LIT-2 | Recent work (2024–2026) searched and verified online | ✓ | bib entries marked `verified 2026-12-01` |
| V-LIT-3 | Unverified bib entries spot-checked (pages, author lists: `espana2025reinforcement`, `zhong2025kanformer`, `nagy2025lobbench` co-authors, `cont2023limit`, `belcak2022fast`, `shi2022state`, `huang2015ergodicity`) | ☐ | T-L1 |
| V-LIT-4 | Every DR-xx cites literature, EV-xx or AS-xx | ✓ | `simulator_architecture.md` §2 |
| V-LIT-5 | Existing simulators compared on stated criteria, with adopt / improve / reject | ✓ | `existing_simulator_comparison.md` |

## V-AUD: audit (G1)

| # | Item | Status | Evidence |
|---|---|---|---|
| V-AUD-1 | All `mscl_lob` core modules read; findings with line references | ✓ | `existing_mscl_lob_audit.md` |
| V-AUD-2 | Converter (BRACE) behaviour checked at source | ✓ | audit §4 |
| V-AUD-3 | `mscl_lob` left unchanged (only read; probes write to `mscl_v2/analysis/`) | ✓ | — |
| V-AUD-4 | Each finding mapped to a v2 response | ✓ | audit §6 |

## V-MECH: exchange mechanics (G2)

| # | Item | Status | Evidence |
|---|---|---|---|
| V-MECH-1 | Each rule tagged EX / REG / DATA / SIM / UNV | ✓ | `lob_mechanics.md` |
| V-MECH-2 | Current compliance date of the $0.005 increment (after Release 34-105656) | ◐ | For the data on hand: no half-penny quoting by any sample stock on any of the 20 days through 12 Jun 2026 (≤ 0.02 % of adds off the $0.01 grid, none on a half-penny; `runs/stage7_inc1/tick_check.txt`). The rule's compliance date itself is still unverified (T-M1) |
| V-MECH-3 | Round-lot tier effective date for the simulated days | ☐ | T-M1 |
| V-MECH-4 | Reserve-refresh priority semantics in ITCH | ☐ | T-M1 |
| V-MECH-5 | LULD doubling windows (sources differ) | ☐ | T-M1 |
| V-MECH-6 | Fee schedules entered for every simulated date | ☐ | T-M1 |
| V-MECH-7 | EV-07 non-FIFO executions explained (ELO / reserve / artefact) | ◐ | Artefact ruled out: with complete data from the feed start, strict FIFO explains 98.17 % (`analysis/empirical_evidence.md` EV-07). ELO vs reserve refresh still open (T-M2) |
| V-MECH-8 | Conformance vectors T-1…T-19 written as data files | ◐ | Written as Rust tests with exact event sequences; JSONL vector files not yet exported |

## V-DATA: data (G4, G6)

| # | Item | Status | Evidence |
|---|---|---|---|
| V-DATA-1 | Inventory of data on hand | ✓ | EV-10 |
| V-DATA-2 | Dataset comparison and recommendation | ✓ | `dataset_comparison.md` |
| V-DATA-3 | **Acquisition decision** | ☐ | user decision (roadmap) |
| V-DATA-4 | Converter extensions T-D1 implemented and tested | ☐ | S6 |
| V-DATA-5 | Integrity reports for every ingested stock-day; quarantine list | ◐ | Nasdaq ITCH: integrity report for all 491 symbol-days, all clean (`runs/stage6_inc5/itch_summary.json`); flow tables for all 491, 0 anomalies (`runs/stage7_inc1/flow_extract_summary.json`), re-extracted in Stage 7 increment 2 with identical counts (`runs/stage7_inc2/flow_extract_summary.json`). IEX / CHI-X open |
| V-DATA-6 | Split blocks defined; confirmation days untouched (access log) | ☐ | `calibration_methodology.md` §2 |
| V-DATA-7 | Licences and redistribution terms recorded | ☐ | `reproducibility_protocol.md` §2 |

## V-ENG: engine (G6 = EXP-1)

| # | Item | Status | Evidence |
|---|---|---|---|
| V-ENG-1 | T-1…T-19 pass in CI | ◐ | T-1…T-17 pass (`cargo test`); kernel K-1…K-12 pass, and K-6 covers the core of T-19 (every subscriber view = publisher view after the same feed batch); T-18 passes (Stage 8 increment 1); the T-19 perturbation audit and T-16 through the Python path pass (Stage 8 increment 2, PF-5); CI not yet set up |
| V-ENG-2 | Fuzzing: 10⁸ events, zero invariant violations | ✓ | 10⁸ messages, shadow model per message (`runs/stage6/fuzz_1e8.log`) |
| V-ENG-3 | Differential test vs Python reference engine: identical outputs | ◐ | 1.9 × 10⁶ messages / 4.46 × 10⁶ events identical; 3/3 mutations detected. Target 10⁷ in CI-nightly |
| V-ENG-4 | Replay conformance RC-1 on 23 ITCH days × 20 symbols: zero unexplained mismatches | ✓ | RC-1 on 530 stock-days (increment 1). Since increment 5, replay from the feed start (T-D1): 20 raw days, 491 symbol-days, 623 M messages with 0 unknown references, 0 seeds and 0 crossed books. All 751.8 M LOBSTER rows and 10-level books equal the BRACE rebuild, built independently from the same raw files. M2 equals pure replay on every symbol-day |
| V-ENG-5 | Determinism T-13 across machines | ✓ | Engine: same SHA-256 on the login node and n89. Full simulation (kernel, latency draws, 4 strategies): 6.26 M records, same SHA-256 on the login node (glibc and musl) and n89 (`reports/stage6_increment2.md` K-9b) |
| V-ENG-6 | Throughput ≥ 1 M msg/s/core (replay) | ✓ | Replay 5.4–10.5 M msg/s (login node), 1.7–9.5 M (n65); matching 2.8–4.2 M. Kernel with test traffic: 2.33 M arrivals/s without strategies, 0.32 M with 4 MBO strategies (P-01 full-simulation target 100–300 k met; test books are thin) |

## V-CAL: calibration (G7, G9)

| # | Item | Status | Evidence |
|---|---|---|---|
| V-CAL-1 | EXP-2a recovery: coverage ≥ 0.8 for identified groups | ◐ | M0 baseline: 20 datasets × 40 days × 2 regimes (INTC, AMD) through the engine; coverage 0.85–0.95 for every group, bias ≤ 0.1 % (`runs/stage7_inc1/m0_recovery.json`). M1: 20 datasets × 20 days × 3 truths (INTC, AMD, INTC with reactive hazards on); coverage 0.83–0.93 and bias ≤ 0.2 % for rates, seasonality, planned and reactive hazards and the one-tick offset law; the two-tick quote-improvement probability (−5 to −7 %) and the replace marks (−0.04 to −0.4 %, coverage 0.22–0.79) are biased by what the feed hides (orders executing against hidden interest on arrival), and the market-order limit is not identified (`runs/stage7_inc2/m1_recovery.json`). **G7, increment 10: not met as written; closed by the user as passed with documented failures (9 Dec 2026).** EXP-2a for the selected background, 20 datasets × 10 days × 2 regimes (INTC A m3qdrx, AMD C m3qdr), B = 100: mean bias ≤ 1.3 % per group except INTC behind-best (−3.8 %) and the refill law; coverage < 0.8 in 4 of 7 interval groups on INTC A and 4 of 5 on AMD C, because the day-block bootstrap is too narrow (half-width factor to reach 0.9: INTC A: at-best rate 1.40×, behind-best rate 3.95×, at-best counts 4.05×, replace marks 1.55×, refill probability 3.70×, refill delay 31.55×; AMD C: at-best rate 1.55×, behind-best rate 1.75×, at-best counts 3.25×, behind-best counts 1.05×, replace marks 5.05×). Agent parameters (labc, 5 datasets × 2 stock-eras): not identified; only bound-pinned ones come back (`runs/stage7_inc10/`, `reports/stage7_increment10.md` §5–6) |
| V-CAL-2 | Every parameter has a provenance record | ◐ | `calibration_methodology.md` §11. M0 and M1 parameter files carry their fit days, the SHA-256 of every input table, the code identity (commit, dirty flag), the estimator's settings and diagnostics (merges, EM / IPF convergence) (`calib/m0.py`, `calib/m1.py`); simulation summaries carry the parameter file's SHA-256 |
| V-CAL-3 | Closed-loop diagnostics reported; indirect-inference corrections ≤ 1.5× or flagged | ◐ | Increment 10 flags the DR-14 structure warning: the calibrated labc parameters sit at their bounds (INTC A 3 of 7, AMD C 5 of 7), and synthetic recovery does not identify them (`reports/stage7_increment10.md` §6) |
| V-CAL-4 | Simulated-moment J-statistics and moment fit tables | ☐ | |
| V-CAL-5 | Bootstrap parameter draws available (K ≥ 20) | ☐ | |
| V-CAL-6 | Flow-memory placebo test (time-shifted signs) non-significant | ☐ | `parameter_estimation.md` §5 |
| V-CAL-7 | No silent caps; stability counters zero or reported | ◐ | DR-14. M1 counts generated messages per minute against 5 × the real rate of the time of day and records exceedances, never capping: 0 runaway minutes in the 152 screen runs, largest minute 2.2× (`runs/stage7_inc2/m1_screen.json`). Increment 3: M3 and its variants (excitation by branching) likewise: 0 runaway minutes in 760 screen runs, largest minute 2.8× the real rate (`runs/stage7_inc3/m3_screen.json`); planned cancels beyond the representable horizon are "never" (`m0::after`, M1-9) instead of a wrapped negative time. G7 screen (increment 10): 0 runaway windows in 304 runs (background m3qdrx and the selected configuration, every held-out day), largest window 2.70×, 304 / 304 feeds clean (`runs/stage7_inc10/g7_screen.json`) |

## V-BENCH: benchmark and experiments (G5, G9)

| # | Item | Status | Evidence |
|---|---|---|---|
| V-BENCH-1 | Every metric has a definition, motivation, data, estimation, simulation, comparison, acceptance and limitations | ✓ | `benchmark_metrics.md` (shared conventions + rows) |
| V-BENCH-2 | R2R bands computed on held-out days | ◐ | Development bands (Stage 7 increment 1): 12 metrics × 4 development stocks × 2 eras on the 20 sample days (`runs/stage7_inc1/m0_screen.json`); increment 2: 13 metrics (M-OF-01s added, not discriminating at 5-min resolution, to be redesigned) on 19 days (the early-close 28 Nov 2025 excluded) (`runs/stage7_inc2/m1_screen.json`). One regime class per era (too few days for volatility terciles); confirmation bands need acquired days (G4) |
| V-BENCH-3 | Family feasibility check (minimum achievable adjusted p < α) | ☐ | `statistical_fidelity.md` §5 |
| V-BENCH-4 | Pre-registration frozen (SHA-256) before confirmation runs | ☐ | `reproducibility_protocol.md` §5 |
| V-BENCH-5 | Tier A metrics: pass / fail with power stated | ☐ | |
| V-BENCH-6 | Validated envelope published | ☐ | |
| V-BENCH-7 | Baselines compared through the same engine and metrics | ◐ | EXP-11. Development: M0 and M1 through the same engine, observer, metrics and bands, plus a held-out likelihood comparison on common event sets (`runs/stage7_inc2/m1_screen.json`); external baselines (EXP-11) open; increment 3: M3, M3q, M3qd, M3qr, M3qdr beside M0 and M1, and the held-out ladder M2 − M1, M3 − M2, M2q − M2, M2qd − M2q (`runs/stage7_inc3/m3_screen.json`) |
| V-BENCH-8 | Ablation results update the decision register | ◐ | EXP-12. Development ablations of Stage 7 increment 3 (in sample, `runs/stage7_inc3/m2_ablation.json`, `m2q_ablation.json`) decided which M2 components to build and screen; the decisions with their evidence are in `order_flow_models.md` §5.2 (table) and `reports/stage7_increment3.md` §2; the confirmatory ablations (EXP-12) are open |

## V-API: strategy interface (G8)

| # | Item | Status | Evidence |
|---|---|---|---|
| V-API-1 | API implemented per `strategy_interface.md` | ◐ | Python bindings (`reports/stage6_increment3.md`): `Simulation`, `Context`, `BookView`, messages and reports; Rust and Python twins bitwise identical (P-1); views equal the publisher's after every packet (P-2). Stage 8 increment 1: `ctx.position`, `ctx.orders`, `ctx.order`, `ctx.risk`, order tags, fees and risk limits per strategy, local risk rejects (`reports/stage8_increment1.md`) |
| V-API-2 | Leak tests T-19 + canaries pass | ☑ | **Stage 8 increment 2** (`reports/stage8_increment2.md`). Probed Rust and Python strategies (MBO, MBP-5, L1) record every input. These are identical when hidden canaries and a listening participant are added, and identical up to id renaming when another participant's hidden orders consume engine ids. Canary sizes never reach a strategy, and nothing from after t* changes anything before it (`crates/mscl-kernel/tests/firewall.rs`, `python/tests/test_firewall.py` PF-1…PF-4). Two leaks were found and fixed: the report `seq` was the engine's global sequence; order ids came from one shared counter (now public ids, AS-37). Mutation checks: undoing either fix fails the audit. Open: O-1, `feed_seq` counts MBO batches at every subscription level (subscription-level, not engine-only) |
| V-API-3 | Race tests T-17 pass; accounting identity T-18 | ◐ | T-17 races pass in the engine and kernel (Stage 6). **T-18 (Stage 8 increment 1):** for four ChaosAgents trading 60 s against Poisson noise with fees, every booked fill is an engine fill of that agent, every engine fill older than 1 s is booked, fees follow the schedule by liquidity flag, and C + q·P = realised − fees + unrealised holds exactly in integers (`crates/mscl-kernel/tests/account.rs`); the same identity from Python (PA-1). T-17 through the Python path: P-7 |
| V-API-4 | Reference strategies run in M2 / M3; RL adapter enforces split-aware resets | ✓ | **Stage 8 increment 4:** seven reference strategies run end to end in M2 and M3 (with the Stage 7 agents), account audit passes; 42/42 smoke scenarios pass (`reports/stage8_increment4.md`). **Stage 8 increment 5:** `mscl_v2.rl.MSCLEnv` refuses splits that share dates or test dates not later than train / tune, refuses test resets until `begin("test")` and train / tune resets after it, phases only move forward; random-policy episodes run end to end on synthetic flow and closed loop on a real day (RL-1…RL-7, `reports/stage8_increment5.md`) |

## V-EXEC: execution credibility (G8, G9)

| # | Item | Status | Evidence |
|---|---|---|---|
| V-EXEC-1 | Exact-queue replay tool validated (strict / exact / upper) | ◐ | `analysis/hypothetical_fill_probe.py`, EV-06 (4 stock-days). **Stage 8 increment 6:** generalised in `crates/mscl-tools/src/bin/exp5.rs` (strict / exact / upper, naive rules, MBP n = 1–3, FIFO queue ahead) and run on all 76 development stock-days, with the simulation counterpart proved equal to a fresh closed-loop run (`tests/fork.rs`); complete on 76 of 76 stock-days |
| V-EXEC-2 | EXP-5 E-2 / E-3 cells pass in normal regimes | ◐ | **Stage 8 increment 6** (development data, all days treated as normal): M-EX-01 any 1129 / 2680; M-EX-01 full 1002 / 2680; M-EX-02 187 / 670; M-EX-03 66 / 468; M-EX-04 330 / 620; M-EX-05 310 / 2512 fine cells × horizons pass the ≥ 90 %-of-days rule; G8's EXP-5 condition not met as written; the G8 decision is the user's (`reports/stage8_increment6.md` §4, `runs/stage8_inc6/failing_cells.csv`). G8 kept open (9 Dec). **Increment 7:** the under-fill of join orders is diagnosed, not fixed: simulated queues are not traded down to their end (EV-25 from the order's side); it is not an artifact of the replay or of the warm start (`reports/stage8_increment7.md`) |
| V-EXEC-3 | Large-order cost ranges reported (M2 / M3 / ×2) | ☐ | |
| V-EXEC-4 | E-7 shadow comparison done for each strategy before a deployment claim | ☐ | per strategy |

## V-STRESS: stress and robustness (G10)

| # | Item | Status | Evidence |
|---|---|---|---|
| V-STRESS-1 | Stress indicators computed on real data; regime sets built | ☐ | |
| V-STRESS-2 | Each scenario labelled Grounded / Sensitivity after EXP-8 | ☐ | |
| V-STRESS-3 | Robustness reports for the reference strategies | ☐ | |

## V-REPRO: reproducibility

| # | Item | Status | Evidence |
|---|---|---|---|
| V-REPRO-1 | `mscl_v2` under git with CI | ◐ | Under git (first commit `0cf7064`, 1 Dec 2026); CI open |
| V-REPRO-2 | Locked environments (uv.lock, Cargo.lock, rust-toolchain) | ✓ | `rust-toolchain.toml` (1.100.1), `Cargo.lock`, `python/requirements-dev.lock` (pip freeze of `.venv`; uv is not installed) |
| V-REPRO-6 | Counter-based RNG reproducible outside the simulator; common random numbers hold | ✓ | Philox4x64-10 words identical to NumPy (`python/tests/rng_crosscheck.py`); K-3 background draws unchanged by strategies |
| V-REPRO-3 | Run manifests for every result | ◐ | `manifest.json` with config hash, code (commit, dirty, source hash), environment, outputs with SHA-256, written by `Simulation(out_dir=...)` and `mscl-sim --out`; `mscl-log check / verify` (`reports/stage6_increment4.md`). Experiment drivers (Stage 9) must write one for every result |
| V-REPRO-4 | Data manifest with hashes | ◐ | Nasdaq ITCH: `ingest.json` per day (raw file SHA-256, message counts, output tables with SHA-256, code identity); replay runs record the table's SHA-256 in the run configuration. IEX / CHI-X rebuilds still without manifests |
| V-REPRO-5 | Analysis probes reproducible from commands in `analysis/empirical_evidence.md` | ✓ | |

## V-GOV: governance

| # | Item | Status | Evidence |
|---|---|---|---|
| V-GOV-1 | Assumption register complete and current | ✓ (design stage) | `assumptions_and_limitations.md` |
| V-GOV-2 | Decision register current | ✓ (design stage) | `simulator_architecture.md` §2 |
| V-GOV-3 | No component tuned to improve a strategy outcome (S-04): review at each release | ☐ | release notes |
| V-GOV-4 | Every strategy report carries the limitations statement | ☐ | `strategy_testing.md` §7 |
