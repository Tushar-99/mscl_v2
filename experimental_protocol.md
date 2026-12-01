# Experimental protocol

This is the Stage 5 deliverable for brief §9: the complete validation programme, set up before substantial
implementation.

**Fields.** Every experiment states:
* objective;
* literature motivation;
* data;
* design;
* baselines;
* metrics;
* statistical tests;
* repetitions;
* diagnostic outputs;
* failure conditions;
* interpretation;
* claims supported.

**No speculative hypotheses.** As the brief requires, these are *validation* experiments with pass / fail rules, not
tests of research hypotheses. Each experiment's analysis plan is frozen (SHA-256) before it is run on confirmation
data (`reproducibility_protocol.md`).

**Common elements:**
* **Data blocks:** calibration / tuning / confirmation (`calibration_methodology.md` §2). "Confirmation" means
  untouched days.
* **Designs:** D-W (warm-start windows), D-D (full days), D-S (stress windows) (`benchmark_design.md` §2).
* **Stocks:** at least 2 small-tick and 2 large-tick names. Development set: AMD, MSFT, INTC, NVDA (EV-04).
* **Statistics:** R2R pass rule, day-block bootstrap, Holm within families (`statistical_fidelity.md`).

## Dependency order

```
EXP-1 ─► EXP-2a ─► EXP-2 ─► EXP-3 ─► EXP-4 ─► EXP-5 ─► EXP-6 ─► EXP-7 ─► EXP-8
  │                                                            │
  └────────► EXP-13 (performance, runs alongside)               └─► EXP-12 (ablation) ─► EXP-11 (baselines)
                                                                                 └─► EXP-9 ─► EXP-10
```

* Experiment 1 gates everything.
* Experiments 2–7 gate the strategy experiments (9, 10).
* Experiment 12 selects the configuration that Experiment 11 compares.

---

## EXP-1 Matching-engine correctness

* **Objective.** Show that the engine processes orders, priority, partial executions, cancels, modifications and
  sequencing exactly as specified, and reproduces real books in replay.
* **Literature.** [jericevich2022cointossx; frey2023jaxlob]. The engine is the foundation of every result (SC-3).
* **Data.**
  * Synthetic message streams: property-based tests.
  * All Nasdaq ITCH sample days on hand (23 days × 20 symbols) in replay mode.
  * IEX DEEP+ subsample (for `M` semantics).
* **Design.**
  1. Unit and conformance tests T-1…T-19.
  2. Property-based fuzzing (10⁸ events) for invariants INV-1…INV-10.
  3. Differential testing against the Python reference engine (10⁷ events per profile).
  4. Replay conformance RC-1 (book equality after every real message) and RC-2 (FIFO statistic = EV-07).
* **Baselines.** Python reference engine; converter snapshots.
* **Metrics.** Mismatch counts; invariant violations; message completeness counts; log-hash equality across runs and
  machines.
* **Tests.** Exact equality. No statistics.
* **Repetitions.** Every commit (CI). Full replay conformance per release.
* **Outputs.** Conformance report; mismatch catalogue with root causes.
* **Failure.** Any unexplained mismatch, invariant violation or non-determinism.
* **Interpretation.** Pass = the engine is a faithful implementation of the profile rules. It says nothing about
  order-flow realism.
* **Claims.** "Matching mechanics are exact under profile P" (SC-3).

## EXP-2a Synthetic recovery of the calibration chain

* **Objective.** Show that the estimators recover known parameters, through the engine, with calibrated
  uncertainty.
* **Literature.** [platt2020comparison; gourieroux1993indirect]. `mscl_lob` E0 found poor interval coverage
  (AUD-18).
