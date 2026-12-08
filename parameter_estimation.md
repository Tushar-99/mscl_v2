# Parameter estimation

Estimators for every component in `order_flow_models.md`, with identification notes, regularisation and uncertainty.
Equation numbers refer to `mathematical_models.md`.

## 1. Overview

| Component | Estimator | Implementation |
|---|---|---|
| Seasonality s_e | Penalised Poisson spline | statsmodels / own |
| QR baselines μ_e(x) | Occupation-time MLE inside EM | Port of `mscl_lob/hawkes.py` EM (numba), extended to state cells |
| Hawkes kernels α^m | EM with fixed decays, penalised | Same |
| Flow memory θ_e, (τ_r, β_r) | MLE; profile likelihood over a grid of (τ_r, β_r) | Own (numba / Rust) |
| Marks | Hierarchical categorical MLE (eq. 7) | numpy / pandas |
| Cancels C1 | Cox partial likelihood, time-varying covariates | lifelines or own (large-data) |
| Cancels C2 | EM over latent cause (planned vs reactive) | Own |
| Hidden, L-B, L-C | Simulated moments (eq. 13) | Simulator + surrogate optimiser |
| Uncertainty | Day-block bootstrap of the full chain | Cluster arrays (n65) |

All estimators run on the event tables of `data_requirements.md` §3 (step 3–5 outputs). Order-level covariates (age,
queue position, distance) are computed exactly from the reconstructed MBO book.

## 2. Seasonality

* For each event type e, events are counted in 1-min bins τ_b over all calibration days.
* Fit log E[N_e(day, b)] = log(Δ) + f_e(τ_b) + u_{e,day}. Here f_e is a cyclic penalised B-spline (penalty chosen by
  generalised cross-validation), and u_{e,day} is a day effect that absorbs the day's overall activity.
* s_e(τ) = exp(f_e(τ)), normalised to mean 1.
* **Identification note.** Seasonality and the state-dependent baselines are fitted jointly in the EM of §3: the
  exposure for μ_e uses s_e. Otherwise the opening-hour state mix (wide spreads) would be confounded with
  time-of-day activity.
* **Implemented for M1** (Stage 7 increment 2, `calib/m1.py`): 5-min piecewise-constant f_e (72 bins, 09:45–15:45)
  instead of the spline, fitted jointly with μ_e(c) and u_{e,day} by iterative proportional fitting on the exact
  occupation times T(day, cell, bin); there is no excitation yet, so this is the full MLE.

## 3. Queue-reactive baselines

**State cells.**
* Bins are as in `order_flow_models.md` §3, with edges from calibration-day quantiles, fixed thereafter.
* **Minimum-exposure rule.** A cell with less than 60 s of total exposure, or fewer than 50 events of type e, is
  merged with its nearest neighbour along the least important dimension. Merges are logged.
* Unlike `mscl_lob` (`profiles._qr_table`, which set sparse cells to 1), no cell is defaulted silently.

**EM with branching.**
* E-step: each event k of type e gets a responsibility
  ```
  π_k^0 = s_e μ_e(x) / λ_e(t_k)                         (baseline)
  π_k^{j,m} = s_e α^m_{e e_j} ω_m e^{−ω_m(t_k − t_j)} / λ_e(t_k)   (parent j)
  ```
  The parent sum is computed recursively by decay m (as in `mscl_lob` `_x_and_bounds`).
* M-step:
  ```
  μ_e(c) = Σ_{k: e_k=e, x=c} π_k^0 / ∫ 1{x_t=c} s_e dt
  α^m_{ee'} = Σ responsibilities to parents of type e' via decay m / N_{e'}
  ```
* Convergence: relative log-likelihood change < 1e-7, or 300 iterations.

**Log-linear alternative** (needed for high-dimensional small-tick states).
* Replace the cell M-step by a weighted Poisson GLM: responses = baseline responsibilities, offset = exposure × s_e,
  covariates = main effects + selected interactions, with L2 penalty.
* Interactions are selected by held-out likelihood on tuning days (forward selection, at most 10 pairs per event
  type).

## 4. Hawkes kernels

