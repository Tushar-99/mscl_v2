# Benchmark metric catalogue

Metrics for the eight fidelity dimensions of brief §8. The framework is in `benchmark_design.md`.

**Columns used for every metric:**
* definition;
* empirical motivation;
* comparison and acceptance rule;
* limitations;
* tier (A must pass, B should pass, C diagnostic);
* experiment.

**Shared conventions, stated once:**
* **Data.** Real metrics are computed on reconstructed MBO event tables (`data_requirements.md` §3) of held-out
  days. Simulated metrics are computed on the engine event log with **identical code**, so there is one
  implementation per metric.
* **Estimation.** Per stock-day (design D-D) or per window (D-W), then compared per unit.
* **Simulation.** Each unit is averaged over N seeds within each of K parameter draws (`benchmark_design.md` §2).
* **Distances.**

  | Type of statistic | Distance |
  |---|---|
  | Univariate distribution | W1 on a standardised scale, plus KS (both reported; W1 drives acceptance) |
  | Discrete distribution | Total variation |
  | Multivariate | Energy distance |
  | Curves (ACF, response, survival, fill curves) | Integrated squared difference on a fixed grid, with pointwise bands |
  | Scalars (slopes, exponents) | Absolute difference |

* **Acceptance.** The R2R pass rule (`benchmark_design.md` §3) unless stated otherwise. "Diagnostic" metrics have no
  pass rule.

---

## 1. Order-flow fidelity (M-OF)