* **Data.** 40 synthetic days simulated from known ψ (taken from a development fit) for 2 tick regimes.
* **Design.** Run S1–S6 (`calibration_methodology.md` §4) on the synthetic days. Repeat for 20 synthetic datasets.
* **Baselines.** The true ψ.
* **Metrics.** Bias, RMSE, and coverage of 90 % bootstrap intervals per parameter group.
* **Tests.** Coverage binomial test against 0.9.
* **Repetitions.** 20 datasets × 2 regimes.
* **Outputs.** Recovery table; parameters flagged non-identified.
* **Failure.** Coverage < 0.8 for any identified group; |bias| > 2 SE.
* **Interpretation.** Failing groups are treated as unidentified (simulated moments, documented ranges).
* **Claims.** "Reported parameter uncertainty is credible."

## EXP-2 Order-flow fidelity

* **Objective.** Determine whether the simulated order flow matches real order-flow characteristics: arrival rates,
  cancellations, executions, sizes, inter-arrival times, dependencies.
* **Literature.** [huang2015simulating; morariupatrichi2022state; wu2019queue; bacry2015hawkes;
  jericevich2021simulation].
* **Data.** Calibration block (fit); tuning block (selection); confirmation block (frozen evaluation).
* **Design.**
  1. Held-out likelihood and time-rescaling GOF for M0–M4 (`order_flow_models.md` §8).
  2. Closed-loop D-W comparisons for the selected model and its neighbours.
  3. Closed-loop diagnostics (`calibration_methodology.md` §5).
* **Baselines.** M0 (Poisson / CST), M1 (QR), M3 (QR-Hawkes without memory); replay (as R2R source).
* **Metrics.** M-OF-01…12, M-CV-03.
* **Tests.** Paired day-level ΔLL with day-block bootstrap CI; R2R binomial pass tests, Holm within M-OF.
* **Repetitions.** ≥ 32 seeds × 8 parameter draws per window; all confirmation days × 13 start times.
* **Outputs.**
  * Likelihood table;
  * KS-of-rescaled-times plots;
  * per-metric R2R pages;
  * closed-loop occupation and rate diagnostics;
  * the size of the indirect-inference corrections.
* **Failure.**
  * Selected model fails any Tier A M-OF metric.
  * Runaways in > 0.1 % of simulated days.
  * An indirect-inference correction > 1.5× (model-structure warning).
* **Interpretation.** A pass means the background flow is statistically indistinguishable, at the R2R level, on the
  tested statistics. It does not mean the flow is "correct".
* **Claims.** "Order flow reproduces <list> within real day-to-day variability for <stocks, era>."

## EXP-3 Order-book statistical fidelity

* **Objective.** Compare simulated and real spread, depth, queue sizes, imbalance and book shape, including the joint
  distribution and state occupation.
* **Literature.** [bouchaud2002statistical; huang2015simulating; gould2013limit].
* **Data.** Confirmation block.
* **Design.** D-W (horizons 5, 30 min) and D-D. Time-weighted and event-weighted statistics.
* **Baselines.** M0, M1, M3; B-ABIDES; B-MSCL1 (book metrics only, coarse levels mapped to ticks).
* **Metrics.** M-BS-01…10, M-CD-02.
* **Tests.** R2R pass tests; energy-distance R2R for M-BS-05; Holm within M-BS.
* **Repetitions.** As EXP-2.
* **Outputs.** Distribution overlays with bands; state-occupation heat maps; per-regime tables.
* **Failure.** Any Tier A M-BS metric fails in the normal regime; empty-side time beyond the real band (M-BS-10).
* **Interpretation.** Book fidelity is necessary for execution fidelity but not sufficient.
* **Claims.** "Book state reproduces <list> for <regimes>."

## EXP-4 Price-formation fidelity

* **Objective.** Evaluate returns, volatility, microprice, price impact of events, and price movements generated by
  order-book events.
* **Literature.** [cont2014price; gould2016queue; stoikov2018micro; eisler2012price; bouchaud2004fluctuations;
  cont2001empirical].
* **Data.** Confirmation block; BX / PSX matched days, to quantify away-market activity when the Nasdaq book alone
  fails (DR-22).
