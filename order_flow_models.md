# Order-flow models

This is the Stage 3 deliverable: the background order-flow engine (layer L-A of DR-13).
* Mathematical details: `mathematical_models.md`.
* Estimation: `parameter_estimation.md`.
* Literature basis: `literature_survey.md` §2.

**Selection principle.** The model is chosen among a nested ladder of candidates (§5) by held-out likelihood and
closed-loop benchmark performance, preferring the simplest adequate one. It is not chosen for mathematical
sophistication.

---

## 1. What the order-flow engine must generate

At order level, on the real tick grid (DR-01, DR-02), with the empirical motivation for each:

| Component | Content | Motivation |
|---|---|---|
| Limit-order arrivals | Side, price (offset from the same-side best, in ticks; negative = inside the spread), size (integer shares), priority class (displayed, ELO, non-displayed) | EV-01 (adds ≈ half of all messages); EV-04 (small-tick placement inside wide spreads); EV-05 (discrete sizes) |
| Cancellations | Which order is cancelled, full or partial | EV-08 (fleeting orders); DR-05 |
| Replacements | Cancel + new with a new id (loses priority) or quantity-down (keeps priority) | ITCH `U` / `X` semantics |
| Marketable orders | Side, size, limit price (how far the order may walk), type (market / marketable limit / IOC) | Price formation; sweeps |
| Hidden interest | Non-displayed orders, at the touch or the midpoint | EV-02 (19–35 % of executed volume) |
| Dependence | Reaction to the book state; clustering; reaction to past signed trades | §2 |

## 2. The primary model (candidate M4)

### 2.1 Event types

The minimal set of event types is

  e ∈ {ADD, CANCEL, MKT, HADD} × {bid, ask},

* **ADD:** displayed limit add.
* **CANCEL:** full or partial cancel, or the cancel leg of a replace.
* **MKT:** marketable order.
* **HADD:** non-displayed add.

Replacements are modelled as a CANCEL followed within the same nanosecond by an ADD, with a calibrated replace
probability and price-change distribution. This keeps the type set small while reproducing ITCH `U` bursts (EV-03).

### 2.2 Intensity of the arrival processes (ADD, MKT, HADD)

```
λ_e(t) = s_e(τ(t)) · exp( θ_eᵀ M_t ) · [ μ_e(x_t) + Σ_{e'} Σ_{t_j < t, e_j = e'} φ_{e e'}(t − t_j) ]
```

| Term | Meaning |
|---|---|
| τ(t) | Time of day |
| s_e | Intraday seasonality (normalised to mean 1 over the session; a periodic spline or 5-min piecewise constant) |
| x_t | Discretised book state (§3) |
| μ_e(x) | Queue-reactive baseline [huang2015simulating; wu2019queue] |
| φ_{ee'} | Hawkes excitation kernels: sum of exponentials over a log-spaced decay grid (0.5 ms … 100 s), extending `mscl_lob/hawkes.py` [bacry2015hawkes; morariupatrichi2022state] |
| M_t | Signed-flow memory (§2.4) |

The baseline–excitation split is regularised (`parameter_estimation.md` §4) because it is poorly identified
(`mscl_lob` AUD-11).

### 2.3 Cancellations (DR-05)

Two candidate formulations; Experiments 2 and 5 select between them.

* **C1. Cox-type per-order hazard, sampled in two stages.**
  * The hazard of order i is
    ```
    h_i(t) = h_0(a_i) · exp(βᵀ z_i(t))
    ```
    where a_i is the age, and z_i holds: relative queue position, distance from the best in ticks, level size,
    imbalance, spread, and time since the last trade at the order's price.
  * The level-aggregate intensity is Σ_i h_i. Which order is cancelled is drawn with probability ∝ h_i.
  * Fleeting orders (EV-08) appear as a large h_0 at small ages.
* **C2. Competing risks.**
  * At birth each order draws a *planned lifetime* from a conditional lifetime distribution F(· | placement state).
    This is a mixture of a fleeting component (sub-ms to ms) and a patient component. The planned cancel is
    scheduled in the event kernel.
  * Independently, a *reactive* hazard h_i^R(t) = exp(β_Rᵀ z_i(t)) cancels orders when the state turns against
    them (e.g. a price move away, or the queue ahead depleting while the opposite side thins).
  * The cancel time is the minimum of the two.
  * C2 is cheaper to simulate and separates "planned" from "reactive" behaviour.
* **Shared rules.**
  * Partial cancels are a mark (fraction cancelled) on the cancel event.
  * The order-selection model decides whether cancellations happen ahead of or behind a strategy order. This is what
    moves its queue position (`queue_dynamics_and_execution.md` §3).

### 2.4 Signed-flow memory and emergent impact (DR-08)

```
M_t = Σ_{j: MKT, t_j < t} ε_j · (v_j / v̄)^ζ · K(t − t_j),     K(u) = (1 + u/τ_0)^(−β)
```

* **Meaning.** ε_j = ±1 is the aggressor side, v_j the executed size, v̄ the median marketable size. The vector
  M_t uses a small number of (τ_0, β) pairs (e.g. 2–3 time scales).
* **Effect.** M_t enters every intensity through θ_e. For example, after buy pressure:
  * ask-side ADD may fall and ask-side CANCEL rise (liquidity withdrawal on the side being consumed);
  * bid-side ADD may rise (following);
  * buy MKT may rise (herding or splitting) or fall (exhaustion).
  The signs are **estimated**, not imposed.
* **Precedent.** This is the mechanism of Noble, Rosenbaum & Souilmi [noble2026bridging], generalised to all event
  types and small-tick books.
* **Why impact emerges.** The strategy's marketable orders enter M_t exactly like any other market order (anonymity,
  AS-06). Its impact is therefore the market's estimated average reaction to flow of that size in that state. It is
  never a target. Liquidity consumption (mechanical) and state reaction (through μ_e(x)) add to it.

