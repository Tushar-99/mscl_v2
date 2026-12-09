# Stage 7, increment 10: closing Stage 7 (gate G7)

Status: committed. It builds on increment 9 (13d2637). **G7 closed by the user on 9 Dec 2026 as "passed with documented
failures"** (§7–8); Stage 7 is complete.
All recovery jobs finished (50 COMPLETED). Numbers in this report were filled automatically from the final outputs (20 + 20 background datasets, 10 agent datasets) on 09 Dec 2026 05:19.

## 1. Summary

| Item | What | Result |
|---|---|---|
| Selected configuration (§2) | Per stock-era, the lower held-out J of Experiments 12 and 13. Latent liquidity (L-D) not built | Mean held-out J **2.84** (selection-optimistic), against 4.43 for the background alone |
| Final development screen (§3) | Every configuration on every held-out day of the 8 stock-eras (152 runs each) | Tier A: background m3qdrx **51 / 64**, m3qdr 49, Exp 12 labc 39, **selected 38**. The agents lower J but lose 13 Tier A cells (sweep profile, cancel position, book shape, imbalance), 8 of them on AMD C (1 / 8 left) and NVDA C (2 / 8) |
| Stability, DR-14 (§4) | Runaway windows (> 5 × the real rate of the time of day), feed checks | **0 runaway windows** in 152 + 152 runs; largest window 2.70× (background) and 2.61× (selected); all 304 feeds clean |
| Background recovery, EXP-2a (§5) | 20 synthetic datasets × 10 days for INTC A (m3qdrx: a₀ 3, refill) and AMD C (m3qdr); full refit; 90 % day-block bootstrap intervals, B = 100 | Point estimates close: mean bias ≤ 1.3 % for rates, counts, replace marks and excitation; INTC behind-best rate −3.8 %; refill delay −9.5 %. **Intervals too narrow:** coverage < 0.8 in 4 of 7 interval groups on INTC A and 4 of 5 on AMD C |
| Agent recovery, EXP-2a S4 (§6) | 5 synthetic datasets per stock-era from the calibrated labc parameters; same CMA-ES as the calibration | **Not identified.** No parameter strictly inside its bounds is recovered (misses of 1.7–12×); only bound-pinned ones come back. x̂ fits as well as or better than the truth (7 of 10 datasets) |
| G7 (§7) | Coverage ≥ 0.8; no runaways; Tier A pass for the selected model (development-grade) | **Not met as written.** No runaways: met. Coverage: missed for the background's interval groups and the agent parameters. Tier A: 38 / 64 for the selected model, 51 / 64 for the background. Recommendation in §8 |

## 2. The selected configuration (development-grade)

The two open user decisions of increment 5 (§6) were taken with defaults that the user can override:

* **Agents and background, per stock-era:** the configuration with the lower held-out J.
  * Experiment 13 (background m3qdrx, labc with wide bounds) for all of era A and MSFT C.
  * Experiment 12 (background m3qdr, labc with the default bounds) for AMD C, INTC C and NVDA C.
* **Latent liquidity (L-D):** not built. Impact above about 1 % participation stays a stated limitation
  (`reports/stage7_increment5.md` §3).

| Stock-era | Configuration | Background | Held-out J | Background alone |
|---|---|---|---|---|
| AMD A | Exp 13 | m3qdrx: capped prior (plain on AMD A), refill | 1.84 | 3.09 |
| AMD C | Exp 12 | m3qdr | 6.01 | 10.10 |
| MSFT A | Exp 13 | m3qdrx: a₀ 10, refill | 1.25 | 2.20 |
| MSFT C | Exp 13 | m3qdrx: a₀ 0.3 | 4.22 | 5.10 |
| INTC A | Exp 13 | m3qdrx: a₀ 3, refill | 2.25 | 2.56 |
| INTC C | Exp 12 | m3qdr | 1.42 | 2.12 |
| NVDA A | Exp 13 | m3qdrx: plain prior | 3.35 | 4.04 |
| NVDA C | Exp 12 | m3qdr | 2.41 | 6.22 |
| **Mean** | | | **2.84** | 4.43 |

* **Caveat.** The choice between Experiments 12 and 13 was made on the same held-out days that report J. The mean
  of 2.84 is therefore optimistic by the selection. The 3.04 of Experiment 13 alone, or the 3.24 of Experiment 12
  alone, are unselected. The confirmation is Stage 9, on days not used for any choice.

## 3. Final development screen (`runs/stage7_inc10/g7_screen.json`, `g7_screen_summary.txt`)