| ID | Metric and definition | Motivation | Comparison / acceptance | Limitations | Tier | Exp |
|---|---|---|---|---|---|---|
| M-OF-01 | Event rates by type (ADD, CANCEL, partial cancel, REPLACE, MKT, HIDDEN-EXEC) × side × 5-min time-of-day bin | Activity level and seasonality [biais1995empirical] | Per bin: rate ratio sim / real; R2R on the vector of log-rates (L2) | Rates partly calibrated (seasonality), so a pass is necessary, not informative | B | 2 |
| M-OF-01s | Intraday **shape** of the M-OF-01 rates: per unit and (type, side), log((count per 5-min bin + 0.5) / (the unit's mean count per bin + 0.5)) | Seasonality independent of the day's activity level (added in Stage 7 increment 2: M0 passed M-OF-01 without any seasonality, because day-to-day level differences dominate the R2R band) | R2R on the vector of log-shape values (L2, RMS) | Level differences cancel by construction; a pass needs the time-of-day profile | B | 2 |
| M-OF-02 | Event-type composition (shares) conditional on the state cell | Order-to-trade ratios 10–25 (EV-01) | Total variation per cell; R2R | Cells with little data | B | 2 |
| M-OF-03 | Inter-arrival time distribution (log₁₀ s), all events and per type | Fleeting / bursty activity (EV-03, EV-08) | W1 on the log scale; R2R | Same-ns events (EV-03) need a floor (1 ns) | B | 2 |
| M-OF-04 | Order-size distributions (ADD, MKT), incl. atom masses (1, 10, 40, 50, 100, …) | Discrete sizes, odd lots (EV-05) [bodor2024novel] | TV on atoms + W1 on the log remainder; R2R | Lot-rule changes across dates (AS-01) | B | 2 |
| M-OF-05 | Placement-offset distribution δ of ADD, conditional on the spread bin | Small-tick in-spread placement (EV-04) [zovko2002power] | TV per spread bin; Hill tail index difference | Deep tail sparse | A (small-tick) / B | 2 |
| M-OF-06 | Order-lifetime survival curve of cancelled-or-censored orders (Kaplan–Meier) and the fleeting share (< 1 ms, < 10 ms, < 1 s) | EV-08 (27–46 % < 1 ms) [hasbrouck2009technology] | Integrated squared KM difference on a log-age grid; R2R | Competing risk with execution (handled by censoring) | B | 2, 5 |
| M-OF-07 | Cancel position profile: distribution of the relative queue position u of cancelled orders at the best, by queue-size bin | Decides queue advance of strategy orders (DR-05) | TV; R2R | Requires order-level data (unavailable for MBP-only baselines: n.i.) | A | 2, 5 |
| M-OF-08 | Event-to-event dependence: conditional next-event matrix P(e_{k+1} \| e_k, state) and lift curves L_{e'←e}(Δt) = rate of e' in [Δt, Δt + dΔt] after e / unconditional rate | Cross-excitation [bacry2015hawkes; rambaldi2017role] | Matrix TV; curve distance on a log-Δt grid; R2R | Many pairs, so Holm within the family | B | 2, 7 |
| M-OF-09 | Burstiness: Fano factor of event counts vs window length (10 ms … 10 min) | Clustering across scales [hardiman2013critical] | Curve distance (log-log); R2R | Sensitive to seasonality (deseasonalised version also reported) | B | 7 |
| M-OF-10 | Replace statistics: P(replace \| cancel), price-change distribution, share keeping priority (partial cancels) | ITCH `U` / `X` semantics | TV; R2R | Requires T-D1 converter fix | B | 2 |
| M-OF-11 | Marketable-order sweep profile: P(levels consumed = k \| opposite depth bin) | Large moves come from sweeps | TV per depth bin; R2R | Aggressor grouping (pipeline step 3) | A | 2, 4 |
| M-OF-12 | Time-rescaling GOF of the *fitted model* on real data: KS of rescaled times vs Exp(1) [brown2002time] | Model adequacy (not a sim-vs-real metric) | Parametric-bootstrap KS reference | Applies to point-process models only | Diag. | 2 |

## 2. Book-state fidelity (M-BS)

**Estimation.** Book-state metrics are time-weighted (sampling the state at clock-time grid points, every 100 ms)
and event-weighted (at events). Both are reported; the time-weighted version is used for acceptance.

| ID | Metric and definition | Motivation | Comparison / acceptance | Limitations | Tier | Exp |
|---|---|---|---|---|---|---|
| M-BS-01 | Spread distribution (ticks), time-weighted, by time-of-day bin | Core liquidity measure; tick regime (EV-04) | TV; R2R | Hidden-only better prices not visible (as in real data) | A | 3 |
| M-BS-02 | Displayed L1 queue-size distribution, each side (shares) | Queue-reactive dynamics [huang2015simulating] | W1 on log(1 + q); R2R | — | A | 3 |
| M-BS-03 | Book shape: mean and quartiles of displayed volume at distance d = 0…20 ticks from the best | Hump-shaped book [bouchaud2002statistical] | Curve distance with pointwise bands; R2R | Far book sparsely populated in small windows | A | 3 |
| M-BS-04 | L1 imbalance distribution | Price-move predictor [gould2016queue] | W1; R2R | — | A | 3 |
| M-BS-05 | Joint snapshot distribution of (spread, log q_b, log q_a, I, depth within 5 ticks) | Joint realism | Energy distance; R2R | Dimensionality; standardised coordinates | B | 3 |
| M-BS-06 | State-cell occupation (fraction of time in each QR state cell) | Stationary distribution of the model vs real | TV; R2R | Depends on bin design (fixed per stock) | B | 3 |
| M-BS-07 | Best-queue depletion time distribution (time from a new best to its depletion) and survival of a price level | Queue dynamics | KM curve distance; R2R | — | B | 3, 5 |
| M-BS-08 | Book sparsity: number of non-empty price levels within k ticks (small-tick) | Small-tick structure | TV; R2R | — | B (small-tick) | 3 |
| M-BS-09 | Liquidity concentration: share of depth within 10 ticks that sits at L1; Herfindahl index of depth across levels | Brief §3C | W1; R2R | — | B | 3 |
| M-BS-10 | Mid- and spread-gap frequency: share of time with an empty side (should be ≈ 0 in normal regimes) | DR-09 (no injected liquidity): checks the far book is generated adequately | Rate comparison; must not exceed real + R2R band | — | A | 3 |

## 3. Execution fidelity (M-EX)

**Reference.** Exact-queue replay of hypothetical non-cancelling orders on real data (mode M1,
`queue_dynamics_and_execution.md` §6).

**Simulation.** The same hypothetical orders are placed in M4 warm starts at identical times. Further details are in
`execution_validation.md`.

| ID | Metric and definition | Motivation | Comparison / acceptance | Limitations | Tier | Exp |
|---|---|---|---|---|---|---|
| M-EX-01 | Fill-probability curves P(fill within h), h ∈ {0.1, 1, 10, 60 s}, any and full, for Q ∈ {1 lot, 1×, 5× median ADD size} at the best (join), by queue-ahead tercile × spread bin | EV-06: naive rules err 2–3× | Per cell and h: difference sim − replay; acceptance if within the R2R band of replay (day-to-day) | Replay assumes no reaction (small Q only) and FIFO (EV-07 bound) | A | 5 |
| M-EX-02 | Time-to-fill survival curves (KM; censoring at h_max) | Brief §3E | Integrated squared difference; R2R | Same | A | 5 |
| M-EX-03 | Partial-fill share and fill-ratio distribution at h | Brief §6A | TV; R2R | — | A | 5 |
| M-EX-04 | Queue-advance curves E[A(t₀ + h) / A(t₀)] for a non-cancelling order, by queue-ahead tercile | Tests the cancel order-selection model (DR-05) | Curve distance; R2R | Real reference exact under FIFO | A | 5 |
| M-EX-05 | Markouts conditional on fill: distribution of ε(m_{t_f + h} − P_f), h ∈ {0.1, 1, 10, 60 s} | Adverse selection [glosten1985bid] | W1; R2R | Replay markouts are model-free only for small orders | A | 5 |
| M-EX-06 | Hidden share of marketable execution, by size and spread bin; hidden price offset | EV-02 (19–35 %) | Difference of shares; R2R | Resting hidden unobservable (AS-09) | B | 5, 6 |
| M-EX-07 | Walk-the-book cost of real aggressors: E[ε(P̄ − m) \| size relative to L1 depth] for background marketable orders, sim vs real | Mechanical execution cost | Curve distance; R2R | Background aggressors only | B | 5 |
| M-EX-08 | Fill-probability sensitivity to entry latency: P(fill) for orders entered with delays 0, 50 µs, 1 ms after a trigger (replay vs sim) | Latency matters (EV-08) | Curve distance | Replay with latency is exact for small orders | B | 5, 10 |
| M-EX-09 | Rejection and race rates for strategy test orders (post-only rejects, too-late cancels) under a latency profile | Brief §6A | Reported vs replay-derived equivalents where possible | Profile-dependent | Diag. | 9 |

## 4. Price fidelity (M-PR)

| ID | Metric and definition | Motivation | Comparison / acceptance | Limitations | Tier | Exp |
|---|---|---|---|---|---|---|
| M-PR-01 | Mid-return distributions at horizons 1 s, 10 s, 1 min, 5 min (clock time) and per 1/10/100 mid changes (tick time) | Return statistics [cont2001empirical] | W1 per horizon; R2R | Few independent 5-min returns per day: pooled across days | A (1 s–1 min) / B | 4 |
| M-PR-02 | Signature plot RV(Δ)/RV(5 min), Δ = 100 ms … 5 min; lag-1 ACF of mid changes | HF mean reversion → diffusion [bouchaud2018trades] | Curve distance; R2R | Microstructure noise definitions | A | 4 |
| M-PR-03 | Tail index (Hill, top 2.5 %) and excess kurtosis of 1-min returns | Heavy tails | Absolute difference within R2R | Small samples per day: pooled | B | 4 |
| M-PR-04 | OFI regression: Δm = β · OFI + ε over 1 s / 10 s windows; β, R², and β · depth (should be ≈ constant) [cont2014price] | First-order price formation | Difference of β (relative), of R²; R2R | Linear approximation | A | 4 |
| M-PR-05 | Queue-imbalance predictor: P(next mid move up \| imbalance bin) (large-tick); P(up \| I, spread) (small-tick) [gould2016queue] | Book → price link | Curve distance; R2R | — | A | 4 |
| M-PR-06 | Micro-price adjustment g(I, s) estimated by Stoikov's method on sim and real [stoikov2018micro] | Short-horizon price expectation | Curve distance; R2R | Estimation noise in sparse cells | B | 4 |
| M-PR-07 | Response functions R_e(ℓ) = E[ε (m_{t+ℓ} − m_t) \| event e] for MKT (by size quintile), in-spread ADD, best-level CANCEL; ℓ in event and clock time [eisler2012price; bouchaud2004fluctuations] | Event-level impact (identifiable, `calibration_methodology.md` §6) | Curve distance with bands; R2R | Signs from the aggressor side (exact in MBO) | A | 4, 6 |
| M-PR-08 | Price-change attribution: fraction of mid changes caused by depletion (MKT / CANCEL) vs in-spread ADD | Mechanism of price formation | TV; R2R | — | B | 4 |
| M-PR-09 | Rate of mid changes and the duration distribution between mid changes | Tick-time clock | W1 (log); R2R | — | B | 4 |
| M-PR-10 | Mid drift: mean signed mid change per hour across seeds (should be ≈ 0 beyond real variability) | `mscl_lob` drift failures | \|mean\| within R2R | — | A | 4 |

## 5. Liquidity fidelity (M-LQ)

| ID | Metric and definition | Motivation | Comparison / acceptance | Limitations | Tier | Exp |
|---|---|---|---|---|---|---|
| M-LQ-01 | Best-queue replenishment: time for the new best level to reach the median L1 size after a depletion | Resiliency [large2007measuring] | KM distance; R2R | — | B | 6 |
| M-LQ-02 | Spread recovery: half-life of the spread returning to its pre-event level after widening by ≥ 2 ticks | Resiliency | KM distance; R2R | — | B | 6 |
| M-LQ-03 | Event study around large real-sized sweeps (top 1 % by levels consumed): paths of spread, depth within 5 ticks, mid, event rates over −10 s … +60 s | Resiliency and impact of observed large orders (identifiable) | Curve distances with bands; R2R | Few events per day: pooled across days | A | 6 |
| M-LQ-04 | Liquidity consumption: traded volume / average displayed depth per minute | Depth turnover | W1; R2R | — | B | 6 |
| M-LQ-05 | Kyle's λ: slope of Δm on signed volume over 1-min windows, by depth tercile | Price impact of flow | Relative difference; R2R | Endogeneity (descriptive only) | B | 6 |
| M-LQ-06 | Sweep frequency and size relative to opposite depth | Liquidity-seeking flow | TV; R2R | — | B | 6 |
| M-LQ-07 | Synthetic metaorder diagnostics: build-up exponent δ, amplitude Y, decay ratio I(T + T_post)/I(T), for η ∈ {1, 5, 10 %} of on-venue volume, buy / sell antisymmetrised, CRN pairs (re-uses `mscl_lob/impact.py`) | Square-root law and decay [toth2011anomalous; bacry2015market] | **Diagnostic**: compared with literature ranges (δ 0.4–0.7; Y of order 1; decay to ½–⅔), with provenance | No public ground truth (LD-2) | C | 6 |
| M-LQ-08 | Pathwise impact of single strategy child orders: I(t) after one marketable child of size k × median, CRN pairs | Short-horizon impact | Compared with M-PR-07 for real orders of the same size (identifiable) | Assumes anonymity (AS-06) | A | 6 |

## 6. Temporal fidelity (M-TM)

| ID | Metric and definition | Motivation | Comparison / acceptance | Limitations | Tier | Exp |
|---|---|---|---|---|---|---|
| M-TM-01 | Intraday profiles: event rate, spread, L1 depth, 5-min volatility by 5-min bin | U-shapes [biais1995empirical] | Curve distance; R2R across days | D-D design | A | 7 |
| M-TM-02 | Trade-sign ACF C(ℓ), ℓ = 1 … 1,000 trades: **level C(1), C(10), C(100)**, fitted exponent γ, number of lags with C > 2 / √N (fixes `mscl_lob` M-14) | Long memory [lillo2004long] | Each summary: difference within R2R; full curve distance on the log-lag grid | Needs long sequences (D-D) | B | 7 |
| M-TM-03 | Volatility clustering: ACF of \|1-min mid returns\| up to 60 lags | [cont2001empirical] | Curve distance; R2R | Pooled across days | B | 7 |
| M-TM-04 | Event-count ACF at 1 s and 10 s aggregation, per type | Activity persistence | Curve distance; R2R | — | B | 7 |
| M-TM-05 | OFI persistence: ACF of 1-s OFI; Hurst exponent of cumulative signed volume | Order-flow persistence [toth2015why] | Differences within R2R | — | B | 7 |
| M-TM-06 | Path-law distance: signature-kernel MMD on 1-min paths of (Δm, s, I, counts) | Joint temporal structure [chevyrev2022signature] | MMD vs R2R MMD distribution | Kernel choices fixed in advance | B | 7 |
| M-TM-07 | Event-clustering after shocks: lift curves of all events after an MKT that changes the best | Reflexivity [hardiman2013critical] | Curve distance; R2R | — | B | 7 |

## 7. Cross-variable fidelity (M-CV)

| ID | Metric and definition | Motivation | Comparison / acceptance | Limitations | Tier | Exp |
|---|---|---|---|---|---|---|
| M-CV-01 | Spread vs volatility per trade: regression of the mean spread on σ₁ (per-trade volatility) across 5-min windows [wyart2008relation] | Cross-variable law | Slope and R² differences within R2R | — | B | 7 |
| M-CV-02 | Depth vs volatility across windows (rank correlation) | Liquidity–volatility link | Difference within R2R | — | B | 7 |
| M-CV-03 | Conditional intensities: rate of each event type by (spread, queue) cell, sim vs real (the QR table of the simulation output) | State dependence | Per-cell log-ratio; R2R | Partly calibrated: closed-loop check | B | 2, 7 |
| M-CV-04 | Fill probability vs volatility tercile and depth tercile (from M-EX-01 cells) | Execution under conditions (brief §3E) | Per-cell R2R | — | A | 5 |
| M-CV-05 | OFI impact β vs depth (β · depth stability) | [cont2014price] | Slope difference | — | B | 4 |
| M-CV-06 | Correlation matrix of window-level statistics (spread, depth, volatility, activity, \|imbalance\|, MKT share) | Joint structure | Frobenius distance; R2R | — | B | 7 |

## 8. Conditional fidelity (M-CD)

These are conditional versions of the metrics above, evaluated on the grid of `benchmark_design.md` §4. Listed here
are the conditional metrics that are not just "metric X per cell":

| ID | Metric and definition | Motivation | Comparison / acceptance | Limitations | Tier | Exp |
|---|---|---|---|---|---|---|
| M-CD-01 | Next-event type distribution conditional on the full state cell | Conditional dynamics | TV per cell; per-cell R2R; share of passing cells | Sparse cells | B | 7 |
| M-CD-02 | Spread transition matrix P(s_{t+Δ} \| s_t), Δ = 100 ms, 1 s | Spread dynamics | TV per row | — | B | 3, 7 |
| M-CD-03 | Return distribution conditional on the imbalance bin and spread (1 s, 10 s) | Conditional price formation | W1 per cell | — | B | 4, 7 |
| M-CD-04 | Regime-conditional versions of Tier A metrics: volatility tercile × time-of-day × stress / non-stress | Conditional realism across regimes | Per-regime pass rates | Stress cells small | A (normal) / B (stress) | 7, 8 |
| M-CD-05 | Order-size-conditional execution: M-EX-01 / M-EX-05 by Q relative to L1 depth | Size dependence | Per-cell R2R | Replay valid for small Q only | A (small Q) | 5 |

## 9. Diagnostic and comparability metrics (Tier C)

| ID | Metric | Use |
|---|---|---|
| M-DG-01 | Classifier two-sample AUC (sim vs real) with the real-vs-real AUC reference and feature-block attribution | Locate the largest discrepancy (`benchmark_design.md` §6) |
| M-DG-02 | LOB-Bench metric set on LOBSTER-format exports [nagy2025lobbench] | Comparability with the literature |
| M-DG-03 | `mscl_lob` C1–C5 impact criteria on synthetic metaorders | Continuity with previous work |
| M-DG-04 | Stability counters: runaway rate, cap-hit counts (should be 0), empty-side time | DR-14 |

## 10. Metric count and multiplicity

| Family | Metrics | Tier A |
|---|---|---|
| M-OF | 12 | 3 |
| M-BS | 10 | 5 |
| M-EX | 9 | 5 |
| M-PR | 10 | 6 |
| M-LQ | 8 | 2 |
| M-TM | 7 | 1 |
| M-CV | 6 | 1 |
| M-CD | 5 | 2 |

* Multiplicity is controlled within each family by Holm on the binomial pass tests.
* Families are reported separately; there is no global correction across families, because each family supports a
  different claim (`statistical_fidelity.md` §5).