### 2.5 Marks

| Mark | Model | Notes |
|---|---|---|
| Price offset δ of ADD | Categorical over δ ∈ {−(s−1), …, −1, 0, 1, …, D}, conditional on (spread s, side, imbalance bin, queue-at-best bin); smoothed with a hierarchical prior across stocks of the same tick regime; tail beyond D by a power law [zovko2002power] | Small-tick names need many in-spread offsets (EV-04) |
| Size v | Discrete distribution with mass points (1, 10, 40, 50, 100, 200, 500, …) plus a smooth part; conditional on (event type, δ, queue bin, spread) [bodor2024novel] | EV-05 |
| Class | P(ELO-displayed / displayed / non-displayed \| e, δ, v) | DR-18, DR-21 |
| MKT size and limit | Size conditional on the opposite queue sizes (sweep propensity); limit = best ± k ticks with k from data (k = 0 for most) | Sweeps drive large moves |
| HADD placement | At the touch, the midpoint (for spreads ≥ 2 ticks), or one level inside; with a lifetime law as C2 | Calibrated to hidden executions (§4) |
| Replace | Probability, price change Δ (ticks), size change | ITCH `U` statistics |

## 3. Book state x_t

The state is discretised per stock, with bins chosen from training-day quantiles and the same bin edges in every
simulation:

| Variable | Bins (initial proposal) | Regime |
|---|---|---|
| Spread (ticks) | 1, 2, 3, 4–5, 6–9, ≥ 10 | Both (large-tick mostly 1–2) |
| Displayed queue at the best, each side | 6 quantile bins of shares | Both |
| Displayed queue at the 2nd–4th levels, each side | 3–4 bins (large-tick) | Large-tick [noble2026bridging] |
| Depth within k ticks of the best, each side | 4 bins (small-tick, k = 5) | Small-tick |
| L1 imbalance | 5 bins | Both |
| Last best-price change: direction, age | {up, down} × {< 10 ms, < 1 s, ≥ 1 s} | Both |

**Functional form.**
* Low-dimensional cells are estimated non-parametrically (QR tables, occupation-time MLE).
* For the full state, a log-linear (Cox-type) form with main effects and selected pairwise interactions is used
  [toke2017modelling], fitted by penalised likelihood. The choice is part of the M1–M4 ablation.

## 4. Hidden liquidity (DR-18)