Every configuration was run on every held-out day of its stock-era: 11 days per stock in era A, 8 in era C, 152 runs.
Tier A is 8 metrics per stock-era with R2R bands: M-BS-01…04 and 10 (spread, L1 queue, book shape, imbalance, empty
side), M-OF-05 (placement offset), M-OF-07 (cancel queue position), M-OF-11 (sweep profile). Tier B is 6: M-OF-01,
01s, 03, 04, 06 and M-TM-02 (`bench/metrics.py`).

| Configuration | Tier A pass | Tier B pass | Total |
|---|---|---|---|
| Background m3qdrx | **51 / 64** | 35 / 48 | **86 / 112** |
| Background m3qdr | 49 / 64 | 35 / 48 | 84 / 112 |
| Exp 12 (m3qdr + labc) | 39 / 64 | 33 / 48 | 72 / 112 |
| Exp 13 (m3qdrx + labc, wide) | 38 / 64 | 35 / 48 | 73 / 112 |
| **Selected** | **38 / 64** | 33 / 48 | 71 / 112 |

Tier A per stock-era (of 8), background m3qdrx → selected: AMD A 8 → 7, MSFT A 7 → 5, INTC A 6 → 5, NVDA A 6 → 6;
AMD C 4 → **1**, MSFT C 5 → 5, INTC C 8 → 7, NVDA C 7 → **2**.

* **The agents trade order-flow fidelity for a lower moment error.** The selected configuration has the lowest
  held-out J (§2) but fails 13 more Tier A cells than the background alone.
  * The extra failures: M-OF-11 sweep profile (+3), M-OF-07 cancel position (+3), M-BS-03 book shape (+2), M-BS-04
    imbalance (+2), and one each in M-BS-01, M-BS-02 and M-OF-05.
  * 8 of the 13 are in AMD C and NVDA C.
  * Tier B: M-TM-02 (trade-sign ACF) +2, M-OF-06 +1, M-OF-03 −1.
* **Correction to increment 4.** Increment 4 reported 85 (labc) against 84 (background) Tier A + B passes. That count
  had partial day coverage for labc on AMD A, AMD C and NVDA C. On full coverage the cells that were complete are
  unchanged, and Experiment 12's labc falls to 72.
* **The most frequent failure** of the background is M-OF-03 (inter-arrival times, Tier B; 7 of 8 stock-eras). In
  Tier A it is M-OF-05, M-OF-07 and M-OF-11 (3 each).

## 4. Stability, DR-14 (`g7_screen.json`, field `runaway`)

| Configuration | Runs | Runaway windows (> 5× real rate) | Largest window | Clean feeds |
|---|---|---|---|---|
| Background m3qdrx | 152 | 0 | 2.70× | 152 / 152 |
| Selected | 152 | 0 | 2.61× | 152 / 152 |

* Nothing is capped. The counters record exceedances and never cut the flow (`validation_checklist.md` V-CAL-7).

## 5. Background recovery (EXP-2a, `runs/stage7_inc10/recov_INTC_A.json`, `recov_AMD_C.json`)

* **Design.** The two regimes of EXP-2a, each with its selected background:
  * INTC era A (one-tick): m3qdrx, capped prior a₀ = 3, refill on.
  * AMD era C (wide-tick era): m3qdr.
* **Truth.** The leave-one-day-out fit of the stock-era (INTC without 30 Jan 2019, AMD without 8 Dec 2025).
* **Data.** 20 datasets × 10 synthetic days per regime, each simulated through the engine from the real day's 09:45
  book with the truth.
