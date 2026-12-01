# LOB realism benchmark: design

This is the Stage 5 deliverable for brief §8. It describes how MSCL v2 establishes how closely it reproduces
real-world LOB behaviour. The metric catalogue is in `benchmark_metrics.md`, the statistical machinery in
`statistical_fidelity.md`, and execution-specific validation in `execution_validation.md`.

## 1. Principles

1. **Not only marginals (SC-15).** Every dimension has joint, conditional and temporal metrics. Marginal
   distributions alone never establish realism.
2. **Thresholds from real variability (DR-20).** A simulator is not expected to be closer to a real day than another
   real day of the same stock and regime is. Acceptance bands come from real-to-real (R2R) distances on held-out
   days.
3. **Matched comparisons where possible.**
   * Mode M4 (warm start from the real book at t₀, same time of day) compares the simulated *continuation* with the
     real continuation. This tests conditional dynamics.
   * Mode M3 free runs test unconditional and long-horizon behaviour.
4. **Decision relevance.** Execution fidelity (Experiment 5) and impact (Experiment 6) carry the most weight for the
   intended use. Stylised facts are necessary but not sufficient.
5. **Fail loudly.** Every metric is reported per stock, regime and condition cell. A pass on average does not hide
   failing cells. Runaways and guard stops count as failures (V-05).
6. **Comparability.** LOB-Bench-format metrics [nagy2025lobbench] are computed too, so results can be placed beside
   the literature. They are not used for acceptance.

## 2. Evaluation units and designs

| Design | Unit | Real reference | Simulation | Used for |
|---|---|---|---|---|
| **D-W (warm-start windows)** | (stock, confirmation day, start time t₀ ∈ 30-min grid), horizon H ∈ {1, 5, 30} min | The real continuation from t₀ | M4 from the real book at t₀, N ≥ 32 seeds × K ≥ 8 parameter draws | Conditional, short-horizon fidelity; execution (hypothetical orders at identical times) |
| **D-D (full days)** | (stock, confirmation day) | The real day 09:45–15:45 | M3 from a real opening snapshot + warm-up (AS-19), N ≥ 8 seeds × K draws | Intraday patterns, long memory, path laws |
| **D-S (stress windows)** | Real windows in the top 1 % of a stress indicator (`stress_testing.md`) | The real window | M4 from the window start, under the regime parameter set | Stress fidelity (Experiment 8) |

**Seeds and draws.** Simulated statistics are averaged over seeds within a parameter draw. Parameter uncertainty is
kept separate, so a pass must hold over the draw distribution, not just one draw (§3.4).

## 3. Real-to-real reference bands

### 3.1 Construction

For metric F, distance d, stock s and regime class r (volatility tercile × era):
```
R2R_{s,r} = { d(F(i), F(j)) : i ≠ j ∈ held-out real days (or windows) of stock s in regime r }
band_q(s,r) = quantile_q(R2R_{s,r}),   q = 0.90 (default)
```
* For window designs (D-W), i and j are windows at the **same time of day** on different days, which removes
  seasonality differences.
* If fewer than 10 pairs exist in a cell, the cell is pooled across adjacent regimes, and the pooling is recorded.

### 3.2 Pass rule for one metric

* For each evaluation unit u (day or window): pass_u = 1{ d(F(sim_u), F(real_u)) ≤ band_q }.
* Under perfect fidelity, a pass occurs with probability ≥ q. The metric **passes** if the pass rate is not
  significantly below q: one-sided binomial test at α = 0.05, after clustering by day (a day-block bootstrap of the
  pass rate).
* **Scale-free summary:** the distance ratio ρ_u = d(sim_u, real_u) / median(R2R). ρ ≈ 1 is "as different as two
  real days". Its median and 90 % CI are reported.

### 3.3 Why R2R and not fixed thresholds

* Fixed thresholds (e.g. "W1 < 0.1") are arbitrary across metrics and stocks, and they reward smooth, average-like
  simulations.
* R2R bands adapt to each metric's natural variability. They answer the scientific question directly: *is the
  simulator distinguishable from another day of the same market?*
* The approach generalises the real-data reference variability used in two-sample testing to the multi-day setting.

### 3.4 Parameter uncertainty in the pass rule

* The pass rate is computed for each parameter draw k (K ≥ 8). The metric passes if the **median** draw passes and
  at least 75 % of draws pass.
* Draw-sensitive metrics are flagged "parameter-fragile". This prevents a pass that depends on one lucky estimate.

