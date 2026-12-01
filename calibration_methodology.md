# Calibration methodology

This document answers the brief's question 4: **how can the order-book dynamics and execution mechanics be calibrated
against real markets?** Estimator details are in `parameter_estimation.md`, and the data pipeline in
`data_requirements.md` §3.

## 1. Principles

1. **Likelihood where the data identify, simulation where they do not.** Order flow, marks and cancellations are
   identified by likelihood on MBO data. Hidden flow, background layers and reaction delay are calibrated by simulated
   moments, with the identification argument stated.
2. **Calibrate through the engine.** Open-loop estimates are biased once the flow runs through a matching engine in
   free simulation [jericevich2021simulation]; `mscl_lob` needed ad hoc gains (AUD-11). v2 corrects this
   systematically by indirect inference (§5), not by unlabelled gains.
3. **Nothing is tuned to make execution look good.** Execution metrics are validation targets only (§7).
4. **Uncertainty is part of the output.** Every parameter set comes with bootstrap draws, and strategy results are
   reported across draws (C-03).
5. **Frozen before confirmation.** Parameter sets are hashed and pre-registered before untouched data are used
   (`reproducibility_protocol.md`).

## 2. Data budget and splits (C-01, DR-17)

| Block | Use | Rule |
|---|---|---|
| Calibration | §4 estimation | Contiguous, one era; ≥ 40 days per stock (recommended 120) |
| Tuning | Model selection (`order_flow_models.md` §8), indirect inference, simulated moments, DR-05 choice | Later than the calibration block, same era |
| Confirmation | Frozen benchmark (Experiments 2–9) | Later still; **untouched** by any v2 analysis until the frozen run |
| Era 2 confirmation | Robustness across periods (Experiment 10) | Different era |
| Stress | Experiment 8 | Top-decile volatility days and named episodes within each block (not removed from the blocks' own analyses, but labelled) |

**Status of data on hand.**
* All 23 Nasdaq sample days have been used in `mscl_lob` analyses. Several were used as test and "fresh"
  confirmation days (`mscl_lob` REPORT §6.17–6.18).
* For v2 they are **development data**: no v2 model has been fitted on them. But they cannot serve as untouched
  confirmation for claims that build on `mscl_lob`'s conclusions.
* v2's confirmation therefore requires newly acquired days (`dataset_comparison.md` §4).

## 3. Calibration targets by component

| Component | Identified by | Method | Section |
|---|---|---|---|
| Seasonality s_e | Event counts by time of day | Penalised spline Poisson regression | `parameter_estimation.md` §2 |
| QR baselines μ_e(x) | Occupation times + event counts by state | EM with branching (§4 of `mathematical_models.md`) | §3 |
| Hawkes kernels α^m_{ee'} | Event timing | EM on a fixed decay grid, penalised | §4 |
| Flow-memory coefficients θ_e | Intensity response to past signed trades | MLE (eq. 2) | §5 |
| Marks (offset, size, class, MKT size) | Marks of observed events by state | Hierarchical categorical MLE (eq. 7) | §6 |
| Cancellation (C1 / C2) | Order lifetimes with censoring | Cox partial likelihood / EM competing risks | §7 |
| Replace behaviour | `U` messages (after T-D1) | Categorical MLE | §6 |
| Hidden flow ψ_H | Hidden executions only | Simulated moments (eq. 9) | §8 |
| L-B share π_B, tail α | Sign ACF level and exponent; aggregate rates | α from γ̂ (eq. 10), then simulated moments | §8 |
| L-C parameters | Withdrawal episodes; MPID / broker evidence | Simulated moments on stress windows + documented ranges | §8 |
| Reaction delay | Not identified separately from μ_e(x) (AS-05) | Fixed at 0; sensitivity only | — |
| Latency profiles | User logs, or assumption (AS-10) | Empirical bootstrap / parametric | — |
| Fees | Published schedules | Entered per date | — |

## 4. Stage-wise procedure

```
S1  open-loop MLE on calibration days (identified components)                ─► ψ_open
S2  closed-loop diagnostics on tuning days (simulate M4 warm starts)         ─► mismatch report
S3  indirect-inference correction of a small set of scale parameters         ─► ψ_closed
S4  simulated moments for unidentified components (hidden, L-B, L-C)         ─► ψ_full
S5  joint re-check: S2 diagnostics with ψ_full; iterate S3–S4 at most 3 times ─► ψ*
S6  day-block bootstrap of S1–S5 (B ≥ 200; S3–S4 warm-started)               ─► {ψ*^(b)}
S7  freeze: hash, pre-register, archive                                      ─► frozen parameter set
```

**Layer consistency (L-A + L-B + L-C).** When L-B or L-C are on, L-A's baselines are rescaled by
(1 − π_B, 1 − π_C) per event type and state, so that the total generated intensities match the S1 estimates. The
rescaled model is then re-checked in S2.

## 5. Closed-loop diagnostics and indirect inference

**Diagnostics (S2)** compare M4 simulations started from real book states on tuning days with the real continuation:

| Diagnostic | Real | Simulated | Mismatch indicates |
|---|---|---|---|
| State occupation (fraction of time per state cell) | Data | Simulation | Misspecified state dynamics |
| Event rates by type and time of day | Data | Simulation | Baseline or branching mis-split |
| Re-estimated parameters θ̂(sim) vs θ̂(real) with the S1 estimator | S1 on real | S1 on simulated output | Engine-induced bias [jericevich2021simulation] |
| Spread and depth distributions | Data | Simulation | Placement or cancel model |

**Indirect inference (S3)** [gourieroux1993indirect].
* The auxiliary estimator is S1 itself. For a selected low-dimensional subvector ψ_s (e.g. per-type intensity scales
  and the global branching scale), solve
  ```
  ψ̂_s = argmin ‖ θ̂_aux(real) − E_sim[ θ̂_aux(sim(ψ_s)) ] ‖²_W
  ```
  with common random numbers across ψ_s and W from the bootstrap covariance.
* The correction is **reported** with its size. A correction above a factor of 1.5 on any scale is a model-structure
  warning: S1 is revisited (e.g. a missing state variable) rather than accepting large gains (DR-14).

## 6. Market impact: what can be identified from public data

| Quantity | Identifiable from public MBO data? | Use |
|---|---|---|
| Response of mid to single events by type and size R_e(ℓ) | ✓ | Validation target (EXP-4) |
| OFI → Δm slope and its depth dependence | ✓ | Validation target (EXP-4) |
| Recovery after large observed sweeps (spread, depth, mid) | ✓ | Validation target (EXP-6) |
| Flow reaction to past signed trades (θ_e) | ✓ (as an average over anonymous flow) | Calibrated (S1) |
| Metaorder impact (square-root law, decay ratio) | ✗ (no metaorder IDs) | **External diagnostic only**; literature ranges, never fitted |
| Strategy-specific impact | ✗ | Only from the strategy's own live fills |

**Use of proprietary or user execution data, when available.**
* (a) Validation: compare simulated and realised implementation shortfall and markouts for the same schedules
  (`strategy_testing.md` §8).
* (b) Optional calibration of the flow-memory scale θ by indirect inference on those fills, in a clearly separated
  parameter set ("ψ* + user-impact adjustment"). It is never mixed into the public-data calibration.

## 7. Execution mechanics: what is calibrated and what is not

* **Engine mechanics** (priority, order types, validation) come from the exchange rules (`lob_mechanics.md`). They are
  not calibrated.
* **Fill outcomes** are never calibrated. They are validated against exact-queue replay (Experiment 5).
* **Tuning-block choices, made once:**
  * the cancel order-selection variant (C1 vs C2, DR-05);
  * the priority-class share for ELO (DR-21), from EV-07-type statistics. This is a market-structure parameter, not a
    fill tuning.
* **Latency.** Profiles are inputs: user logs or documented assumptions.

## 8. Simulated moments for unidentified components (S4)

| Component | Moments g | Weighting | Identification argument |
|---|---|---|---|
| Hidden flow ψ_H | Hidden share of aggressive volume by spread / queue bin; hidden price offset distribution; hidden-execution inter-arrival | Bootstrap covariance | Execution counts identify the product (arrival × survival). Lifetime fixed by AS-09 |
| L-B (π_B, α, participation) | Sign ACF C(ℓ) at ℓ = 1, 10, 100, 1,000 trades; run-length distribution; daily signed-volume variance | Same | LMF relation; weak for participation, so priors and sensitivity |
| L-C (q̄, σ̄, recovery) | Depth-withdrawal frequency and size in the top 1 % of 1-s volatility windows; recovery half-lives | Same | Stress windows only; documented ranges where not identified |

**Optimiser.** A Bayesian-optimisation surrogate [lamperti2018agent] with a fixed budget (e.g. 200 evaluations × 32
seeds). The J-statistic and the moment fit table are reported. Over-identification failures are recorded as model
limitations.

## 9. Regimes and parameter sets

* **Per period.** One ψ* per era block. Different eras are never pooled (`mscl_lob` §6.17: calibration transferred
  within an era, not across).
* **Per regime (for stress and robustness).**
  * Window-level (30-min) re-estimates of a small subvector (intensity scales, spread / depth levels, θ) give an
    empirical distribution of market conditions.
  * Its quantiles (e.g. low-liquidity 10 %, high-volatility 90 %) define calibrated **regime parameter sets** used by
    `stress_testing.md`. Magnitudes are therefore empirical, not arbitrary.
* **Per stock.** Pooling only through hierarchical priors on marks (eq. 7). Each stock has its own intensities.

## 10. Synthetic recovery check (Experiment 2a)

Before any real-data calibration is trusted:
1. Simulate 40 synthetic days from a known ψ through the engine.
2. Run S1–S6.
3. Report bias, RMSE and the coverage of 90 % bootstrap intervals per parameter.

**Gate.** Coverage ≥ 80 % for identified components. Otherwise the uncertainty is not credible. (`mscl_lob` found
Wald coverage ≈ 0.15 for its labels, AUD-18.)

## 11. Calibration record

Each frozen parameter set stores:
* data manifest (files, hashes, days, splits);
* code commit;
* estimator options;
* S2 diagnostics;
* the S3 correction sizes;
* the S4 moment table and J-statistic;
* bootstrap draws;
* every deviation from this document.

Records are append-only, with a SHA-256 in the pre-registration (`reproducibility_protocol.md`).