* **Design.** D-W for short horizons (≤ 1 min); D-D for 1-min and 5-min statistics and drift.
* **Baselines.** M0, M1, M3, M4 ± memory; B-REPLAY (identity); B-ABIDES; B-GEN (short horizons).
* **Metrics.** M-PR-01…10, M-CV-05, M-CD-03.
* **Tests.** R2R pass tests; Holm within M-PR.
* **Repetitions.** As EXP-2.
* **Outputs.**
  * Signature plots, OFI regressions, response functions and microprice surfaces, real vs simulated;
  * a price-change attribution table.
* **Failure.** Any Tier A M-PR metric fails. In particular, systematic under-volatility at ≥ 1 min with correct
  event-level responses is the expected signature of missing away-market moves (AS-12). It triggers the DR-22
  ablation, not tuning.
* **Interpretation.** Separates book-generated price formation, which v2 claims, from cross-venue price discovery,
  which it does not.
* **Claims.** "Prices formed by the simulated book reproduce <list>." Or: "the single-venue book under-produces
  volatility at horizons ≥ X; see DR-22."

## EXP-5 Queue and execution fidelity

* **Objective.** Evaluate fill probabilities, queue position, execution times, partial fills and adverse selection
  against a model-free reference.
* **Literature.** [lo2002econometric; maglaras2022deep; arroyo2024deep; moallemi2017model]; EV-06; hftbacktest's
  queue-model tuning practice [hftbacktest2025].
* **Data.** Confirmation block in replay (M1) for the reference; the same windows in M4.
* **Design** (`execution_validation.md`).
  * Hypothetical non-cancelling orders: Q ∈ {1 lot, 1×, 5× median ADD}; placements: join best, one tick behind,
    inside the spread (small-tick); entry latency 0 / 50 µs / 1 ms.
  * Entry times: a stratified random sample (≥ 3,000 per stock-day), identical in replay and simulation.
  * Real-order survival curves are a secondary comparison only (EV-09).
* **Baselines.**
  * Naive fill rules applied to the *real* data (touch, trade-through) to show the size of avoidable error;
  * MBP probabilistic queue models (power-law, n ∈ {1, 2, 3}) on MBP-aggregated replay;
  * M1 vs M4 cancel variants C1 / C2.
* **Metrics.** M-EX-01…08, M-OF-07, M-CV-04, M-CD-05.
* **Tests.** R2R pass per cell; Holm within M-EX; equivalence (TOST) of fill probabilities per cell with margin =
  R2R q90.
* **Repetitions.** All confirmation stock-days; 32 seeds × 8 draws per entry batch.
* **Outputs.** Fill curves, KM curves, queue-advance curves and markouts with bands, per cell; error maps of the naive
  rules.
* **Failure.** Any Tier A M-EX metric fails in normal regimes for small Q. The cancel-position profile (M-OF-07)
  fails.
* **Interpretation.**
  * Pass = small-order passive execution is credible.
  * Large-order execution is credible only jointly with EXP-6 (impact), because replay cannot react.
* **Claims.** "Simulated fills for orders ≤ Q_max reproduce exact-queue replay within day-to-day variability in
  <cells>." This answers the brief's question 5 for small orders.

## EXP-6 Liquidity and market impact

* **Objective.** Evaluate liquidity consumption, replenishment, resiliency and execution impact.
* **Literature.** [large2007measuring; obizhaeva2013optimal; toth2011anomalous; bacry2015market; leclere2026exact;
  noble2026bridging].
* **Data.** Confirmation block (large-sweep event studies, response functions); synthetic metaorders in M3 / M4.
* **Design.**
  1. Large-sweep event studies, real vs simulated (identifiable).
  2. Single-child CRN impact vs real response functions for the same sizes (identifiable).
  3. Synthetic metaorders at η ∈ {1, 5, 10 %}, durations 5–60 min, market and passive-with-deadline children, CRN
     pairs (diagnostic).
  4. Channel attribution (mechanical / state-reactive / memory) by switching channels off (with EXP-12).
