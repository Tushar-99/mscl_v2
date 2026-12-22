# Implementation roadmap

This is the staged plan of brief §13. It follows the design principle: **realistic book first, credible execution
second, strategy testing third.** Each stage has deliverables, dependencies, a validation gate (G-n) and an effort
estimate. Effort is in person-weeks (pw) for one researcher-engineer, as an order-of-magnitude planning figure, not
a commitment.

**Status as of 3 Dec 2026.**
* Stages 1–5 are delivered as documents in this folder, supported by small exploratory probes (`analysis/`).
* Stage 6 increments 1–5 (engine, kernel, market data, Python bindings, logs, ITCH pipeline and replay) are delivered
  in `crates/`, `python/` and `reports/stage6_increment*.md`.
* Stage 7 increment 1 (flow observer, first benchmark metrics with real-to-real bands, M0 baseline end to end) is
  delivered in `crates/mscl-flow`, `python/mscl_v2/{bench,calib,exp}` and `reports/stage7_increment1.md`.
* Stage 7 increment 2 (M1: queue-reactive arrivals with seasonality, cancellation C2, replace marks, hidden adds;
  recovery through the engine; held-out likelihood against M0; screen) is delivered in `crates/mscl-flow/src/m1.rs`,
  `python/mscl_v2/{calib/m1.py,exp/m1_*.py}` and `reports/stage7_increment2.md`.
* Stage 7 increment 3 (M2: stratified cancellation hazard with covariates and shrinkage, replace marks by location; M3:
  Hawkes excitation with SQUAREM; ablations, held-out ladder, recovery, screen of five M3 variants) is delivered in
  `crates/mscl-flow/src/{observe,m1}.rs`, `python/mscl_v2/{calib/hawkes.py,calib/m1.py,exp/m2_ablation.py,
  exp/m3_recovery.py}` and `reports/stage7_increment3.md`.

## Stage overview

```
S1 survey+audit ─► S2 mechanics ─► S3 model selection ─► S4 data/calibration design ─► S5 benchmark
                                                                                          │ G5
     ┌────────────────────────────────────────────────────────────────────────────────────┘
     ▼
S6 engine + core LOB ─► S7 background flow ─► S8 strategy API ─► S9 calibration + OOS validation ─► S10 stress + robustness
       G6                    G7                     G8                         G9                         G10
```