* **Estimation.** The real-data estimators refit every dataset in full: cancellation (C2, with the truth's prior cap),
  refill, and the Hawkes excitation (SQUAREM, ≤ 800 E-steps; converged in 160–200).
* **Intervals.** 90 % intervals from B = 100 day-block bootstrap draws per dataset.
* **Comparison.** Normalisation-free quantities as in increment 3 §7, plus the refill law.

Datasets: INTC A 20, AMD C 20 (of 20). Ratio estimate / truth; mean bias over the group, the largest |bias| of one parameter, 90 % coverage (bold below 0.8), the largest |z| of a parameter's bias across datasets.

| Check | INTC A bias | max | cov. 90 | max \|z\| | AMD C bias | max | cov. 90 | max \|z\| |
|---|---|---|---|---|---|---|---|---|
| at-best rate h_B · r, 8 top cells per side | +0.03 % | 0.2 % | 0.81 | 1.8 | +0.41 % | 1.1 % | **0.77** | 5.0 |
| behind-best rate h_P · g, 8 top cells per side | -3.79 % | 14.7 % | **0.51** | 27.8 | -0.12 % | 3.4 % | **0.72** | 21.8 |
| at-best expected cancels, cells ≥ 200 | -0.34 % | 0.4 % | **0.07** | 15.6 | +0.38 % | 0.4 % | **0.12** | 16.5 |
| behind-best expected cancels, cells ≥ 200 | +0.01 % | 0.0 % | 0.90 | 1.2 | -0.02 % | 0.0 % | 0.88 | 2.4 |
| replace probability by location (3 per side) | -0.00 % | 0.2 % | 0.80 | 1.9 | -1.30 % | 3.0 % | **0.26** | 27.5 |
| refill probability (2 kinds × 2 openers) | +2.47 % | 6.5 % | **0.33** | 23.0 | – | – | – | – |
| refill median latent delay (2 kinds × 2 openers) | -9.54 % | 40.1 % | **0.31** | 175.0 | – | – | – | – |
| children per parent (6 parent types) | +0.41 % | 1.9 % | – | 32.0 | -0.50 % | 1.5 % | – | 21.2 |
| α, 8 largest cells | -0.02 % | 0.9 % | – | 9.3 | -1.15 % | 4.7 % | – | 33.1 |
| spectral radius | +0.47 % | 0.5 % | – | 5.1 | -0.44 % | 0.4 % | – | 20.6 |

* **Point estimates are good.** Rates, expected counts, replace marks and the excitation (children per parent, the
  largest α, spectral radius) are recovered with a mean bias of at most 1.3 % per group. The excitation is better than in
  increment 3 (−1.4 … −4.7 % there). Increment 3 ran 10 datasets of era A only, so the cause is not isolated.
* **The capped prior fixed most of INTC's behind-best shrinkage, but not all.** The mean bias is −3.8 % (increment 3,
  plain prior: −15.4 %). 7 of the 16 busiest behind-best cells have coverage below 0.5 (0.00–0.45);
  the largest cell bias is 14.7 %. a₀ = 3 was chosen on held-out likelihood, not on recovery; a smaller cap
  would shrink less. The cause by cell is not diagnosed here.
* **The intervals are too narrow.**
  * The clearest case is the at-best expected cancel count. Its |bias| is only 0.3–0.4 %, but its coverage is
    0.07–0.12. The day-block bootstrap with 10 days understates the estimator's spread across datasets.
  * All groups below 0.8: INTC A: behind-best rate 0.51, at-best counts 0.07, refill probability 0.33, refill delay 0.31; AMD C: at-best rate 0.77, behind-best rate 0.72, at-best counts 0.12, replace marks 0.26.
  * The factor by which the bootstrap half-widths would have to grow to reach 0.9 coverage: INTC A: at-best rate 1.40×, behind-best rate 3.95×, at-best counts 4.05×, replace marks 1.55×, refill probability 3.70×, refill delay 31.55×; AMD C: at-best rate 1.55×, behind-best rate 1.75×, at-best counts 3.25×, behind-best counts 1.05×, replace marks 5.05×.
  * Under the EXP-2a rule (coverage < 0.8 or |bias| > 2 SE), these groups are **not identified with calibrated
    uncertainty**. Their point estimates are usable; their bootstrap intervals are not.
* **The refill law (INTC A) is the weakest part.**
  * The refill probability is +2.5 % on average, up to 6.5 % for one of the four kind × opener pairs.
  * The median latent delay is −9.5 % on average, up to 40.1 % for one pair.
  * Coverage 0.34 (probability) and 0.31 (delay). The cause is not diagnosed; a refill estimator that recovers its own synthetic truth is a
    prerequisite for using the refill parameters.

## 6. Agent recovery (EXP-2a S4, `runs/stage7_inc10/abm_recovery.json`)

* **Design.** The truth x* is the calibrated labc fit of fold 0:
  * INTC A: Experiment 13, wide bounds, 6 calibration days.
  * AMD C: Experiment 12, default bounds, 4 days.
* **Datasets.** Dataset j simulates x* on every calibration day with seeds disjoint from the calibration's. Its mean
  moments are the target, and the weights are 1 / their variance across days.
* **Estimation.** The same CMA-ES as the calibration (population 8, 16 generations, the same candidate seeds).
* **Size.** 5 datasets per stock-era. The bootstrap intervals of S6 would need ≥ 200 calibrations per dataset and
  are not run.
* **Two numbers per dataset.** J(x̂) is the objective at the estimate. J(x*) is the objective at the truth with the
  candidates' seeds, which is the noise floor of J.