* **Decay grid.** ω ∈ {2000, 100, 5, 0.25, 0.01} s⁻¹ (half-lives about 0.35 ms, 7 ms, 0.14 s, 2.8 s, 69 s), fixed.
  The choice is checked against non-parametric kernel shapes [bacry2016estimation] on a subset of days.
* **Penalty.** Group-L1 on α_{ee'} = (α^m_{ee'})_m, for sparse type pairs. The penalty is chosen by held-out
  likelihood.
* **Baseline / branching identifiability** (`mscl_lob` AUD-11).
  * Kernels are estimated on pooled calibration days (one α per stock), not per window.
  * Window-level variation is carried by intensity scales only (§9 of `calibration_methodology.md`).
  * The ratio of total excitation to the baseline is checked in closed loop (S2).
* **Stability.** ρ(Γ) is computed. If ρ(Γ) > 0.95, the fit is flagged. It is not capped silently; the penalty is
  raised and the change reported (DR-14).
* **Marks in excitation.** Optional size-weighted increments (v/v̄)^ζ for MKT events, tested in ablation.
* **Implemented for M3** (Stage 7 increment 3, `calib/hawkes.py`): grid ω = 10⁵ … 1 s⁻¹ (EV-14 needs 10 µs), no penalty
  (spectral radius ≈ 0.6 on the development fits), EM jointly with the occupation-time baseline; one fit per stock-era
  and warm-started leave-one-day-out folds; numba E-step in parallel over days (one exp per decay and gap, α
  denominators computed once per day: 2.9× faster than the first version, identical bit for bit).
  **Convergence (deviation from the rule above).** Plain EM gains < 0.01 nats per iteration long before the excitation's
  split between add and cancel parents settles (an add and a cancel at the same instant are interchangeable parents):
  a recovery refit stopped at 400 iterations put 3–6 % of the cancel parents' children on the add parents. The fits use
  SQUAREM (scheme S3, extrapolation on log θ, monotone fallback) [varadhan2008simple], which reaches the plain-EM limit
  (3,200 iterations) in 400–800 E-steps: 800 for the all-days fit, 200 for each warm-started fold.

## 5. Flow memory

* M_t^(r) is computed from all marketable orders (eq. 4), with (τ_r, β_r) on a grid:
  τ ∈ {0.1, 1, 10, 100} s; β ∈ {0.2, 0.4, 0.6}; R = 2 components chosen by held-out likelihood.
* θ_e is estimated jointly with the other intensity parameters by maximising (1). The factor exp(θᵀM) enters the
  E-step responsibilities, and θ is updated by a Newton step in the M-step (generalised EM).
* **Reported:**
  * θ_e with CIs;
  * the implied reaction of each event type to a unit buy-pressure shock;
  * a placebo test, where M_t is built from time-shifted trade signs (shift ≥ 1 day). The placebo θ must not be
    significant.

## 6. Marks

| Mark | Conditioning z | Estimator | Pooling |
|---|---|---|---|
| ADD price offset δ | spread bin × imbalance bin × queue-at-best bin × side | Categorical over δ ∈ [−(s−1), D] with Dirichlet smoothing (eq. 7); tail beyond D by Hill-estimated power law | Across stocks of the same tick regime (κ by held-out LL) |
| ADD size v | event type × δ bucket × queue bin × spread bin | Atom weights + discretised lognormal remainder | Same |
| Class | event type × δ × size bucket | Categorical (displayed / non-displayed; ELO probability from the DR-21 analysis) | Per stock |
| MKT size | opposite depth bins (L1, within 5 ticks) × spread bin | Atom + lognormal mixture | Per stock |
| MKT limit (levels allowed to walk) | size bucket × spread | Categorical | Per stock |
| Replace | event-state | P(replace \| cancel), Δprice categorical, size ratio | Per stock |
| Partial-cancel fraction | queue position bucket | Beta-mixture | Pooled |

## 7. Cancellations

**Data construction.** For every order: birth state, age path, and time-varying covariates at each event that
changes them:
* relative position u_i;
* displayed volume ahead A_i;
* distance from the best d_i;
* level size;
* imbalance;
* spread;
* time since the last trade at its price.

The end is a cancellation (event), an execution (censored) or the session end (censored).

