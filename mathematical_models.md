# Mathematical models

This document is the reference for every formula used in MSCL v2. The other documents give the reasons for each
choice; this one gives the precise definitions.

## 0. Notation

| Symbol | Meaning |
|---|---|
| t ∈ [0, T] | Exchange time (integer ns in code; real-valued here) |
| e ∈ E | Event type (`order_flow_models.md` §2.1), E = {ADD, CANCEL, MKT, HADD} × {b, a} |
| N_e(t) | Counting process of type-e events; t_k, e_k, ξ_k: time, type and mark of the k-th event |
| 𝓕_t | History (all events and book states up to t) |
| x_t | Discretised book state (càdlàg, piecewise constant between events) |
| b_t, a_t, m_t, s_t | Best bid, best ask, mid, spread (ticks) |
| q^b_t(d), q^a_t(d) | Displayed volume at distance d ticks from the same-side best |
| τ(t) | Time of day |
| ε_j, v_j | Sign (+1 buy) and size of the j-th marketable order |

## 1. Marked point-process likelihood

For intensities λ_e(t | 𝓕_{t−}) and mark densities p(ξ | e, 𝓕_{t−}):

```
log L = Σ_k [ log λ_{e_k}(t_k) + log p(ξ_k | e_k, 𝓕_{t_k−}) ] − Σ_e ∫_0^T λ_e(t) dt          (1)
```

The mark term separates from the intensity term, so marks are estimated independently (§5).

## 2. Intensity of the primary model (M4)

```
λ_e(t) = s_e(τ(t)) · exp(θ_eᵀ M_t) · [ μ_e(x_t) + Σ_{e'} Σ_m α^m_{e e'} ω_m R_{e',m}(t) ]            (2)
R_{e',m}(t) = Σ_{t_k < t, e_k = e'} exp(−ω_m (t − t_k))                                            (3)
```

**Kernel and recursion.**
* φ_{ee'}(u) = Σ_m α^m_{ee'} ω_m e^{−ω_m u} has L1 norm ‖φ_{ee'}‖ = Σ_m α^m_{ee'}.
* The decay grid {ω_m} is fixed and log-spaced (e.g. 2000, 100, 5, 0.25, 0.01 s⁻¹, covering ms to minutes).
* Between events, R_{e',m}(t) = R_{e',m}(t_k) e^{−ω_m (t − t_k)}. At a type-e' event, R_{e',m} increases by 1 (or by a
  mark-dependent weight, e.g. (v/v̄)^ζ).

**Seasonality.** s_e(τ) is piecewise constant on 1-min bins (smoothed), or a periodic B-spline, normalised so that
(1/T)∫ s_e = 1.

**Signed-flow memory.**
```
M_t^(r) = Σ_{j: t_j < t} ε_j (v_j / v̄)^ζ K_r(t − t_j),   K_r(u) = (1 + u/τ_r)^(−β_r),   r = 1..R  (4)
```
* Each power-law K_r is approximated by a sum of exponentials (fitted once, relative error < 1 % on [1 ms, 1 h]), so
  M_t updates in O(1) per event.
* θ_e ∈ ℝ^R is estimated. Its sign pattern is reported, not imposed.