* **Baselines.** M2 replay + injection (mechanical-only lower bound); M1 / M3 (no memory); `mscl_lob` final-layer
  oracle executor (diagnostic comparison only, aggregate book).
* **Metrics.** M-LQ-01…08, M-PR-07, M-EX-06; diagnostics M-DG-03.
* **Tests.** R2R pass for identifiable metrics; descriptive CIs for metaorder diagnostics (Tier C, no pass rule).
* **Repetitions.** ≥ 64 CRN pairs per (stock-day, size, schedule).
* **Outputs.** Event-study plots; impact paths I(t) with CIs; attribution table; δ, Y and decay ratio with literature
  ranges.
* **Failure.** Tier A M-LQ-03 or M-LQ-08 fails. A metaorder diagnostic far outside the literature ranges is
  *reported as a limitation*, not tuned away (`price_formation.md` §5).
* **Interpretation.** Impact is emergent (DR-08). A pass on identifiable metrics means short-horizon reactions are
  realistic. Metaorder laws remain externally anchored diagnostics.
* **Claims.** "The market reacts to injected orders like it reacts to observed orders of the same size." Plus
  descriptive metaorder results with caveats.

## EXP-7 Conditional and temporal fidelity

* **Objective.** Evaluate dependencies, event clustering, intraday patterns, long memory and conditional behaviour.
* **Literature.** [lillo2004long; toth2015why; hardiman2013critical; wyart2008relation; chevyrev2022signature].
* **Data.** Confirmation block, D-D (full days) and D-W.
* **Design.** Full-day M3 runs; conditional cells per `benchmark_design.md` §4.
* **Baselines.** M3 vs M4 vs M5 (metaorder layer); replay.
* **Metrics.** M-TM-01…07, M-CV-01, 02, 06, M-CD-01, 04, M-OF-08, 09.
* **Tests.** R2R pass tests; per-cell pass rates; Holm within families.
* **Repetitions.** ≥ 8 seeds × 8 draws per day.
* **Outputs.** ACF plots with levels and lag counts; intraday profiles; conditional pass-rate maps.
* **Failure.** M-TM-01 fails. Conditional Tier A cells fail in normal regimes.
* **Interpretation.** Identifies the regimes and time scales where the simulator is valid. This defines the
  envelope.
* **Claims.** "Valid in <cells>; not in <cells>."

## EXP-8 Stress-scenario fidelity

* **Objective.** Determine whether the simulator reproduces empirically defensible abnormal order-book conditions.
* **Literature.** [kirilenko2017flash; paddrik2012agent; luld2012plan; aquilina2022quantifying].
* **Data.**
  * Real stress windows (D-S): the top 1 % of 1-s volatility, depth withdrawal, imbalance and sweep indicators on
    confirmation days;
  * stress days (top-decile daily volatility);
  * LULD / halt events present in the data.
* **Design.**
  1. Regime parameter sets from window-level re-estimates (`calibration_methodology.md` §9) → M4 from each real
     stress-window start.
  2. Scenario generators of `stress_testing.md` (ST-01…ST-14), compared with the matched real episodes.
* **Baselines.** The normal-regime parameter set (does the generic model reproduce stress by itself?); replay.
* **Metrics.** M-CD-04 (stress cells), M-LQ-01…03, M-BS-01/02/10, M-PR-01/03; scenario-specific statistics
  (`stress_testing.md` §4).
* **Tests.** R2R within stress windows (pooled across days; bands from stress-window pairs).
* **Repetitions.** All stress windows; 32 seeds × 8 draws.
* **Outputs.** Scenario cards (real vs simulated paths); pass / fail per scenario.
* **Failure.** A scenario that cannot be matched to real episodes is marked "uncalibrated stress" and may be used only
  as a labelled sensitivity test.