## 4. Conditional and joint evaluation

**Conditioning grid** (brief §8, conditional fidelity). Each conditional metric is evaluated per cell of:

| Variable | Cells |
|---|---|
| Spread | 1, 2, 3–4, ≥ 5 ticks (large-tick); terciles (small-tick) |
| L1 depth (min of both sides) | Terciles |
| Short-horizon volatility (5-min realised, trailing) | Terciles |
| L1 imbalance | 5 bins |
| Order size (for execution and impact) | Size relative to L1 depth: < 0.1, 0.1–0.5, 0.5–1, > 1 |
| Regime | Era; stress / non-stress day; time-of-day (open 09:45–10:30, mid, close 15:00–15:45) |

* Cells with too few observations in real data (< 200 events, or < 30 windows) are reported as "insufficient data",
  never as passes.
* **The validated envelope** of a simulator version is the set of (metric family, cell) pairs that pass. Strategy
  reports must state whether the strategy operated inside it (`strategy_testing.md` §7).

**Joint evaluation.**
* Multivariate distances: energy distance on (spread, q_b, q_a, imbalance) snapshots; signature-kernel MMD on 1-min
  paths of (Δm, s, I, event counts) [chevyrev2022signature].
* Cross-variable relations (§ M-CV) compare regression slopes and correlation structures, not only marginals.

## 5. Tiers and scorecard

| Tier | Meaning | Families |
|---|---|---|
| **A: must pass** for any strategy-testing claim | Failure blocks use of the simulator for the affected strategy class | Engine correctness (Experiment 1, all tests), plus the 25 metrics marked Tier A in `benchmark_metrics.md` (of 67 in total). Core examples: book state (M-BS-01…04, 10), small-order execution (M-EX-01…05), price formation (M-PR-02, 04, 05, 07, 10), cancel position (M-OF-07), sweeps (M-OF-11), large-sweep resiliency (M-LQ-03), single-child impact (M-LQ-08), intraday profiles (M-TM-01) |
| **B: should pass** | Failure narrows the validated envelope | All other M-OF, M-BS, M-PR, M-LQ, M-TM, M-CV metrics; conditional cells |
| **C: diagnostic** | Reported, never acceptance | Metaorder laws (M-LQ-07); discriminator scores (§6); LOB-Bench comparability scores |

**Scorecard.**
* For each stock, the table holds: tier, dimension, metric, pass rate, ρ median [CI], parameter-fragile flag, and
  failing cells.
* There is **no single overall realism score** used for acceptance; a scalar would hide failing dimensions. A summary
  index (the mean ρ across Tier A + B metrics) is reported only for ranking simulators in Experiment 11, beside the
  per-family results.

## 6. Discriminators: diagnostic only, with an R2R reference

* `mscl_lob` found that a sequence discriminator saturated at AUC 1.00 for every aggregate simulator (M-10), and
  LOB-Bench finds discriminator scores the hardest to pass [nagy2025lobbench]. v2 uses discriminators to find *what*
  differs, not to accept.
* **R2R reference.** Train the same classifier to separate real day i from real day j (same stock, regime, time of
  day). The simulator's AUC is interpreted relative to the real-vs-real AUC distribution:
  > if real days are themselves separable at AUC 0.8, a simulator AUC of 0.8 is not evidence of unrealism.
* **Feature attribution.** The classifier uses interpretable feature blocks: event-type sequences, inter-arrival
  times, sizes, offsets, book state. The block whose removal most reduces AUC is reported. This turns the
  discriminator into a diagnostic of the largest discrepancy.

## 7. Reporting

**Per benchmark run** (one simulator version × one data block):
1. Scorecard (§5).
2. Per-metric pages: real vs simulated plots with R2R bands, per condition cell.
3. Validated envelope (§4).
4. Failures, with suspected causes and links to the ablation results (Experiment 12).
5. Run manifest (`reproducibility_protocol.md`).

**Benchmark versioning.** The metric code, the bins and the R2R reference sets are versioned. A simulator is
compared with baselines only under the same benchmark version (Experiment 11).

## 8. What the benchmark cannot establish

* Fidelity outside the conditioning cells that the real data populate (rare states).
* Metaorder-level impact (no ground truth in public data; Tier C).
* Strategy-specific reactions (AS-06).
* Fidelity on venues or eras not in the benchmark data.

These limits are restated in every report (`assumptions_and_limitations.md` §3).