**Stability (DR-14).**
* Let Γ = [‖φ_{ee'}‖] be the branching matrix. A sufficient condition for non-explosion is
  ρ(Γ) · sup_t s_e(τ) · sup exp(θ_eᵀ M) < 1 over the reachable range.
* In practice:
  * ρ(Γ) is checked at load (< 0.95);
  * exp(θᵀM) is monitored in simulation, with the excursion range recorded;
  * a runaway (event rate > 5× the real rate for the time of day, sustained for 60 s) is a recorded failure, not a
    clamp.

## 3. Compensator and closed-form likelihood

* Over an interval (t_k, t_{k+1}) with no events, x_t and the seasonality bin are constant (or split at bin edges).
* M_t and R_{·,m} decay deterministically, so ∫ λ_e dt has a closed form when θ_e = 0:
```
∫_{t_k}^{t_{k+1}} λ_e dt = s_e Δ μ_e(x) + s_e Σ_{e',m} α^m_{ee'} R_{e',m}(t_k)(1 − e^{−ω_m Δ}),     Δ = t_{k+1} − t_k   (5)
```
* With θ_e ≠ 0, the factor exp(θ_eᵀM_t) varies smoothly within the interval. It is integrated by Gauss–Legendre on
  the interval (3–5 nodes); intervals are short (median sub-ms, EV-01).

## 4. Queue-reactive baseline: occupation-time estimator

* With μ_e(x) piecewise constant over cells c, no excitation and s_e ≡ 1, (1) gives the MLE
  ```
  μ̂_e(c) = N_e(c) / T(c),    T(c) = time spent in cell c                                            (6)
  ```
  [huang2015simulating].
* With excitation and seasonality, (6) is the M-step of an EM algorithm in which each event is attributed to the
  baseline or to a parent event with posterior probabilities (the branching structure). The baseline's "exposure" is
  ∫_{x_t ∈ c} s_e(τ(t)) dt.
* **Log-linear alternative** (high-dimensional state):
  log μ_e(x) = β_{e,0} + Σ_j f_{e,j}(x_j) + Σ_{(j,l) ∈ S} f_{e,jl}(x_j, x_l), fitted by penalised Poisson regression
  on the exposure-weighted cells [toke2017modelling].

## 5. Marks

* **Discrete categorical marks** (price offset δ, size atoms, class), conditional on a mark-state z, with
  hierarchical shrinkage towards a pooled estimate:
  ```
  p̂(ξ = j | z) = (n_{zj} + κ p̂_pool(j | z_pool)) / (n_z + κ)                                         (7)
  ```
  * z_pool is a coarser state, or the pooled estimate across stocks of the same tick regime.
  * κ is chosen by held-out log-likelihood.
* **Sizes** follow a mixture: P(v = a_r) = w_r on atoms a_r ∈ {1, 10, 40, 50, 100, 200, 300, 500, 1000, …}, plus a
  discretised lognormal for the remainder. All weights are conditional on z.
* **Tail of placement depth.** P(δ > d) ∝ d^(−ν) beyond D ticks [zovko2002power], with ν estimated by the Hill
  estimator on training days.

## 6. Cancellation models

**Censoring rule.** In the data, an order's lifetime ends in cancellation (event), full execution (censoring for the
cancellation hazard) or the end of the session (censoring).

**C1 (Cox-type).**
```
h_i(t) = h_0(a_i(t)) exp(βᵀ z_i(t))                                                                 (8)
```
* β is estimated by partial likelihood with time-varying covariates [cox1972regression].
* h_0 is estimated by the Breslow estimator on a log-spaced age grid.
* Simulation: the aggregate intensity at a level is Σ_i h_i. The cancelled order is chosen with probability
  h_i / Σ_j h_j.

**C2 (competing risks).**
* Planned lifetime A_i ~ F(· | z_i(t_birth)), with
  ```
  F = w(z) F_fleet + (1 − w(z)) F_pat
  ```
  as a lognormal mixture.
* Reactive hazard h^R_i(t) = exp(β_Rᵀ z_i(t)).
* Cancel time = min(t_birth + A_i, first event of the reactive hazard).
* The likelihood combines a mixture-survival term for planned cancels with a Cox term for the reactive ones. The two
  are separated by an EM over latent cancellation causes.

**Partial cancels.** A mark ρ ∈ (0, 1), the fraction cancelled, with a discrete-continuous distribution.

## 7. Hidden liquidity

* HADD events follow (2) with their own parameters. Placement δ_H ∈ {touch, midpoint (if s ≥ 2), one tick inside};
  lifetime as in §6 with C2 parameters copied from displayed orders at the same δ (AS-09).
* **Calibration target.** The share of marketable volume executed against hidden interest, by state z, and the
  distribution of hidden execution prices relative to the touch:
  ```
  min_{ψ_H}  D( P_sim(hidden share, hidden price offset | z; ψ_H) , P_real(· | z) )                    (9)
  ```
  This is solved by simulated moments (§12), because hidden resting volume is unobserved.

## 8. Metaorder population (L-B)

* Arrivals follow a Poisson process with rate ν_B s_B(τ). Size L follows a Pareto tail:
  P(L > x) = (x / L_min)^(−α), x ≥ L_min.
* LMF relation [lillo2005theory]: with independent signs and splitting into roughly constant child sizes, the
  trade-sign autocorrelation decays as
  ```
  C(ℓ) ∼ ℓ^(−γ),   γ = α − 1,   1 < α < 2                                                           (10)
  ```
* α is initialised from the γ̂ of the training days and refined jointly with π_B (§12).

## 9. Queue position and exact replay

For an order i at price p (side s), entered at sequence s_i (`queue_dynamics_and_execution.md` §1):
```
A_i(t) = A_i(t_0) − X^{ahead}(t_0, t] − C^{ahead}(t_0, t] + J^{above}(t_0, t]                        (11)
filled_i(t) = min( Q, [X^{p}(t_0, t] − A_i(t_0) + C^{ahead}(t_0, t] − J^{above}(t_0, t]]⁺ + X^{through}(t_0, t] )
```
* X^{ahead}: executions against orders ahead;
* C^{ahead}: cancels ahead;
* J^{above}: arrivals in higher-priority classes (e.g. ELO);
* X^{p}: all visible executions at p on side s;
* X^{through}: executions on side s at worse prices.

The exact-replay estimator in `analysis/hypothetical_fill_probe.py` evaluates (11) on real data, identifying the
orders ahead by their real IDs.

## 10. Impact

**Pathwise CRN estimator.** For a strategy action plan π, a seed ω and a day d:
```
I_π(t; ω, d) = m^{π}(t; ω, d) − m^{∅}(t; ω, d)                                                       (12)
Î_π(t) = (1 / |Ω||D|) Σ_{ω,d} I_π(t; ω, d)
```
* The CI comes from a day-block bootstrap over d, with seeds nested within days.
* Common random numbers reduce the variance relative to independent arms. The variance ratio is reported.

**Diagnostic laws** (§5 of `price_formation.md`):
* build-up I(T)/σ_T = Y (Q/V_T)^δ, fitted by non-linear least squares on the size grid;
* decay ratio ρ_d = I(T + T_post)/I(T);
* propagator check: I(t) ≈ Σ_{j ≤ t} G(t − t_j) f(v_j), with G(u) ∝ u^(−β) [gatheral2010no].

## 11. Execution metrics

For a parent order of side ε (+1 buy), target Q, decision time t_d, arrival mid m_0 = m_{t_d}, and fills (P_k, q_k):

| Metric | Formula |
|---|---|
| Average price | P̄ = Σ P_k q_k / Σ q_k |
| Implementation shortfall [perold1988implementation] | IS = ε (P̄ − m_0)/m_0 · 10⁴ bps on the executed part + opportunity cost ε (m_T − m_0)/m_0 · (Q − Σq_k)/Q · 10⁴ + fees |
| Slippage vs arrival | ε (P_k − m_{t_k^{dec}}) per child |
| Effective spread | 2 ε (P_k − m_{t_k}) |
| Realised spread (h) | 2 ε (P_k − m_{t_k + h}) |
| Markout (h) | ε (m_{t_k + h} − P_k) |
| VWAP slippage | ε (P̄ − VWAP_[t_d, T]) |
| Completion rate | Σ q_k / Q |
| Fill probability (h) | P(T₁ ≤ h); Kaplan–Meier with censoring |

## 12. Calibration through the engine (simulated moments)

For parameters ψ not identified by likelihood (hidden flow, L-B and L-C shares, reaction delay):
```
ψ̂ = argmin_ψ ( ĝ_real − ḡ_sim(ψ) )ᵀ W ( ĝ_real − ḡ_sim(ψ) )                                          (13)
```
* ĝ is a vector of moments [mcfadden1989method; gourieroux1993indirect]. W is the inverse of the day-block bootstrap
  covariance of ĝ_real.
* ḡ_sim is averaged over S seeds with common random numbers across ψ.
* The objective is optimised by a surrogate-assisted search [lamperti2018agent] with a fixed evaluation budget, and
  the J-statistic is reported.

## 13. Fidelity statistics

**Real-to-real (R2R) reference band.**
* For a metric functional F (scalar, distribution or curve) and a distance d, the real-to-real distribution is
  ```
  D_R2R = { d(F(day_i), F(day_j)) : i ≠ j, same stock, same regime class, held-out days }
  ```
  restricted to days of comparable regime.
* A simulated statistic for day i passes at level q if d(F(sim_i), F(day_i)) ≤ Q_q(D_R2R), with q = 0.9 by default
  (`benchmark_design.md` §3).
* **Interpretation.** The simulator is no further from a real day than another real day of the same stock and regime
  typically is.

**Distances.**

| Distance | Applied to |
|---|---|
| Wasserstein-1 / KS | Univariate distributions |
| Energy distance [szekely2013energy] | Multivariate distributions |
| Signature-kernel MMD [chevyrev2022signature] | Path laws (e.g. 1-min windows of (m, s, I)) |
| L2 on curves with pointwise bootstrap bands | ACFs, response functions, fill curves |

**Equivalence.** For scalar summaries, TOST [schuirmann1987comparison] with margin = the R2R 90 % quantile.

**Dependence.** Day-block bootstrap; within-day stationary bootstrap for within-day statistics
[politis1994stationary].

**Multiplicity.** Holm within each pre-registered family [holm1979simple]. Benjamini–Hochberg for exploratory
screens [benjamini1995controlling].

## 14. Latency distributions

Shifted lognormal: L = L_min + exp(μ_L + σ_L Z), with Z ~ N(0, 1).

Load-dependent version:
```
L_t = L_min + exp(μ_L + σ_L Z) + κ · max(0, r_t − r̄)/r̄ · L_cong                                       (14)
```
where r_t is the 100-ms message rate of the venue. Parameters by profile in `queue_dynamics_and_execution.md` §5.3.