| Stage | Deliverables | Depends on | Gate | Effort | Status |
|---|---|---|---|---|---|
| **S1** Literature survey and audit | `literature_survey.md`, `literature_matrix.csv`, `key_references.bib`, `existing_mscl_lob_audit.md`, `existing_simulator_comparison.md`, `analysis/empirical_evidence.md` | — | **G1:** every DR-xx traces to literature, EV or AS; audit findings mapped to responses | 3 | ✓ Delivered |
| **S2** Exchange and LOB mechanics | `lob_mechanics.md`, `matching_engine_specification.md`; [UNV] items resolved; EV-07 diagnosis (ELO vs reserve vs artefact) | S1 | **G2:** all [UNV] items for the simulated dates resolved or registered as AS; conformance vectors T-1…T-19 written as data files | 2 (+1 for EV-07) | ◐ Specs delivered; [UNV] checks and EV-07 diagnosis open |
| **S3** Order-flow, queue and execution model selection | `order_flow_models.md`, `queue_dynamics_and_execution.md`, `price_formation.md`, `background_agents.md`, `mathematical_models.md`; selection screens on development data | S1, S2 | **G3:** candidate ladder M0–M6 specified; selection criteria frozen (`order_flow_models.md` §8); development-data screens run after S6–S7 code exists | 2 (design) | ✓ Design delivered; screens need S6–S7 |
| **S4** Data sources and calibration design | `data_requirements.md`, `dataset_comparison.md`, `calibration_methodology.md`, `parameter_estimation.md`, `assumptions_and_limitations.md` | S1–S3 | **G4: data decision by the user** (acquire Databento / LOBSTER / CME, or stay development-grade); converter task T-D1 specified | 1 + procurement | ✓ Design delivered; **acquisition decision open** |
| **S5** Benchmark and validation framework | `benchmark_design.md`, `benchmark_metrics.md`, `experimental_protocol.md`, `execution_validation.md`, `statistical_fidelity.md`, `stress_testing.md`, `strategy_testing.md`, `ablation_and_sensitivity.md`, `reproducibility_protocol.md`, `validation_checklist.md` | S1–S4 | **G5:** each metric has a definition, data, estimator, test and rule; family feasibility (`statistical_fidelity.md` §5) checked for the planned confirmation sizes | 2 | ✓ Delivered |
| **S6** Matching engine and core LOB | Rust crates `mscl-core`, `-book`, `-engine`, `-profile`, `-kernel`, `-md`, `-replay`, `-io`, `-py`; Python reference engine; data pipeline steps 1–5 (incl. T-D1) | G2, G5 | **G6 = EXP-1 pass:** T-1…T-19; fuzzing; differential tests; replay conformance RC-1 / RC-2 on all 23 ITCH days; EXP-13 engine-only throughput ≥ 1 M msg/s/core | 8–10 | ◐ **Increments 1–5 done (1–2 Dec):** core, profile, book, engine, tools, Python reference (`reports/stage6_increment1.md`); kernel and market-data publisher (`reports/stage6_increment2.md`); Python bindings (`reports/stage6_increment3.md`); event logs and run manifests (`reports/stage6_increment4.md`); ITCH pipeline T-D1, replay M1 / M2 with warm start, LOBSTER export (`reports/stage6_increment5.md`). G6 items met except T-18 / T-19 (Stage 8) and differential 10⁷. Open: IEX / CHI-X converters, JSONL conformance vectors, MR-1 |
| **S7** Background flow and participants | `mscl-flow` (M0–M4 generators, cancel C1 / C2, hidden, L-B, L-C); `calib/` estimators; EXP-2a synthetic recovery; development screens of EXP-2 / 3 | G6, S3, S4 | **G7:** EXP-2a coverage ≥ 0.8; no runaways; M-BS / M-OF Tier A pass on development data for the selected model (development-grade) | 8–12 | ✓ **G7 closed (increment 10, 9 Dec) as passed with documented failures (user decision); not met as written.** No runaways; selected configuration Tier A 38 / 64 (background alone 51 / 64); EXP-2a background point estimates within 1.3 % per group but bootstrap coverage < 0.8 in 4 of 7 interval groups on INTC A and 4 of 5 on AMD C; agent parameters not identified. Details and failures: `reports/stage7_increment10.md`. **Increment 1 done (2 Dec):** flow observer (one implementation for real and simulated streams), flow tables for all 491 symbol-days, 12 metrics with R2R bands, M0 generator and estimator, M0 recovery and development screen (`reports/stage7_increment1.md`). Plan of increments below |
| **S8** Strategy API and execution reporting | `mscl-py` Context, Python API, reference strategies, Gymnasium adapter, accounting, risk checks; exact-replay hypothetical-order tool generalised; EXP-5 on development data | G6, G7 | **G8:** T-16…T-19 pass; EXP-5 Tier A on development data; reference strategies run end to end in M2 / M3 | 4–6 | ◐ **Increment 1 done (9 Dec):** accounts, order state and pre-trade risk checks in the kernel; T-18 (`reports/stage8_increment1.md`). **Increment 2 done (9 Dec):** information firewall; T-19 audit, canaries, T-16 through Python; leaks in report `seq` and order ids fixed (`reports/stage8_increment2.md`). **Increment 3 done (9 Dec):** calibrated backgrounds and agents from Python, warm start, twin of `flow-sim` (`reports/stage8_increment3.md`). **Increment 4 done (9 Dec):** seven reference strategies, six smoke scenarios (42/42 pass), execution metrics, accounting series, end-to-end runs in M2 / M3 (`reports/stage8_increment4.md`). **Increment 5 done (9 Dec):** Gymnasium adapter with split-aware resets (C-01), RL-1…RL-7 (`reports/stage8_increment5.md`). **Increment 6 (9 Dec):** EXP-5 on all 76 development stock-days (fork driver `exp5`, 7.5 M simulated runs + 1.8 M background-alone; n65 array 180999): 76 / 76 stock-days (background-alone arm 76 / 76); 3024 of 9630 fine cells × horizons pass M-EX-01…05 (2102 of 6161 for 1 lot and median ADD); G8's EXP-5 condition not met as written; the G8 decision is the user's (`reports/stage8_increment6.md`). **G8 kept open (user decision, 9 Dec).** **Increment 7 (10 Dec):** under-fill diagnosed without tuning: simulated queues are not traded down to their end (a real queue ahead ends in a trade twice as often; with the order in the simulated book, moves toward it halve, and without it the simulated price is symmetric); EV-25 seen from the order's side; M6 does not close the gap; no model changed (`reports/stage8_increment7.md`). Plan of increments below |
| **S9** Empirical calibration and independent validation | Acquired data ingested; S1–S7 calibration on the calibration block; pre-registration; frozen confirmation runs of EXP-2…7, 11, 12 | G7, G8, **G4 data** | **G9:** pre-registered confirmation; validated envelope published; failures documented; decision register updated | 6–10 (+ compute) | Not started; blocked by G4 |
| **S10** Stress testing and robustness | Regime sets, ST-01…ST-15, EXP-8, EXP-9, EXP-10; strategy-report generator; first external strategy onboarded; E-7 shadow protocol ready | G9 | **G10:** grounded scenarios validated (EXP-8); robustness reports for reference strategies; E-7 run for at least one real strategy before any deployment claim | 4–6 | Not started |