* **Interpretation.** Separates *empirically grounded* stress from *hypothetical* stress.
* **Claims.** "Scenario ST-x reproduces the real episodes of type x within R2R."

## EXP-9 Strategy interaction

* **Objective.** Run representative strategies and evaluate whether the execution outcomes are realistic.
* **Literature.** [almgren2001optimal; obizhaeva2013optimal; avellaneda2008high; gueant2013dealing;
  perold1988implementation].
* **Data.** Confirmation block (simulated); replay references for small-order components.
* **Design.**
  * Reference strategies, all through the strategy API (`strategy_testing.md` §3): TWAP, VWAP, POV, passive-then-
    aggressive execution, a market maker (AS-type), an imbalance taker, and an RL execution agent trained on
    calibration-block simulations.
  * Each runs in M3 and M2 (replay + injection), and their small-order components are compared with M1 replay.
* **Baselines.** The same strategies in M2 (non-reactive lower bound), with naive fill rules (to quantify the error
  they would introduce), and in B-ABIDES.
* **Metrics.**
  * Strategy metrics: IS, fill rates, markouts, inventory paths, P&L decomposition (`strategy_testing.md` §4);
  * execution metrics M-EX-*;
  * rejection and race rates.
* **Tests.** Paired differences M3 vs M2 vs naive per strategy (day-block bootstrap CIs); consistency of small-order
  fills with replay (R2R).
* **Repetitions.** All confirmation days × 32 seeds × 8 draws.
* **Outputs.** Per-strategy reports with validated-envelope flags.
* **Failure.** A strategy's fills inconsistent with replay for components where replay is valid. Any accounting
  identity violation (T-18).
* **Interpretation.** The size of the M3 − M2 gap is the reaction-driven cost that replay backtests miss. The naive-
  rule gap is the error of common backtest shortcuts.
* **Claims.** "Strategy outcomes under the simulator differ from replay / naive backtests by X ± Y, and their
  small-order components are consistent with exact replay."

## EXP-10 Strategy robustness

* **Objective.** Evaluate how strategy outcomes change across instruments, periods, volatility / liquidity / spread
  regimes, queue conditions, latency, fees, seeds and parameter draws.
* **Literature.** Brief §6D; [platt2020comparison].
* **Data.** All stocks; two eras; regime parameter sets.
* **Design.**
  * A factorial or Latin-hypercube grid (`strategy_testing.md` §5) over: stock × era × regime set × latency profile
    × fee schedule × parameter draw × seed.
  * Variance decomposition of the outcome.
  * Failure-region search: the conditions where IS or P&L crosses user thresholds.
* **Baselines.** The strategy's nominal configuration.
* **Metrics.** Strategy metrics; sensitivity indices (Sobol first-order and total on the grid factors).
* **Tests.** Bootstrap CIs on indices; failure-region boundaries with CIs.
* **Repetitions.** ≥ 2,000 grid points × 4 seeds (budget in `computational_requirements.md`).
* **Outputs.** Robustness report: sensitivity bars, failure maps, the variance share explained by parameter
  uncertainty (should be small for a stable conclusion).
* **Failure.** Conclusions that reverse across parameter draws are flagged "not robust to calibration uncertainty".
* **Interpretation.** Identifies the conditions under which a strategy becomes unreliable (brief §6D).
* **Claims.** "Strategy S is robust to <factors>; fails under <conditions>."

## EXP-11 Baseline simulator comparison

* **Objective.** A fair comparison of MSCL v2 with established simulators and modelling approaches (SC-16).
* **Literature.** `existing_simulator_comparison.md` §5.
* **Data.** Same confirmation block and stocks for all.
* **Design.** Every baseline produces event streams that go through **v2's engine and benchmark**:
  * B-REPLAY;
  * B-POI;
  * B-QR;
  * B-HAWKES;
  * B-ABIDES (its exchange log replayed as MBO);
  * B-GEN (LOBS5 / TRADES, short horizons);
  * B-MSCL1 (aggregate metrics only).
  Same budget for tuning where a baseline is trained. `n.i.` where a baseline cannot express a metric.