**INTC A** (5 datasets, 6 days, bounds wide; median J(x̂) 0.78, J(x*) 0.62; x̂ below x* in 3 of 5)

| Parameter | Truth | Bias (log) | RMSE (log) | e^RMSE | z | Share at a bound | Identified |
|---|---|---|---|---|---|---|---|
| scale_add | 0.1 | +0.00 | 0.00 | 1.00 | – | 1.00 | yes |
| scale_mkt | 2.5 | +0.00 | 0.00 | 1.00 | – | 1.00 | yes |
| mm_gamma | 0.1228 | -0.15 | 2.50 | 12.14 | -0.1 | 0.40 | **no** |
| mm_kappa | 0.4651 | -0.39 | 1.23 | 3.43 | -0.7 | 0.20 | **no** |
| lb_rate | 0.0001709 | +0.87 | 0.92 | 2.50 | +6.3 | 0.00 | **no** |
| lb_size_min | 7263 | -2.07 | 2.18 | 8.81 | -6.0 | 0.00 | **no** |
| lb_participation | 0.6 | -2.43 | 3.18 | 24.11 | -2.4 | 0.40 | **no** |

**AMD C** (5 datasets, 4 days, bounds default; median J(x̂) 0.66, J(x*) 9.76; x̂ below x* in 4 of 5)

| Parameter | Truth | Bias (log) | RMSE (log) | e^RMSE | z | Share at a bound | Identified |
|---|---|---|---|---|---|---|---|
| scale_add | 0.3 | +0.16 | 0.35 | 1.42 | +1.0 | 0.80 | yes |
| scale_mkt | 1.5 | +0.00 | 0.00 | 1.00 | – | 1.00 | yes |
| mm_gamma | 0.2663 | -1.34 | 1.52 | 4.58 | -3.8 | 0.00 | **no** |
| mm_kappa | 0.2 | +0.00 | 0.00 | 1.00 | – | 1.00 | yes |
| lb_rate | 0.01667 | -0.09 | 0.15 | 1.16 | -1.6 | 0.60 | yes |
| lb_size_min | 4.516e+04 | -0.36 | 0.52 | 1.68 | -1.9 | 0.40 | **no** |
| lb_participation | 0.3 | -0.16 | 0.36 | 1.43 | -1.0 | 0.80 | yes |

* **The calibrated truths sit mostly at their bounds.** INTC A: 3 of 7 (scale_add 0.1, scale_mkt 2.5,
  lb_participation 0.6). AMD C: 5 of 7 (scale_add 0.3, scale_mkt 1.5, mm_kappa 0.2, lb_rate 1/60 s⁻¹,
  lb_participation 0.3). That is the structure warning of DR-14 (V-CAL-3).
* **The agent parameters are not identified by the 13 moments.**
  * **No parameter strictly inside its bounds is recovered.** INTC mm_gamma, mm_kappa, lb_rate and lb_size_min, and
    AMD mm_gamma and lb_size_min, miss by a factor of e^RMSE ≈ 1.7–12. The biases of INTC lb_rate and lb_size_min
    and of AMD mm_gamma are beyond 2 SE.
  * Every parameter that passes the rule is at a bound in the truth. These are INTC scale_add and scale_mkt, and all
    five bound-pinned parameters of AMD C. They come back because CMA-ES clips to the box and the moments push
    against the same bound.
  * A bound-pinned parameter can still fail: INTC lb_participation (truth 0.6, the upper bound) comes back off by up
    to 24× (bias beyond 2 SE).
* **The objective cannot tell x̂ from x*.**
  * On INTC, J(x̂) and J(x*) are both 0.3–1.0, and x̂ is lower in 3 of 5 datasets.
  * On AMD C, J(x*) is 10–29 in three of five datasets, while J(x̂) is 0.1–2.6, and x̂ is lower in 4 of 5. With
    4 days, the simulation noise of the truth's own moments exceeds what the estimate needs to match. The fit
    chases the candidates' seeds.
  * Different agent parameters therefore produce the same moments within the noise. These are the flat directions
    that showed up in the real calibrations as large fold-to-fold swings and scale_add at its lower bound.
* **Reading.** The agent layer is a moment-matching device, not a set of interpretable parameters.

## 7. Gate G7

