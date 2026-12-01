# Statistical fidelity: methods

This is the statistical machinery behind the benchmark (`benchmark_design.md`) and the experiments. It answers
SC-13 (appropriate tests and confidence intervals) and builds in the lessons of `mscl_lob` (M-6, M-13, AUD-20).

## 1. Units and dependence

| Level | Dependence | Treatment |
|---|---|---|
| Events within a window | Strong (clustering, long memory) | Never treated as independent. Statistics are computed per window or day |
| Windows within a day | Moderate (intraday regime, long memory) | Windows are nested in days; resampling is by day |
| Days | Weak (regime persistence over days possible) | Unit of inference. Moving blocks of 5 days if residual autocorrelation is detected |
| Seeds | Independent by construction | Monte Carlo averaging within a parameter draw |
| Parameter draws | Independent bootstrap draws | Outer level for uncertainty (`benchmark_design.md` §3.4) |
| Stocks | Different markets | Reported per stock. Pooled only with stock as a fixed effect |

**`mscl_lob` lesson (M-6).** Training seeds are not a replication unit for generalisation to new days. In v2 the
confirmation days are the replication unit.

## 2. Distances

All are computed with identical code on real and simulated data.

| Distance | Definition | Notes |
|---|---|---|
| W1 (standardised) | ∫ \|F_sim(x) − F_real(x)\| dx / IQR_real | IQR → SD → 1 fallback (as `mscl_lob/metrics.py:_scale`) |
| KS | sup \|F_sim − F_real\| | Reported, not used for acceptance on discrete data |
| Total variation | ½ Σ \|p_sim − p_real\| | Discrete distributions (spreads, sizes, offsets) |
| Energy distance | 2E‖X − Y‖ − E‖X − X'‖ − E‖Y − Y'‖ [szekely2013energy] | Multivariate snapshots, standardised coordinates |
| Signature-kernel MMD | MMD² with the signature kernel of paths (time-augmented, level-k truncation or PDE kernel) [chevyrev2022signature] | Path laws (M-TM-06). Kernel parameters fixed before confirmation |
| Curve distance | ∫ w(u)(c_sim(u) − c_real(u))² du on a fixed grid (log-spaced where natural) | ACFs, response functions, KM curves, fill curves |
| Scalar difference | \|a_sim − a_real\| | Slopes, exponents, shares |

## 3. Real-to-real (R2R) bands

* **Construction:** `benchmark_design.md` §3.
* **Pair restrictions.** Same stock; same regime class (volatility tercile of the day or window, era); and for
  windows, the same time-of-day bin.
* **Small samples.** With n days there are n(n−1)/2 pairs, but they are not independent. The q90 of pair distances is
  used as the band, and its sampling variability is shown by a day-block bootstrap of the band itself (reported,
  not used to loosen the rule).
* **Symmetry.** R2R uses held-out *real* days only. The simulated statistic for day i is compared with real day i,
  using M4 warm starts from day i's states or matched full-day runs.

## 4. Pass tests and their power

* **Test.** For each metric, pass_u ∈ {0, 1} per unit u. Under perfect fidelity, P(pass) ≥ 0.9.
* **One-sided exact binomial test** of H₀: p ≥ 0.9 against H₁: p < 0.9 on day-level pass indicators. For window
  designs, the day-level indicator is the majority over the day's windows; a day-cluster bootstrap version is
  reported alongside.
* **Rejection thresholds and power** (computed 1 Dec 2026, α = 0.05):

| Confirmation days n | Reject "realistic" if passes ≤ | Actual size | Power if true pass rate 0.8 | 0.7 | 0.5 |
|---|---|---|---|---|---|
| 10 | 6 | 0.013 | 0.12 | 0.35 | 0.83 |
| 20 | 15 | 0.043 | 0.37 | 0.76 | 0.99 |
| 40 | 32 | 0.042 | 0.56 | 0.94 | 1.00 |
| 60 | 49 | 0.034 | 0.68 | 0.99 | 1.00 |

**Consequences:**
* With 20 confirmation days, a simulator whose true pass rate is 0.7 is detected 76 % of the time, but one at 0.8 only
  37 %. **Twenty days cannot certify fine-grained realism.** Plan for ≥ 40 confirmation days per stock for Tier A
  metrics (`data_requirements.md` §2).
* A *pass* is "not shown to be unrealistic at this power". Reports state the power next to every pass, as the table
  does, to avoid overclaiming.