* **Metrics.** The full scorecard; summary index (mean ρ over Tier A + B, reported beside the families); execution
  and impact metrics; cost (ms / event).
* **Tests.** Paired per-day differences in pass rates and ρ, with day-block bootstrap CIs; Holm across baselines.
* **Repetitions.** As EXP-2…7.
* **Outputs.** Comparison table with uncertainty; per-family winners; cost–fidelity plot.
* **Failure.** None (descriptive). v2 is not assumed superior; if a simpler baseline is not worse, that is reported
  and DR-07 is revisited.
* **Interpretation.** Where v2 adds value, if anywhere.
* **Claims.** "v2 is better / not distinguishable / worse than baseline B on families F."

## EXP-12 Ablation and sensitivity

* **Objective.** Identify which mechanisms contribute materially to realism, and how simplifications change outputs.
* **Literature.** `literature_survey.md` §2.7; DR-07, DR-13, DR-22.
* **Data.** Tuning block for selection; confirmation block for final reporting.
* **Design.** One factor at a time from the selected configuration, plus pairwise interactions for the top factors
  (`ablation_and_sensitivity.md`).
* **Baselines.** The selected configuration.
* **Metrics.** Scorecard deltas; EXP-5/6 execution and impact deltas; strategy-outcome deltas on two reference
  strategies.
* **Tests.** Paired day-level differences with bootstrap CIs; Holm within the ablation family.
* **Repetitions.** As EXP-2.
* **Outputs.** Ablation table; tornado plots.
* **Failure.** None (descriptive). Components with no material contribution are removed (parsimony).
* **Interpretation.** Justifies the minimal model and the agent layers (R-10).
* **Claims.** "Mechanism X is needed for Y."

## EXP-13 Computational performance

* **Objective.** Measure throughput, speed, memory, reproducibility and scalability.
* **Literature.** [frey2023jaxlob; jericevich2022cointossx].
* **Data.** Replay of the largest stock-days (NVDA, ~8.4 M messages, EV-01); synthetic stress loads.
* **Design.**
  * Engine-only replay;
  * full M3 simulation;
  * with 1 and 10 strategies;
  * MBO vs L1 subscriptions;
  * 1 → 40 cores (login node) and n65 arrays (scaling);
  * determinism across machines.
* **Baselines.** Python reference engine; ABIDES (as run by `mscl_lob`); JAX-LOB numbers from the paper.
* **Metrics.** Messages/s/core; simulated-day wall time; peak RSS; log size per day; bitwise reproducibility rate.
* **Tests.** Targets P-01, P-02 (pass / fail).
* **Repetitions.** 5 timing repetitions per configuration.
* **Outputs.** Performance report; profiling flame graphs.
* **Failure.** Missing P-01 / P-02 targets triggers optimisation before Stage 9. Any non-determinism is a defect.
* **Claims.** "A trading day simulates in X s per core; N-run experiments cost Y CPU-h."

## Summary: claims and the experiments that support them (brief question 5 and others)

| Claim | Experiments |
|---|---|
| Matching mechanics are exact | 1 |
| Calibration uncertainty is credible | 2a |
| Background flow and book are realistic | 2, 3, 7 |
| Prices are formed realistically by the book | 4 |
| **Simulated fills and execution outcomes are credible** (question 5) | 5 (small orders, model-free), 6 (reaction), 9 (strategies) |
| Stress scenarios are empirically grounded | 8 |
| Strategy weaknesses are exposed robustly | 9, 10 |
| v2 vs alternatives | 11 |
| Each mechanism is necessary | 12 |
| Feasible at scale | 13 |
