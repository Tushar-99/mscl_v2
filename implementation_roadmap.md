# Implementation roadmap

This is the staged plan of brief §13. It follows the design principle: **realistic book first, credible execution
second, strategy testing third.** Each stage has deliverables, dependencies, a validation gate (G-n) and an effort
estimate. Effort is in person-weeks (pw) for one researcher-engineer, as an order-of-magnitude planning figure, not
a commitment.

**Status as of 1 Dec 2026.**
* Stages 1–5 are delivered as documents in this folder, supported by small exploratory probes (`analysis/`).
* Stage 6 increment 1 (Rust matching engine and core LOB, verified on 530 real stock-days) is delivered in
  `crates/`, `python/` and `reports/stage6_increment1.md`.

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
| **S7** Background flow and participants | `mscl-flow` (M0–M4 generators, cancel C1 / C2, hidden, L-B, L-C); `calib/` estimators; EXP-2a synthetic recovery; development screens of EXP-2 / 3 | G6, S3, S4 | **G7:** EXP-2a coverage ≥ 0.8; no runaways; M-BS / M-OF Tier A pass on development data for the selected model (development-grade) | 8–12 | Not started |
| **S8** Strategy API and execution reporting | `mscl-py` Context, Python API, reference strategies, Gymnasium adapter, accounting, risk checks; exact-replay hypothetical-order tool generalised; EXP-5 on development data | G6, G7 | **G8:** T-16…T-19 pass; EXP-5 Tier A on development data; reference strategies run end to end in M2 / M3 | 4–6 | Not started |
| **S9** Empirical calibration and independent validation | Acquired data ingested; S1–S7 calibration on the calibration block; pre-registration; frozen confirmation runs of EXP-2…7, 11, 12 | G7, G8, **G4 data** | **G9:** pre-registered confirmation; validated envelope published; failures documented; decision register updated | 6–10 (+ compute) | Not started; blocked by G4 |
| **S10** Stress testing and robustness | Regime sets, ST-01…ST-15, EXP-8, EXP-9, EXP-10; strategy-report generator; first external strategy onboarded; E-7 shadow protocol ready | G9 | **G10:** grounded scenarios validated (EXP-8); robustness reports for reference strategies; E-7 run for at least one real strategy before any deployment claim | 4–6 | Not started |

Total to G10: about 40–55 pw, plus data procurement and compute (`computational_requirements.md`).

## Open tasks referenced in the documents

| Task | Content | Stage |
|---|---|---|
| T-D1 | **Done for Nasdaq ITCH (increment 5); IEX / CHI-X open.** Extend the ITCH / IEX converters (copies in `mscl_v2`, BRACE untouched): keep `U` linkage, `C` execution price and printable flag, `F` MPID, parse NOII (`I`), LULD collar (`J`), MWCB; emit Arrow event tables | S6 |
| T-M1 | Resolve [UNV] mechanics for the simulated dates: $0.005 increment compliance status (exemptive orders Oct 2025, Jun 2026), round-lot tiers effective date, reserve-refresh semantics, LULD doubling windows, STP variants, fee schedules | S2 |
| T-M2 | EV-07 diagnosis: classify non-FIFO executions (ELO? reserve refresh? converter artefact?) on all large-tick sample days | S2 |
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