* **Equivalence instead of non-rejection** for key scalar metrics: TOST [schuirmann1987comparison] with margin = R2R
  q90. It is reported as "equivalent within the margin (90 % CI inside ±margin)", which is a positive statement with
  controlled error.

## 5. Multiplicity

* **Families.** One per fidelity dimension (M-OF, M-BS, M-EX, M-PR, M-LQ, M-TM, M-CV, M-CD), one per experiment's
  comparisons, and one for the ablation set.
* **Within a family:** Holm [holm1979simple] on the binomial or TOST p-values.
* **Screens:** Benjamini–Hochberg at 10 % [benjamini1995controlling] for exploratory screens, e.g. per-cell maps,
  labelled exploratory.
* **No global correction across families.** Each family supports a different claim, and the claims are reported
  separately.
* **Feasibility check (`mscl_lob` M-13).**
  * Before freezing a family, compute the smallest achievable adjusted p-value given the test and n.
  * **Example.** `mscl_lob`'s secondary family used an exact two-sided sign-flip test over 8 seeds. Its smallest
    possible p is 2/2⁸ ≈ 0.0078, so Holm over 20 tests can never go below 20 × 0.0078 ≈ 0.156 (M-13).
  * **Counter-example.** The day-level binomial test above with n = 20 can reach P(X = 0 | p = 0.9) = 10⁻²⁰, so
    large Holm families are feasible.
  * **If the minimum achievable Holm-adjusted p exceeds α, the family is too large for the data and must be reduced
    before pre-registration.**

## 6. Resampling

| Purpose | Method | Replicates |
|---|---|---|
| CIs of day-level summaries | Day-block bootstrap (moving blocks of 5 days if autocorrelated) [kunsch1989jackknife] | 2,000 |
| CIs of within-day statistics (ACFs, response functions) | Stationary bootstrap within days, mean block length 5 min [politis1994stationary], then across days | 2,000 |
| Parameter uncertainty | Day-block bootstrap of the estimation chain (`parameter_estimation.md` §9) | ≥ 200 |
| Point-process GOF reference | Parametric bootstrap from the fitted model | 200 |

* **Intervals.** Percentile, or BCa when skewed. Below 30 clusters, use the wild cluster bootstrap-t (as in
  `mscl_lob/impact.py:day_bootstrap`). No intervals from fewer than 5 days.

## 7. Monte Carlo error

* The number of seeds is chosen so that Monte Carlo error is small relative to the R2R band: the standard error of
  the simulated statistic across seeds should be ≤ 0.1 × B_c.
* Seeds are increased adaptively per metric (pilot: 16 seeds; compute the SE; scale up). The final seed count is
  recorded in the run record.

## 8. Comparing simulators and ablations

* **Paired by day.** Each day gives the difference of pass rates or of ρ (`benchmark_design.md` §3.2) between two
  configurations, on the same days and with the same seeds where possible (CRN).
* **Inference.** Mean difference with a day-block bootstrap CI. A DM-type test for likelihood comparisons
  [diebold1995comparing]. Holm within the comparison family.
* **Effect sizes before p-values.** Differences are reported in R2R units (ρ). "ρ difference 0.3" means
  "30 % of a real day-to-day difference".

## 9. Point-process goodness of fit

* **Time-rescaling.** For each event type, τ_k = ∫_{t_{k−1}}^{t_k} λ̂_e dt should be i.i.d. Exp(1)
  [brown2002time; ogata1988statistical].
* **Diagnostics.** QQ plots; KS distance; ACF of τ_k.
* **Reference.** The reference KS distribution comes from parametric bootstrap, because plug-in estimates make
  textbook KS critical values invalid.

## 10. Survival statistics

* Kaplan–Meier [kaplan1958nonparametric] for times-to-fill and order lifetimes, with competing risks
  (Aalen–Johansen) where cancellation and execution compete.
* Curve distances use integrated squared differences on log time grids. Bands come from day-block bootstrap.
* Cox models [cox1972regression] are used for estimation (cancel model C1), not for sim-vs-real testing.

## 11. Exploratory vs confirmatory

| Status | Rule |
|---|---|
| Confirmatory | Frozen analysis plan (SHA-256), confirmation days untouched before the run, families sized to allow significance (§5) |
| Exploratory | Anything chosen after seeing confirmation results. Labelled, never used for acceptance |
| Deviations | Logged with the reason; the original plan's results are reported as well |