Total to G10: about 40–55 pw, plus data procurement and compute (`computational_requirements.md`).

## Stage 7 increments

Each increment ends with its tests, a report (`reports/stage7_increment<n>.md`) and a commit on the user's approval.

| Increment | Content | Validation |
|---|---|---|
| 1 | Flow observer (`mscl-flow::observe`): event, order-lifetime and grid tables from public events, identical for real and simulated streams; `flow-extract`, `flow-sim`; first metrics (Tier A M-BS-01…04, 10, M-OF-05, 07, 11; Tier B M-OF-01, 03, 04, 06) and R2R bands; M0 generator, estimator, recovery and development screen | O-1…O-3, M0-1…M0-4, PF-1…PF-5; M0 recovery (EXP-2a in miniature); M0 screen against R2R bands |
| 2 | M1: seasonality s_e, queue-reactive baselines μ_e(x) on state cells (occupation-time MLE), cancellation C2 (planned lifetimes, fleeting and patient mixture, reactive hazard), hidden adds (HADD) with AS-09 lifetimes, unconditional marks with replace pairs; thinning sampler with stability counters. **Done** (`reports/stage7_increment2.md`); as built: exact time change instead of thinning (intensities are piecewise constant until M3), non-parametric planned hazard, pooled rates without day effects, stock-era spread bins (`order_flow_models.md` §5.1) | Recovery of μ, s, C2 through the engine; held-out likelihood M1 vs M0; screen |
| 3 | M2–M4: state-dependent marks (eq. 7), Hawkes excitation on the fixed decay grid with branching EM, flow memory M_t (θ_e) with the placebo test; ρ(Γ) check, runaway monitor. **As built** (`reports/stage7_increment3.md`, `order_flow_models.md` §5.2–5.3): the marks were tested and dropped (no closed-loop gain); M2 became the stratified proportional cancellation hazard at the best (brought forward from increment 4's C1/C2 work, because the queue drift of increment 2 came from it); M3 = M2 + excitation on a grid reaching 10 µs (EM accelerated by SQUAREM); then, from the screen's diagnosis, Gamma shrinkage of the stratified hazards, the distance behind the best as a covariate of the away hazard, replace marks by location and the own queue size at the best (M3qdr, the candidate carried forward; M3 the fallback). Out of sample Tier A failures 22 → 15–16 of 64 against M1. M4 deferred to increment 4 with the impact and sign metrics that can judge it. **Done** | Recovery; held-out likelihood ladder; time-rescaling GOF; screen |
| 4 | Closed-loop calibration: S2 diagnostics, S3 indirect inference of scale parameters, hidden flow by simulated moments (eq. 9); C1 vs C2 by queue-advance curves (EXP-5 preview) | Correction sizes (≤ 1.5×), J-statistics |
| 5 | EXP-2a in full (20 datasets × 2 regimes, S1–S6 with bootstrap); development screens EXP-2 / 3 for M0–M4; model selection (`order_flow_models.md` §8) → G7 | G7 |
| 6 | L-B metaorders and L-C market makers, only if the screen shows sign-memory or withdrawal failures (Experiment 12 rule) | EXP-12 screen |

## Stage 8 increments

Each increment ends with its tests, a report (`reports/stage8_increment<n>.md`) and a commit on the user's approval.

| Increment | Content | Validation |
|---|---|---|
| 1 | Accounts in the kernel (`mscl_kernel::account`): own-order state from actions and delivered reports, position, cash, fees by liquidity flag (no default schedule), FIFO realised P&L; pre-trade risk checks (§7) with local `RiskReject` reports; Python `ctx.position`, `ctx.orders`, `ctx.risk`, order tags; `Simulation.account / fills / orders / audit_account`. **Done** (`reports/stage8_increment1.md`) | T-18; A-1…A-5; PA-1…PA-5 |
| 2 | Information firewall: T-19 perturbation audit (actions identical when engine-only information is perturbed), leak canaries (planted hidden sizes), T-16 equivalence of strategy and background orders re-checked through the Python path. **Done** (`reports/stage8_increment2.md`): two leaks fixed (per-session report `seq`; public order ids, AS-37) | T-16, T-19, canaries; PF-1…PF-5 |
| 3 | M2 / M3 from Python: `Simulation.add_flow_background` (M0…M3qdrx of Stage 7) and `add_background_agents` (labc), warm start from the real book; equality with `flow-sim` when no strategy is attached. **Done** (`reports/stage8_increment3.md`): `mscl_v2.scenario.closed_loop / replay`; identical hashes for M0–M3 and M3 + agents | Twin test against `flow-sim` (same hash / same flow tables); CL-1…CL-6 |
| 4 | Reference strategies (`strategy_testing.md` §3: TWAP, VWAP, POV, passive-then-aggressive, Almgren–Chriss schedule, Avellaneda–Stoikov market maker, imbalance taker); mechanics smoke scenarios (§1 step 2); run record (actions, reports, accounting series) in Arrow; execution metrics (§4.1: IS, slippage, markouts, effective spread, fill probability) | Smoke list passes for every reference strategy; end-to-end runs in M2 and M3. **Done** (`reports/stage8_increment4.md`) |
| 5 | Gymnasium adapter (`strategy_interface.md` §9) with split-aware resets (test split refused while training). **Done** (`reports/stage8_increment5.md`) | Reset-split tests; a random-policy episode end to end; RL-1…RL-7 |
| 6 | EXP-5 on development data (`execution_validation.md` §2–5): hypothetical-order exact-queue replay against simulation, stratified sub-design on n65; marketable-order curves (E-4). **Run** (`reports/stage8_increment6.md`): fork driver `exp5`, equal to a fresh closed-loop run (`tests/fork.rs`) | E-2 / E-3 / E-4 cell tables → G8 |
| 7 | Under-fill diagnosis (G8 kept open): split each simulated and real join-order fill into queue used up, fill after that, and price movement (EXP-5 raw outputs, no new runs); then attribute how the queue ahead is removed (cancels, executions, sweeps) in both streams. No fill-specific parameters; any model change goes through the Stage 7 held-out screen. **Run** (`reports/stage8_increment7.md`): decomposition, attribution rerun (76 stock-days, both arms), replay fill types, no-order control, M6 mechanism check | Decomposition tables real vs sim; a named mechanism, or a documented null |
| 8 | Option (a) of increment 7, chosen by the user (10 Dec): background market orders that depend on the queue they meet. EV-26 on all 80 stock-days; model M7 (`M1Params.mkt_take`: sizes by the queue hit, "take what is left"; the M6 rate half tested and dropped); Stage 7 held-out screen (Experiment 15: the selected configurations with M7, labc recalibrated); EXP-5 rerun on the resulting selection under the unchanged G8 rule. **In progress** (`reports/stage8_increment8.md`) | M1-17, PM7-1/2; held-out J per stock-era (Stage 7 rule); EXP-5 → G8 |

## Open tasks referenced in the documents

| Task | Content | Stage |
|---|---|---|
| T-D1 | **Done for Nasdaq ITCH (increment 5); IEX / CHI-X open.** Extend the ITCH / IEX converters (copies in `mscl_v2`, BRACE untouched): keep `U` linkage, `C` execution price and printable flag, `F` MPID, parse NOII (`I`), LULD collar (`J`), MWCB; emit Arrow event tables | S6 |
| T-M1 | Resolve [UNV] mechanics for the simulated dates: $0.005 increment compliance status (exemptive orders Oct 2025, Jun 2026), round-lot tiers effective date, reserve-refresh semantics, LULD doubling windows, STP variants, fee schedules | S2 |
| T-M2 | EV-07 diagnosis: classify non-FIFO executions (ELO? reserve refresh? converter artefact?) on all large-tick sample days | S2 |
| T-M3 | Classify hidden-only executions at the displayed touch price (EV-13) on raw ITCH: locking non-displayed orders, aggressor side, timing against away-market quotes | S7 |
| T-E1 | Re-measure EV-01…EV-09 on all development days with day-clustered CIs | S3 / S7 |
| T-E2 | CHI-X broker-level splitting vs herding analysis (L-B / L-C evidence) | S7 |
| T-L1 | Bibliographic spot-check of unverified bib entries (V-LIT) | before publication |

## Risks and mitigations

| Risk | Stage | Mitigation |
|---|---|---|
| No funding or licence for contiguous MBO data | S9 | Stay development-grade, and state it. Use IEX DEEP+ only for engine and robustness (not calibration). Seek LOBSTER through the institution |
| Rust skills or time | S6 | Fallback: Python reference engine + numba sampler (`software_architecture.md` §1) |
| M4 fails small-tick fidelity | S7 | Price-level-relative fallback (`order_flow_models.md` §6). Report the large-tick-only envelope |
| Single-venue price fidelity fails for US equities | S9 | DR-22 covariate (labelled); CME closed-book profile to separate model error from fragmentation |
| Calibration-through-engine corrections are large | S7 / S9 | Treat as model-structure warnings (DR-14); revisit the state definition |
| Compute for EXP-5 (≈10¹⁰ events per stock-day at full design) | S8 / S9 | Stratified sub-design (`execution_validation.md` §2); n65 arrays |
| Scope creep (multi-venue, portfolio) | all | Brief §1 scope; DR-22 is the only cross-venue element, and it is optional |

## Decision points for the user

1. **G4 data acquisition:** which source and budget (`dataset_comparison.md` §4).
2. **Language:** Rust core (recommended) or the Python + numba fallback.
3. **Closed-book validation profile** (CME): yes or no.
4. **First external strategy** to onboard in S10, and availability of its live or paper logs for E-7.