* **What is observable.** Hidden executions only (LOBSTER type 5): their time, price, size and side (EV-02).
* **Calibration targets.** The hidden-add rate and placement are calibrated so that the simulated distribution of
  hidden executions matches the data:
  * the share of aggressive volume executed hidden, by state;
  * the price relative to the touch (touch vs midpoint);
  * the size;
  * the hidden-execution frequency after displayed depletion.
* **Lifetime.** The resting lifetime of hidden orders cannot be identified separately from their arrival rate. v2
  fixes it to the displayed-order lifetime law at the same price (AS-09) and reports sensitivity to ×0.5 and ×2
  (Experiment 12).

## 5. Candidate ladder (for selection and ablation, Experiment 12)

| Model | Content | Role |
|---|---|---|
| M0 | Poisson / CST: rates by distance from the best; uniform-random cancellation; unconditional sizes [cont2010stochastic; smith2003statistical]. **Implemented** (Stage 7 increment 1, `crates/mscl-flow/src/m0.rs`): distances in ticks from the *opposite* best as in CST, so adds never cross and the total add rate is state-free; whole-order cancels at a per-order rate θ_s(i); market orders walk the book | Baseline B-POI |
| M1 | Order-level QR: μ_e(x) on queue states; C1 or C2 cancellations; unconditional marks [huang2015simulating]. **Implemented** (Stage 7 increment 2, `crates/mscl-flow/src/m1.rs`, estimator `python/mscl_v2/calib/m1.py`), with C2; details in §5.1 | Baseline B-QR |
| M2 | M1 + state-dependent marks (offsets, sizes, MKT sizes) [bodor2024novel]. **As built** (Stage 7 increment 3, §5.2): M1 + a stratified proportional cancellation hazard (at the best: age baseline × position, imbalance and size factors; behind it: age baseline × distance factor; Gamma shrinkage) and replace marks by location (M2qdr); the planned state-dependent marks were built and tested, and dropped because they did not improve the closed loop | |
| M3 | M2 + Hawkes excitation (QR-Hawkes) [wu2019queue; morariupatrichi2022state]. **Implemented** (Stage 7 increment 3, §5.3): M3qdr is the candidate carried into increment 4 (out of sample 15/13 failures of 64/40 against 22/15 for M1), plain M3 (stratified hazard without covariates) the fallback | |
| **M4** | **M3 + signed-flow memory M_t** [noble2026bridging]. Deferred to increment 4 with the impact and sign-memory metrics that can judge it (no current metric measures it) | **Primary candidate** |
| M5 | M4 + metaorder population L-B (`background_agents.md`) | Long memory, persistent pressure |
| M6 | M5 + exogenous reference-price covariate (DR-22) | Only if Experiment 4 shows away-market effects |
| G | Deep generative baseline (LOBS5 / TRADES) through v2's engine | External comparison (Experiment 11) |

Seasonality s_e and hidden flow are in every model from M1 onward.

### 5.1 M1 as implemented (Stage 7 increment 2)

Each choice below is either the plan of §2–§4 or a recorded deviation from it, with the reason.