| Criterion (`implementation_roadmap.md`, S7) | Result | Met |
|---|---|---|
| No runaways | 0 runaway windows in 304 runs; largest 2.70× | **Yes** |
| EXP-2a coverage ≥ 0.8 for identified groups | Background, ≥ 0.8: INTC A: at-best rate 0.81, behind-best counts 0.90, replace marks 0.80; AMD C: behind-best counts 0.88. Below 0.8: INTC A: behind-best rate 0.51, at-best counts 0.07, refill probability 0.33, refill delay 0.31; AMD C: at-best rate 0.77, behind-best rate 0.72, at-best counts 0.12, replace marks 0.26. Agents: not identified | **No** (documented) |
| Tier A pass on development data for the selected model | Selected 38 / 64; background alone 51 / 64; AMD C and NVDA C weakest | **Partly** |

* **G7 is not met as written.** It is close to the standard the protocol allows: "failing groups are treated as
  unidentified (simulated moments, documented ranges)". The failures are documented here, not hidden.
* **No tuning was done to pass the gate.** The selection rule and the recovery design were fixed before the results
  (`price_formation.md` §5).

## 8. What this means, and a recommendation

* **The background is the credible part of the simulator.**
  * Its parameters are recovered with a mean bias of at most 1.3 % per group (behind-best INTC and refill
    excepted).
  * It passes 51 of 64 Tier A cells and has no runaways.
  * For microstructure and fill studies (queue position, fill probability, order-flow statistics), use the
    background alone.
* **The agent layer improves price paths but is not interpretable.**
  * It lowers the held-out moment error over the 13 moments (J 4.43 → 2.84), which include volatility, mid changes
    and the spread.
  * Its parameters are not identified, and it costs order-flow fidelity on two era-C stocks.
  * Use it where price dynamics matter (volatility, impact paths), with the stated limitation that its parameters
    have no economic reading.
* **Intervals.** Report background parameter uncertainty from the spread across synthetic datasets, not from the
  day-block bootstrap. Equivalently, inflate the bootstrap half-widths by the factor that restores 0.9 coverage
  (§5: INTC A: at-best rate 1.40×, behind-best rate 3.95×, at-best counts 4.05×, replace marks 1.55×, refill probability 3.70×, refill delay 31.55×; AMD C: at-best rate 1.55×, behind-best rate 1.75×, at-best counts 3.25×, behind-best counts 1.05×, replace marks 5.05×).
* **Decision (taken by the user, 9 Dec 2026: close G7).**
  * **Close Stage 7 as "G7 passed with documented failures" and move to Stage 8.** This is the recommendation.
  * The alternative is to hold G7 open for a recovery-driven fix: a prior cap tuned on recovery, a refill estimator
    that recovers its truth, and interval inflation. That is about one increment, and it does not address agent
    identification, which the 13 moments cannot deliver.

## 9. Next

* **Stage 8** (experiments on development data) can start on the selected configuration and on the background alone.
* **Stage 9** (confirmation on frozen, unused days) remains blocked by the G4 data purchase.
* Optional, before or alongside Stage 8:
  * Interval inflation from the 40 recovery datasets.
  * A refill estimator that recovers its own synthetic truth.
  * More informative agent moments (order-size and inventory profiles) if the agent parameters are to be read.

## 10. Tests

* Rust: 102 passed, 2 ignored (`cargo test --release`). Python: 48 passed (`pytest python/tests`).
* No new tests: increment 10 adds experiment drivers only (`exp/m3_recovery.py` environment switches and refill
  groups; `exp/abm_calib.py` `recover` and `recovery-summary`), exercised end to end by the runs of this report.

## 11. Reproduce

```bash
# n65, tree /wd/users/s24124/mscl_v2_g7 (data and .venv symlinked; bin/flow-sim-g7 = musl build of dfbc4e51)
sbatch -c 8 --array=0-9 --export=ALL,TASKS=runs/stage7_inc10/abm_tasks.txt scripts/cluster/n65_g7.sh
sbatch -c 2 --array=0-39%12 --export=ALL,TASKS=runs/stage7_inc10/bg_tasks.txt scripts/cluster/n65_g7.sh
export PYTHONPATH=python
RECOV_MODEL=m3qdrx RECOV_ERA=A RECOV_SETS=20 .venv/bin/python -m mscl_v2.exp.m3_recovery analyze runs/stage7_inc10/recov_INTC_A.json INTC
RECOV_MODEL=m3qdr RECOV_ERA=C RECOV_SETS=20 .venv/bin/python -m mscl_v2.exp.m3_recovery analyze runs/stage7_inc10/recov_AMD_C.json AMD
.venv/bin/python -m mscl_v2.exp.abm_calib recovery-summary runs/stage7_inc10/abm_recovery.json \
  data/flow/abm/INTC_A_0_labc_m3qdrx_wide/recov data/flow/abm/AMD_C_0_labc/recov
```