**C1.**
* Cox partial likelihood with time-varying covariates, stratified by side and tick regime.
* The baseline hazard h_0(age) uses a Breslow estimator on log-age bins (1 µs … 1 h).
* Large data: subsample risk sets (nested case-control sampling with known weights), validated against the full
  likelihood on one day.

**C2.**
* EM over the latent cause:
  * E-step: the posterior that a cancellation was planned vs reactive;
  * M-step: a lognormal mixture for planned lifetimes (conditional on birth-state bins), and a Cox model for the
    reactive hazard.
* Initialisation: fleeting share from the < 1 ms mass (EV-08).

**C2 as implemented for M1** (Stage 7 increment 2, `calib/m1.py`; `order_flow_models.md` §5.1).
* Hazard h_P(age bin | side, birth class) + h_R(drift bucket | side), both piecewise constant, h_R = 0 at drift 0.
* Because the hazard is additive and piecewise constant, the likelihood needs only cancels by (class, age bin, drift
  bucket) and the two marginal exposures: by (class, age bin) from the lifetimes, by drift from the observer.
* EM over the latent cause; both M-steps are counts / exposure. Recovery: `tests/test_m1.py` PM1-3 (synthetic) and
  `exp/m1_recovery.py` (through the engine).

**Stratified form for M2** (Stage 7 increment 3; EV-15, EV-16): behind the best h_P(age | class) · g(distance bin) (g ≡ 1
unless the distance covariate is used); at the best a separate age baseline h_B(age | class) × r_p(queue third ×
imbalance) × r_s(own L1 size bin) (r_s ≡ 1 unless the size covariate is used); each factor of exposure-weighted mean 1;
ECM with the observer's joint exposures at the best (class × age × third × imbalance × size) and behind it (class × age
× distance). h_P and h_B are MAP with Gamma priors of weight 1 order-second around their class-pooled values (empty
cells would otherwise get a zero hazard).

**Selection (DR-05).** C1 vs C2 by held-out partial likelihood. Then, decisively, by queue-advance curves against
exact replay (Experiment 5).

## 8. Simulated-moment components

Defined in `calibration_methodology.md` §8 (hidden flow, L-B, L-C). The moment vectors, weighting and optimiser are
given there.

## 9. Parameter uncertainty

* **Day-block bootstrap of the whole chain** (S1–S5 in `calibration_methodology.md` §4):
  * resample calibration days with replacement (blocks = days; moving blocks of 5 days if day-to-day dependence is
    detected in the seasonal residuals);
  * B ≥ 200;
  * S3–S4 are warm-started from ψ* with a reduced budget.
* **Output.** Draws {ψ*^(b)}. The marginal 90 % intervals are reported per parameter.
* **Propagation.** Every strategy evaluation is run over K ≥ 20 parameter draws × seeds, and between-draw variance is
  reported separately from seed variance (`strategy_testing.md` §5).
* **Coverage check.** Experiment 2a (`calibration_methodology.md` §10).

## 10. Model-selection statistics

| Statistic | Definition | Use |
|---|---|---|
| Held-out log-likelihood per event | (1) on tuning days, per event type | Primary selection |
| Paired comparison | Day-level differences ΔLL_d between models; mean and day-block bootstrap CI; DM-type test [diebold1995comparing] | Is a component worth adding? |
| Time-rescaling KS | KS of rescaled inter-event times vs Exp(1) per type and day; reference distribution by parametric bootstrap [brown2002time] | Goodness of fit |
| AIC / BIC | Tie-breakers only | Parsimony |
| Closed-loop R2R pass rate | `benchmark_design.md` | Final selection |

## 11. Practical notes

* **Numerics.** Log-sum-exp in responsibilities. Compensator integrals in closed form (eq. 5); Gauss–Legendre only
  where exp(θᵀM) varies.
* **Compute.** One EM iteration is linear in events × decays × active parent types. With 2–8 M events per stock-day
  and 5 decays, a 40-day calibration is about 10⁹ operations per iteration, so EM fits run as n65 array jobs, one per
  stock.
* **Reproducibility.** Estimators are deterministic given the data and the seed (for bootstrap / subsampling). Outputs
  are written with the calibration record (`calibration_methodology.md` §11).