| Component | Implementation | Relation to the plan |
|---|---|---|
| Event types | ADD, MKT, HADD per side as Poisson-type arrivals; CANCEL per order (C2); replaces as a mark of a cancel | As §2.1 |
| State x | Spread bin (1, 2, 3, 4–5, 6–9, ≥ 10 ticks, or a side empty) × quintile bin of the displayed L1 bid queue × quintile bin of the ask queue: 175 cells. Quintiles are time-weighted over the stock-era's days | Subset of §3 (no imbalance or depth-within-k dimension; the L1 queues carry the imbalance). The richer state is M2's |
| Baselines μ_e(x) | Occupation-time MLE (eq. 6) jointly with seasonality and a day effect by iterative proportional fitting; cells with < 60 s or < 50 events merged (far queue, then near queue, then spread), merges logged | As `parameter_estimation.md` §3 without excitation |
| Seasonality s_e | Piecewise constant on 5-min bins from 09:45, mean 1, per type and side; day effects are estimated and not simulated | §2.2 allows 5-min piecewise constant; chosen over the spline because every bin holds ≥ 10 days of data |
| ADD offset | δ from the same-side best, categorical on [−49, D1] (D1 covers 99.5 % of adds), truncated at each add to non-crossing values δ ≥ 1 − spread; truncated-multinomial MLE | Unconditional (M1); the truncation is what makes an unconditional offset law usable at every spread |
| Sizes, MKT limit | Empirical add and executed-group sizes; MKT = IOC limit k ticks through the opposite displayed best, k from the levels consumed | As §2.5 (unconditional) |
| Replace | P(replace \| cancel of a displayed order) per side; price change Δ (ticks, + = more aggressive) by truncated MLE; same size with a probability, otherwise an add size | As §2.5 |
| C2 planned | h_P(age \| side, birth class), piecewise constant on 44 log-age bins (0, 1 µs … 10^4.5 s); birth class = offset bucket at birth (inside, 0, 1, 2–4, 5–19, ≥ 20) × born from a replace. Drawn at birth by inverting the cumulative hazard and scheduled | **Deviation:** non-parametric instead of a lognormal mixture. The fleeting and patient components are both in it, without a parametric shape; the fleeting share is read off as the mass below 1 ms |
| C2 reactive | h_R(drift bucket \| side), drift = ticks the same-side best moved away from the order since its birth (≤ −2, −1, 0, 1, 2–3, ≥ 4); h_R = 0 at drift 0, which identifies the split. Order chosen uniformly in the bucket | One covariate (drift) of the z_i(t) of §2.3; queue-position and opposite-queue effects are left to C1 / M2 |
| C2 estimation | Additive competing risks: EM over the latent cause on the exact sufficient statistics (cancels by class × age × drift; planned exposure by class × age from the lifetimes; reactive exposure by drift from the observer) | **Deviation:** the reactive part is a piecewise-constant hazard, not a Cox term, so both M-steps are closed-form |
| Hidden adds | Constant rate × the side's ADD seasonality; placement j = 0 … 5 ticks inside the same-side best (j = 0 behind the displayed queue), truncated to the spread; sizes = displayed add sizes (AS-32); lifetimes = displayed C2 law of the same birth bucket (AS-09). First-pass rate and placement from hidden executions (`calib/m1.py`) | Rate and placement are calibrated by simulated moments in increment 4 (eq. 9); midpoint pegs not modelled (GAP-8) |
| Population | Orders placed 1 … 200 ticks from the opposite best (the estimators' risk set); real orders outside it at a warm start (deep quotes, EV-12) are left resting | M0 likewise left orders beyond D alone |
| Simulation | Exact time change on one Exp(1) budget per Poisson-type event; planned cancels scheduled; wake-ups at season edges; common random numbers by event and by birth counter | **Deviation from §7:** no thinning is needed while intensities are piecewise constant; thinning (or an exact inversion of the exponential-kernel compensator) arrives with M3 |
| Warm start | The generator mirrors the replayed morning and adopts the resting population orders at 09:45 with their exact ages, birth classes and reference bests (residual planned lives from the conditional law) | — |
| Stability | Generated messages per minute against 5 × the real rate of the time of day; exceedances recorded, never capped | DR-14 |

### 5.2 M2 as built (Stage 7 increment 3)

**What was tried, in order, and kept or dropped** (local closed-loop runs on INTC and AMD, 30 Dec 2019, in sample,
`exp/m2_ablation.py`, then the out-of-sample screen; `reports/stage7_increment3.md` §2):

| Component | Result | Decision |
|---|---|---|
| Conditional ADD offsets (spread bin × own-queue bin, Dirichlet prior on M1's law, eq. 7) | Small held-out gain (+0.02–0.11 nats per add out of sample); in closed loop longer queues | Dropped (kept as option `m2m`) |
| MKT templates (real groups of the same spread × opposite-queue state, scaled to the current queue) | Sizes worse (M-OF-04 ×3–14), more price moves | Dropped (`m2m`) |
| Additive queue-reactive cancel hazard (third × level size) | Explains 7–9 % of cancels, but its hazard falls with queue size; closed loop unchanged | Replaced |
| Finer queue bins (deciles) for the arrival cells | Queues no closer | Not adopted |
| Proportional at-best modulation r(z) of M1's planned hazard (Cox) | Fixes cancel position partly; thin queues flicker | Replaced by the stratified form |
| Stratified proportional hazard at the best, z = queue third × imbalance (EV-15) | Out of sample with excitation (M3): cancel position, book shape and imbalance pass far more often; alone (M2) the closed loop is unstable on a one-tick stock (thin levels flicker without the excitation that refills them) | **Adopted** (as part of M3) |
| Gamma shrinkage of the stratified hazards to class-pooled values | Without it 35–47 % of the (class, age) cells of h_B were 0: an order there never cancels at the best (a held-out INTC day scored −122 nats per cancel) | **Adopted** |
| Own L1 size bin as a further at-best covariate (Cox main effect; EV-16) | Moderate factor (0.8 … 1.3); queue size somewhat closer in sample | Screened (M2q / M3q) |
| Distance behind the same-side best as a covariate of the away hazard (EV-16) | Strong factor (7–11 at one tick); fixes the L2 under-cancellation, but with closed-loop activity 20–30 % low it thins the near book (spread opens, AMD book shape worse in sample) | Screened (M2qd / M3qd) |
| Replace marks by location (at the best, one behind, further; EV-17) | Real replaces one tick behind are 34–43 % of cancels and move onto the best; location-blind marks made them vanish; in sample the L1 queue gets closer (INTC M3qdr 2,477 vs 2,013 real; M3q 2,929) | Screened (M2qr, M2qdr / M3qr, M3qdr) |

**Why stratification** (EV-15). Cancellation hazards by age differ in shape at the best and away from it: after a
minute an order at the best is still cancelled at 0.05–0.14 /s, an order elsewhere at 0.0003–0.003 /s. M1's single
age curve, dominated by the far more numerous deep orders, gave old orders at the best the deep orders' hazard, so they
accumulated and queues grew without bound (the closed-loop drift of increment 2).

**The cancellation hazard of M2** (C1/C2 combined; [cox1972regression] with time-varying strata and covariates):

    behind the best (d ticks):  h = h_P(age | class) · g(d) + h_R(drift)          (g ≡ 1 without the distance covariate)
    at the best:                h = h_B(age | class) · r_p(third, imbalance) · r_s(own L1 size) + h_R(drift)
                                                                                    (r_s ≡ 1 without the size covariate)

each factor with exposure-weighted mean 1; h_P and h_B MAP with Gamma priors of weight 1 order-second around their
class-pooled values ([clayton1987empirical]; an age bin with less than 1 order-second of pooled exposure borrows the next
younger bin's value). Estimated by ECM on exact sufficient statistics: cancels by class × age × drift × cell (at-best
cell or distance bin), the observer's joint exposures at the best (class × age × third × imbalance × size) and behind it
(class × age × distance), which add up to the orders' lifetimes exactly. Simulated exactly: each order keeps its
remaining Exp(1) budget; when it enters or leaves the best, its at-best cell changes or (behind the best) the best
moves, the generator charges the budget used and reschedules its planned cancel on the new curve (M1-7, M1-10). A
planned cancel beyond the representable horizon (≈ 292 years) never happens (M1-9; the unchecked conversion once wrapped
to a negative time and cancelled such orders at once).

### 5.3 M3 as built (Stage 7 increment 3)

* **Excitation** of the arrival processes ADD bid/ask and MKT buy/sell by population ADDs, CANCELs (incl. replace legs)
  and MKTs, exponential kernels on the fixed grid ω = 10⁵, 10⁴, 10³, 10², 10, 1 s⁻¹ (mean delays 10 µs … 1 s).
  **Deviations from `parameter_estimation.md` §4:** the grid reaches 10 µs, because the real bursts live there (EV-14);
  excitation is not multiplied by the seasonality; parents at the same nanosecond do not excite (mechanical pairs).
* **Estimation:** EM with branching [veen2008estimation] jointly with the queue-reactive baseline and seasonality
  (`calib/hawkes.py`), accelerated by SQUAREM [varadhan2008simple] (plain EM crawls along the ridge where an add and a
  cancel at the same instant are interchangeable parents; SQUAREM reaches the same maximum 4–8× faster); one fit per
  stock-era (800 E-steps), leave-one-day-out folds warm-started from it (200). No penalty (the spectral radius of the
  child-to-child branching is about 0.6; with the cancel pathway, add → its cancel → children, the effective branching
  is near 0.85).
* **Simulation:** exact, by the branching representation [hawkes1974cluster]. Every public population event (from the background, the
  strategy or the real warm-start stream after 09:45) draws Poisson(α) children with Exp(ω) delays, scheduled like
  planned cancels; children are arrivals with state-dependent marks at their time. A strategy's visible orders
  therefore excite the background like anyone else's (AS-06).

## 6. Small-tick versus large-tick (EV-04)

* **Large-tick** (spread mostly 1 tick): queues at the best and the next 1–3 levels carry the dynamics. QR-type
  states on queue sizes are natural, and price changes happen when a queue depletes.
* **Small-tick** (spread 4–10 ticks typical):
  * most adds land inside the spread or near it;
  * individual price levels are short-lived;
  * the relevant state is depth within k ticks and the spread.
  The same model family applies with a different state definition (§3) and a richer offset distribution.
* **Fallback.** If M4 fails the small-tick benchmark, the alternative is a *price-level-relative* model in the
  spirit of [huang2015simulating] Model III and [huang2019glosten], but without the reference-price jump. This is
  decided in Stage 3 from the EXP-2 and EXP-3 results on AMD and MSFT.

## 7. Simulation algorithm

* **Thinning.**
  * Ogata thinning [ogata1981lewis; lewis1979simulation] over the total arrival intensity.
  * Between events, intensities change only through kernel decay (non-increasing), the M_t decay (bounded), and the
    seasonality (piecewise constant on 1-min bins, so it is bounded within a bin).
  * The bound is current_total × exp(|θ|·ΔM_max) × max seasonality in the bin. This is valid because state changes
    happen only at events.
* **Cancellations.**
  * C2: planned cancels are kernel events.
  * Reactive cancels (and C1): a level-aggregate intensity in thinning, then order selection.
* **Reaction delay.** The generator reads the engine's book state at the candidate time. The default delay is 0,
  because the estimates use exchange-time states (AS-05). Experiment 12 tests delays of 10 µs to 1 ms.
* **Stability instrumentation (DR-14).** Branching spectral radius < 1 is checked at load. Event rates are monitored
  against 5× the real rate for the time of day. Runaways are recorded as failures (V-05). No caps are applied
  silently.

## 8. Selection criteria (Stage 3 gate G3)

A candidate is adopted only if it passes all five steps, in order:

1. **Held-out likelihood.**
   * Measure: per-event log-likelihood on tuning days, by event type.
   * Comparison: day-clustered paired differences between candidates, in the spirit of [diebold1995comparing].
   * Rule: an extra component must improve the held-out likelihood with its day-block bootstrap CI excluding 0.
2. **Goodness of fit.** Time-rescaled residuals of each event type are compared with Exp(1) [brown2002time;
   ogata1988statistical]: KS distance per day, against a parametric-bootstrap reference.
3. **Closed-loop benchmark.**
   * Method: simulate through the engine in M4 (warm start), then compute the R2R pass rate across the Experiment
     2–3 metrics (`benchmark_design.md`).
   * Rule: the selected model is the simplest whose pass rate is not significantly below the best candidate's.
4. **Stability.** No runaway in 1,000 simulated session-days. The stationary state distribution has to match the
   empirical occupation (Experiment 3).
5. **Execution check.** The Experiment 5 execution-fidelity metrics must not degrade relative to the next-simpler
   model.

## 9. Known risks and mitigations

| Risk | Mitigation |
|---|---|
| Baseline vs branching identifiability (AUD-11) | Penalised likelihood; fixed decay grid; branching prior from multi-day pooled fits; closed-loop check |
| Double counting of state dependence and excitation | Ablation M2 vs M3; compare excitation kernels with and without state |
| Non-stationarity across days and eras | Per-period parameter sets; robustness across periods (Experiment 10); calibration within era (`mscl_lob` §6.17 lesson) |
| High-dimensional small-tick placement | Hierarchical pooling across stocks of the same tick regime; held-out likelihood |
| Hidden liquidity unidentifiable | AS-09; sensitivity analysis |
| Feedback M_t mixes information and reaction | AS-06 (anonymity): the background reacts to the strategy as to average flow of that size and state. This cannot be tested without proprietary metaorder data (`calibration_methodology.md` §6) |
| Engine changes the generated flow [jericevich2021simulation] | Closed-loop calibration diagnostics (`calibration_methodology.md` §5) |
