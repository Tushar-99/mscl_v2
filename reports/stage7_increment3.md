# Stage 7, increment 3: what makes the closed loop realistic (M2, M3)

**Date:** 3 Dec 2026.

**Scope.** Increment 2 left two failures that its own model could not fix: simulated queues at the best grew far beyond
real ones, and events arrived too evenly spaced (no clustering). The plan for increment 3 was M2 (state-dependent
marks), M3 (Hawkes excitation) and M4 (flow memory). The instruction for this increment was to go ahead where the
results improve and to try something from the literature where they do not. This report says what was tried, what was
kept, and why. Every number below comes from a file in `runs/stage7_inc3/` (aggregates only).

**In one paragraph.** The planned state-dependent marks did not help and were dropped. The queue drift of
increment 2 was a cancellation problem: an order's hazard by age has a different shape at the best than away from it
(EV-15), so M2 stratifies the cancellation hazard (Cox), with Gamma shrinkage so that no cell is left at zero. M3 adds
Hawkes excitation of adds and market orders on a grid reaching 10 µs (EV-14), fitted by EM accelerated with SQUAREM.
Out of sample, M3 is the step that counts: Tier A failures 22 → 16 of 64 against M1, per-day pass rate 0.70 → 0.76,
cancel position, book shape, imbalance and L1 size failing in 4, 0, 1 and 2 cells instead of 8, 1, 1 and 4; arrivals
gain 2.8–4.1 nats per event and cancellations 0.05–0.20 nats per event on held-out days in every cell. Three
data-driven refinements followed (EV-16, EV-17): the distance behind the best as a covariate of the away hazard
(supported out of sample in every cell, +0.01 to +0.07 nats per cancel; it repairs the sweep profile, failing in 3
cells instead of 6), replace marks by location (one tick behind the best a third to two fifths of the cancels are
repricings onto the best), and the own queue size at the best (not supported out of sample). With all three, M3qdr is
the best candidate by a small margin (15/13 failures, pass rate 0.771) and is carried into increment 4, M3 being the
parsimonious fallback; the size covariate is a candidate for removal at model selection. Clustering (M-OF-03) still
fails in 7 of 8 cells, and the closed-loop event rates are not calibrated: from 0.84 to 1.9 times the real add rate and
0.88 to 2.6 times the real market-order rate across the cells, with the queue composition (age, replace-born share)
coupled to them. That is the closed-loop calibration of increment 4. Four defects were found and fixed on the way,
one of them in the generator's excitation (§9); M4 is deferred to increment 4.

## 1. What was built

| Component | Location | Content |
|---|---|---|
| Observer additions | `crates/mscl-flow/src/observe.rs` | Exposure of the population at the same-side best by birth class × age × (queue third × imbalance × own L1 size), and behind the best by birth class × age × distance (settled lazily when the side's best moves): the joint exposures of the stratified cancellation hazard. At-best plus behind-best exposure equals the orders' lifetimes exactly. All 491 symbol-days re-extracted |
| Generator | `crates/mscl-flow/src/m1.rs` | Optional components selected by the parameter file: stratified cancellation at the best (factors for position, imbalance, size) and behind it (factor for distance), with exact rescheduling of each order's planned cancel when its stratum or covariates change; replace marks by location; excitation by branching (every public population event draws Poisson children with exponential delays); the tested-and-dropped planned M2 marks |
| Tool | `flow-sim --model m0\|m1\|m2\|m3` | M2 and M3 run on the M1 generator; the model name must match the optional blocks in the parameter file |
| Estimators | `python/mscl_v2/calib/m1.py`, `calib/hawkes.py` | ECM (MAP, Gamma shrinkage) for the stratified hazard with its covariates; EM with branching for the excitation jointly with the queue-reactive baseline, accelerated by SQUAREM (numba E-step, parallel over days); held-out log-likelihood ladder |
| Drivers | `exp/m2_ablation.py`, `exp/m1_screen.py` (`prep23`), `exp/m3_recovery.py`; `scripts/cluster/n65_m3_*.sh` | In-sample ablations; leave-one-day-out fits of every variant, the ladder, the closed-loop screen, synthetic recovery |
| Tests | `tests/observe.rs` (O-3), `tests/m1.rs` (M1-7 … M1-11), `python/tests/test_m1.py` (PH-1) | Joint exposures against a brute force; compensators of the stratified hazard at and behind the best; branching against the observer's parents; events beyond the representable horizon; replace marks by location; EM recovery of a known excitation |

## 2. What was tried, and what was kept

The work went in four rounds. Each round's evidence decided the next.

### 2.1 Planned M2 marks: dropped

The planned M2 made marks state-dependent: ADD offsets by spread × own-queue bin (Dirichlet prior on M1's law,
eq. 7) and market orders from templates of real aggressor groups in the same state. In closed loop (INTC and AMD,
30 Dec 2019, in sample, two seeds; `m2_ablation.json`, distance to the real day, lower is better):

| INTC, era bins | BS-01 spread | BS-02 L1 size | BS-03 shape | BS-04 imbalance | OF-07 cancel pos. | OF-04 sizes | adds / MKTs vs real |
|---|---|---|---|---|---|---|---|
| M1 | 0.050 | 0.496 | 0.450 | 0.337 | 0.308 | 0.026 | 1.53 / 2.93 |
| M2 = M1 + stratified at-best hazard | 0.387 | 0.721 | 1.069 | 0.117 | 0.403 | 0.052 | 1.91 / 2.77 |
| M2 + conditional offsets | 0.542 | 0.813 | 1.467 | 0.178 | 0.437 | 0.062 | 2.05 / 2.74 |
| M2 + MKT templates | 0.498 | 0.567 | 0.654 | 0.110 | 0.393 | 0.132 | 1.91 / 2.51 |
| M3 = M2 + excitation | 0.058 | 0.675 | 0.830 | 0.153 | 0.189 | 0.018 | 0.80 / 0.65 |

The offset laws lengthened queues and the templates multiplied the size error (M-OF-04 up to 0.18 on INTC with the
day's own bins). Neither earned its parameters; both are kept as the option `m2m` for the record.

### 2.2 The queue drift is a cancellation problem: the stratified hazard (EV-15)

Looking for the cause of the queue drift in the real data (§3) showed that the cancellation hazard by age has a
different shape at the best than away from it. M1's one age curve gave old orders at the best the near-zero hazard of
the far more numerous deep orders. M2 therefore stratifies the hazard by location, as a proportional hazards model with
time-varying strata [cox1972regression], and M3 adds the excitation (§4). The first out-of-sample screen (§8.1) showed
M3 far better than M1 and M2 alone no better than M1; on INTC the at-best hazard was even worse.

### 2.3 Why INTC still failed: three findings

* **Empty cells.** 35–47 % of the (class, age) cells of h_B had no at-best exposure in training and were estimated
  as 0: an order in such a cell never cancels at the best, and a held-out INTC day scored −122 nats per cancel. The
  stratified hazards are now shrunk to their class-pooled values (Gamma–Poisson [clayton1987empirical], weight 1
  order-second).
* **Long queues shed volume** (EV-16). The real per-share cancellation at the best is U-shaped in the queue's size,
  but given age and class the size factor is moderate (0.8 … 1.3): real long queues are young. Added as a Cox
  covariate (M2q).
* **The level behind the best** (EV-16). Real orders one tick behind the best cancel 7–11 times faster than the average
  away order of the same age and class; M2's pooled away curve gave them the deep orders' hazard, so they aged in
  place (M3: L2 3,485 shares vs 2,260 real) and were promoted into the best queue. Added as a Cox covariate of the
  away hazard (M2qd), with its own observer exposure.
* **Repricing onto the best** (EV-17). Much of that fast "cancellation" one tick behind is repricing: 34–43 % of the
  real cancels one tick behind are replaces, and 91–97 % of those move onto the best; at the best replaces are under
  1 % of cancels. M2's replace probability was one number for all locations (7–11 %), so in the simulation orders
  behind the best vanished instead of moving up, and replace-born orders were 1.4 % of the at-best exposure (real
  10.5 %). The replace marks now depend on the location (M2qr, M2qdr).

The shrinkage weight is not driving the covariates: on one day (INTC and AMD bids), κ = 0.1, 1 and 10 order-seconds give
a one-tick distance factor of 5.4 / 6.9 / 6.6 (INTC) and 9.3 / 11.1 / 10.0 (AMD), the other distance and size factors
within 10–20 % of each other; κ = 0 leaves the cells without exposure undefined (0/0).

In-sample effect (`m2q_ablation.json`, distance to the real day, mean of two seeds; one day, so single-metric
differences below about 0.1–0.3 on BS-03 are within seed noise):

| Cell | Variant | BS-01 spread | BS-02 L1 size | BS-03 shape | BS-04 imbalance | OF-07 cancel pos. | OF-11 sweeps | OF-03 gaps | adds / MKTs vs real |
|---|---|---|---|---|---|---|---|---|---|
| INTC era bins | M1 | 0.050 | 0.496 | 0.450 | 0.337 | 0.308 | 0.090 | 0.581 | 1.53 / 2.93 |
| INTC era bins | M3 | 0.076 | 0.696 | 1.002 | 0.144 | 0.199 | 0.095 | 0.284 | 0.80 / 0.69 |
| INTC era bins | M3q | 0.070 | 0.624 | 0.954 | 0.203 | 0.191 | 0.094 | 0.287 | 0.78 / 0.63 |
| INTC era bins | M3qd | 0.274 | 0.387 | 0.663 | 0.164 | 0.192 | 0.129 | 0.281 | 0.67 / 1.00 |
| INTC era bins | M3qr | 0.091 | 0.512 | 0.803 | 0.184 | 0.178 | 0.091 | 0.325 | 0.67 / 0.58 |
| INTC era bins | M3qdr | 0.333 | 0.258 | 0.968 | 0.124 | 0.173 | 0.234 | 0.326 | 0.56 / 0.90 |
| INTC day bins | M1 | 0.009 | 0.591 | 0.382 | 0.475 | 0.329 | 0.106 | 0.583 | 1.54 / 2.23 |
| INTC day bins | M3 | 0.040 | 0.689 | 0.935 | 0.126 | 0.194 | 0.104 | 0.285 | 0.80 / 0.69 |
| INTC day bins | M3q | 0.048 | 0.625 | 1.038 | 0.222 | 0.187 | 0.095 | 0.283 | 0.79 / 0.68 |
| INTC day bins | M3qd | 0.201 | 0.483 | 1.015 | 0.190 | 0.188 | 0.053 | 0.278 | 0.71 / 1.00 |
| INTC day bins | M3qr | 0.063 | 0.527 | 0.373 | 0.193 | 0.175 | 0.100 | 0.319 | 0.69 / 0.64 |
| INTC day bins | M3qdr | 0.309 | 0.363 | 0.782 | 0.138 | 0.181 | 0.131 | 0.323 | 0.59 / 1.00 |
| AMD era bins | M1 | 0.007 | 0.339 | 0.299 | 0.193 | 0.334 | 0.056 | 0.636 | 1.01 / 1.79 |
| AMD era bins | M3 | 0.049 | 0.051 | 0.270 | 0.082 | 0.215 | 0.064 | 0.327 | 0.80 / 0.89 |
| AMD era bins | M3q | 0.068 | 0.072 | 0.116 | 0.095 | 0.210 | 0.065 | 0.326 | 0.81 / 0.90 |
| AMD era bins | M3qd | 0.197 | 0.151 | 0.564 | 0.069 | 0.207 | 0.023 | 0.329 | 0.71 / 1.15 |
| AMD era bins | M3qr | 0.090 | 0.098 | 0.207 | 0.086 | 0.204 | 0.063 | 0.349 | 0.72 / 0.85 |
| AMD era bins | M3qdr | 0.234 | 0.190 | 0.518 | 0.068 | 0.200 | 0.019 | 0.353 | 0.64 / 1.04 |
| AMD day bins | M1 | 0.005 | 0.349 | 0.576 | 0.207 | 0.329 | 0.055 | 0.636 | 0.99 / 1.69 |
| AMD day bins | M3 | 0.046 | 0.049 | 0.220 | 0.084 | 0.215 | 0.065 | 0.326 | 0.81 / 0.91 |
| AMD day bins | M3q | 0.061 | 0.087 | 0.106 | 0.106 | 0.210 | 0.065 | 0.326 | 0.81 / 0.90 |
| AMD day bins | M3qd | 0.200 | 0.123 | 0.423 | 0.084 | 0.205 | 0.025 | 0.328 | 0.71 / 1.13 |
| AMD day bins | M3qr | 0.084 | 0.076 | 0.238 | 0.095 | 0.203 | 0.062 | 0.350 | 0.71 / 0.83 |
| AMD day bins | M3qdr | 0.239 | 0.182 | 0.571 | 0.067 | 0.199 | 0.015 | 0.353 | 0.64 / 1.06 |

M2, M2q and M2qd alone (no excitation) are in the file; on INTC their spread distance is 0.12–0.55 against
0.04–0.08 for M3. M3qr (replace marks by location) is the most balanced variant on INTC (L1 size, shape and cancel
position better than M3 and M3q, spread unchanged) and slightly behind M3q on AMD; M3qdr has the best INTC L1 size but
opens the spread. A 1 µs decay added to the excitation grid gets no weight (α mass 0–0.008 against 7–9 at 10 µs) and
leaves the gap distribution unchanged: the missing sub-10 µs activity is not a missing time scale (§12).

Without excitation M2, M2q and M2qd are unstable on a one-tick stock: the bid moves 120–170 times a minute (real 8.8),
because a level that empties is not refilled quickly and the thin-level multiplier cancels what is left. Only the M3
variants are candidates. M3qd fixes the L1 queue size on INTC (BS-02 0.39 vs 0.70 for M3) but opens the spread more
often and, on AMD, thins the near book (BS-03 0.56 vs 0.12 for M3q).

### 2.4 What is left: the closed-loop level and the composition of the simulated queue

On the in-sample day of the ablations (30 Dec 2019) the closed loop with excitation runs at 0.67–0.85 of the real event
rate; out of sample the level misses in both directions (§8.2: M3qdr from 0.84 to 1.9 times the real add rate and from
0.88 to 2.6 times the real market-order rate, by cell; M3 similar). On the ablation day: The excitation accounting is consistent (in
real data and in simulation 84–90 % of child arrivals are attributed to excitation), but the baseline part is 17 % lower
in simulation (INTC, M3q: 0.86 vs 1.04 child adds per second per side) because the simulated book sits in long-queue
states where the queue-reactive baseline is lower, and the strongly self-exciting loop (an add, its cancel, their
children) amplifies the deficit. Two experiments on INTC (in sample) show that the level is not the whole story:

* **Scaling the baseline** of M3q and M3qd by c = 1.25 and 1.5 brings the event rate to 0.95–1.08 of real but makes
  the L1 queue size worse (BS-02 0.62 → 0.86 for M3q, 0.32 → 0.79 for M3qd): more arrivals, longer queues.
* **The per-share departure rate at the best** is 0.21 /s in simulation against 0.37 /s real. Evaluated on the real
  at-best exposure, the fitted hazard gives 0.31 /s per order; on the simulated exposure 0.20 /s. The covariates (z)
  hardly differ (mean factor 0.95–1.00); the (class, age) composition does: replace-born orders are 10.5 % of the real
  at-best exposure but 1.4 % of the simulated one (their hazard is about 0.34 /s), and orders born at the best are older
  in simulation (mean hazard 0.16 /s vs 0.26 /s), because they leave the best less often: market orders arrive at 0.7
  of the real rate (sizes match: mean 234–242 vs 271 shares), so visible executions at the bid are 19–22 vs 47 shares
  per second.

The remaining failure is therefore a coupled closed-loop composition problem (market-order level, replace dynamics,
queue age), not a missing cancellation covariate. It is the subject of increment 4: closed-loop calibration by
simulated moments of the arrival levels (market orders first) and of the replace rate, with the queue's age and class
composition as target moments.

## 3. What the data showed

**EV-14: order flow arrives in microsecond bursts.** On 30 Dec 2019, 18–30 % of the gaps between consecutive feed
events are below 10 µs and 50–59 % below 100 µs (AMD, INTC, AAPL). The sub-10 µs pairs are mostly same-side ADD → ADD
(74–86 % at the same price on AMD and INTC), CANCEL → CANCEL and replace pairs. The M3 grid therefore reaches 10 µs.
What M3 still misses (AMD, M3 vs real): gaps below 10 µs 14 % vs 30 %; same-side CANCEL → CANCEL pairs 2 % vs 21 % of
them (cancellations are not excited, AS-34); child adds land at a different price from their parent in 67 % of the
pairs (real: 26 %).

**EV-15: cancellation at the best is a different process.** Young orders are cancelled 1.5–5 times faster at the best
than away from it; after a minute an order at the best is still cancelled at 0.05–0.14 /s, while an order elsewhere is
cancelled at 0.0003–0.003 /s. Per-share cancellation at the best is U-shaped in the own-side imbalance.

**EV-16: behind the best, cancellation falls steeply with distance.** Per-share cancel rate of INTC's bid levels:
L1 0.343 /s, L2 0.075, L3 0.027, L4 0.023, L5 0.010; the Cox factor one tick behind the best is 6.9–11.1 (INTC, AMD).
At the best the per-share rate is U-shaped in the own L1 size too, mostly through the age of the orders.

## 4. The models as built

The specifications, with every deviation from the plan, are `order_flow_models.md` §5.2 and §5.3.

**M2, stratified proportional hazard:**

```
behind the best (d ticks):  h = h_P(age | class) · g(d) + h_R(drift)
at the best:                h = h_B(age | class) · r_p(third, imbalance) · r_s(own L1 size) + h_R(drift)
```

with g ≡ 1 (M2, M2q) or estimated (M2qd), r_s ≡ 1 (M2) or estimated (M2q, M2qd); every factor of exposure-weighted
mean 1; h_P and h_B shrunk to their class-pooled values. Estimation by ECM on exact sufficient statistics. Simulation
exact: each order keeps its remaining Exp(1) budget, and when its stratum or a covariate changes the generator charges
the budget used and reschedules the planned cancel (M1-7, M1-10).

**M3 = M2 + excitation of the arrivals.** Children are ADD bid/ask (non-replace population adds) and MKT buy/sell;
parents are the population ADDs and CANCELs (including replace legs) and the MKTs. Kernels exponential on the grid
ω = 10⁵, 10⁴, 10³, 10², 10, 1 s⁻¹, not seasonal; parents at the same nanosecond as a child do not excite it. EM with
branching [veen2008estimation] jointly with the queue-reactive baseline, accelerated by SQUAREM [varadhan2008simple];
simulation exact by the branching representation [hawkes1974cluster]; a strategy's visible orders excite the
background like anyone else's. M3 is a queue-reactive Hawkes model in the sense of [wu2019queue]. The excitation fit
uses arrivals only, so M3, M3q and M3qd share it.

**Deferred: M4 (flow memory).** Its purpose is the persistence of order-flow sign and the price impact of metaorders.
No metric of the current screen measures either; it moves to increment 4 with impact and sign-autocorrelation metrics.

## 5. The fits

Per stock-era, means over the leave-one-day-out M3qdr fits (`data/flow/params/m3qdr/`; the excitation is the same in
M3, M3q, M3qd, M3qr):

| Stock era | Spectral radius | Children per parent: ADD / CANCEL / MKT (bid, ask) | Fold E-steps | g(d) at 1, 2, 3–4 ticks behind | Replace prob. at best / 1 behind / further |
|---|---|---|---|---|---|
| AMD A | 0.593 | 0.40, 0.42 / 0.36, 0.30 / 3.83, 3.86 | 32 | 3.7, 1.4, 1.1 | 0.013 / 0.345 / 0.125 |
| AMD C | 0.641 | 0.30, 0.27 / 0.43, 0.36 / 2.28, 2.45 | 41 | 4.1, 4.7, 3.7 | 0.057 / 0.104 / 0.173 |
| MSFT A | 0.563 | 0.34, 0.32 / 0.39, 0.39 / 3.56, 3.78 | 43 | 3.9, 2.1, 1.2 | 0.019 / 0.220 / 0.078 |
| MSFT C | 0.657 | 0.34, 0.32 / 0.45, 0.40 / 2.21, 2.35 | 48 | 14.8, 10.1, 9.3 | 0.047 / 0.075 / 0.030 |
| INTC A | 0.558 | 0.37, 0.34 / 0.35, 0.35 / 5.08, 5.46 | 29 | 5.1, 1.8, 1.7 | 0.008 / 0.426 / 0.117 |
| INTC C | 0.578 | 0.21, 0.21 / 0.23, 0.23 / 4.59, 4.56 | 45 | 4.1, 1.8, 1.1 | 0.018 / 0.116 / 0.657 |
| NVDA A | 0.597 | 0.23, 0.21 / 0.54, 0.52 / 2.16, 2.29 | 84 | 5.0, 4.0, 2.9 | 0.065 / 0.139 / 0.108 |
| NVDA C | 0.533 | 0.30, 0.31 / 0.47, 0.45 / 3.36, 3.28 | 32 | 15.6, 5.3, 4.0 | 0.020 / 0.157 / 0.239 |

* **Excitation.** Stable (spectral radius of the child-to-child branching 0.53–0.66); a market order brings 2–5 children
  (the refill after a trade), an add or a cancel about 0.2–0.5. Nearly all the mass is on the 10 µs kernel; a 1 µs
  kernel gets none (§2.3). The all-days SQUAREM fits converged in 150–216 E-steps, the warm-started folds in 29–84.
* **Distance factor.** Every stock-era cancels faster one tick behind the best than further away (3.7–15.6 relative to
  the average away order of the same class and age), most on the wide-spread era-C books, where several levels near
  the best are thin and short-lived.
* **Replace by location.** In 2019–21 repricing is concentrated one tick behind the best (22–43 % of cancels there); in
  2025–26 it moves outwards (INTC: 66 % of the cancels two or more ticks behind are replaces), consistent with EV-11
  (replace legs per add 0.13–0.16 in 2019–21 against 0.48–0.52 in 2025–26).
* **Size factor.** Relative factors 0.7–1.6 without a common shape across stocks; its held-out gain is nil (§6).

## 6. Held-out likelihood: the ladder

Per event, mean over held-out days with a day-bootstrap 95 % interval.

**First round** (`m3_screen_v1.json`; M2 without shrinkage, excitation by plain EM): arrivals M3 − M2 +2.8 … +4.1
nats per event in all 8 cells, every interval far above 0. Cancels M2 − M1: +0.05 … +0.20 in five cells (intervals
above 0 in four), about 0 in two, and −122.5 in INTC era A, where held-out cancels fell into cells with h_B = 0 (§2.3).

**Second round** (`m3_screen.json`; shrinkage, SQUAREM, the covariates):

| Cell | Cancels M2 − M1 | Arrivals M3 − M2 | Cancels M2q − M2 | Cancels M2qd − M2q |
|---|---|---|---|---|
| AMD A | +0.176 [+0.117, +0.272] | +3.765 [+3.662, +3.872] | +0.003 [-0.001, +0.007] | +0.013 [+0.008, +0.018] |
| AMD C | +0.079 [+0.060, +0.093] | +3.491 [+3.336, +3.646] | +0.002 [+0.001, +0.003] | +0.024 [-0.002, +0.044] |
| MSFT A | +0.137 [+0.107, +0.170] | +3.317 [+3.048, +3.537] | +0.003 [+0.001, +0.005] | +0.022 [+0.014, +0.028] |
| MSFT C | +0.124 [+0.104, +0.142] | +4.081 [+3.913, +4.312] | -0.001 [-0.005, +0.001] | +0.070 [+0.055, +0.082] |
| INTC A | +0.177 [+0.162, +0.192] | +3.886 [+3.738, +4.041] | +0.003 [-0.001, +0.006] | +0.012 [+0.009, +0.015] |
| INTC C | +0.118 [+0.070, +0.163] | +3.839 [+3.480, +4.259] | +0.002 [-0.003, +0.008] | +0.017 [+0.004, +0.032] |
| NVDA A | +0.045 [+0.029, +0.063] | +3.160 [+3.000, +3.316] | -0.000 [-0.002, +0.001] | +0.018 [-0.005, +0.038] |
| NVDA C | +0.197 [+0.168, +0.226] | +2.841 [+2.730, +2.966] | +0.006 [-0.000, +0.014] | +0.040 [+0.036, +0.044] |

* **M2 − M1:** positive in every cell, every interval above 0 (the INTC era-A catastrophe of the first round is gone
  with the shrinkage).
* **M3 − M2:** +2.8 … +4.1 nats per arrival everywhere: the excitation is by far the largest single gain of Stage 7.
* **M2q − M2 (size covariate):** −0.001 … +0.006, intervals containing 0 in five cells: not supported.
* **M2qd − M2q (distance covariate):** +0.012 … +0.070 in every cell, intervals above 0 in six: supported.

## 7. Recovery through the engine

**First round** (truth M3, `m3_recovery_v1.json`; 10 sets × 10 synthetic days per stock): the at-best hazard and its
multipliers were recovered to 0.5 % but the 90 % bootstrap intervals covered only 53–63 %; the excitation's children per
parent were off by +3 … +4 % for add parents and −4 … −6 % for cancel parents (z up to 89). Both were diagnosed:

* h_B and r are only identified as a product; r is normalised by exposure weights that differ between real and
  synthetic days, which moved the two factors by equal and opposite amounts (INTC −0.51 % / +0.44 %, AMD +0.47 % /
  −0.45 %). On a fixed normalisation the bias is 0.00–0.13 %. The check now compares normalisation-free quantities.
* The excitation EM had not converged along the ridge where an add and a cancel at the same instant are
  interchangeable parents (truth: 540 iterations; refit: 400). On one real day plain EM moves the split by 2.7 %
  between iterations 100 and 400 for a log-likelihood gain of a few nats. SQUAREM reaches the 3,200-iteration limit in
  400–800 E-steps with the same parameters to four decimals; all fits now use it.

**Second round** (`m3_recovery.json`, `m3_recovery.log`; truth M3qdr of INTC and AMD, the era-A folds leaving out
30 Jan 2019; 10 sets × 10 synthetic days per stock through the engine with the fixed generator; refit with the
real-data estimators; 90 % intervals from B = 100 day-block bootstrap draws per set):

| Check (ratio estimate / truth) | AMD bias | AMD rmse | AMD cov. 90 | INTC bias | INTC rmse | INTC cov. 90 |
|---|---|---|---|---|---|---|
| at-best rate h_B · r, 8 top cells per side | +0.20 % | 0.41 % | 0.73 | +0.37 % | 0.55 % | 0.71 |
| behind-best rate h_P · g, 8 top cells per side | −1.1 % | 3.4 % | 0.75 | **−15.4 %** | **26 %** | **0.29** |
| at-best expected cancels, cells ≥ 200 | +0.02 % | 0.08 % | 0.80 | +0.06 % | 0.11 % | 0.90 |
| behind-best expected cancels, cells ≥ 200 | −0.02 % | 0.09 % | 0.85 | −0.12 % | 0.17 % | 0.75 |
| replace probability by location (3 per side) | −2.1 % | 3.7 % | 0.55 | −0.8 % | 1.5 % | 0.63 |
| children per parent (6 parent types) | −1.8 % | 3.0 % | – | −1.4 % | 2.4 % | – |
| α, 8 largest cells | −2.9 % | 4.4 % | – | −2.8 % | 4.4 % | – |
| spectral radius | −4.2 % | 4.2 % | – | −4.7 % | 4.7 % | – |

* **Cancellation: the check compares what is identified.** The planned rate h_B(class, age) · r(z) at the best and
  h_P(class, age) · g(d) behind it is compared at the 8 cells per side with the most expected cancels under the truth
  on the real days, and the expected cancel count is pooled over cells with at least 200. The first version printed
  each factor against a fixed normalisation: the plain mean over all 120 and 7 cells, with unexposed synthetic cells
  falling back to 1. Its h̃_B −2.8 … −2.9 %, distance factor −4.8 … −7.2 % and coverage 0.0–0.6 were artefacts of that
  normalisation; `m3_recovery cancel SYM J` re-checks the saved sets with the new comparison.
* **The pooled counts are recovered to 0.1 %; the busiest behind-best cells of INTC are not.** Those cells come out at
  0.34–0.78 of the truth. The cause is shrinkage. The Gamma prior of κ = 1 order-second toward the class-pooled h₀ is
  κ · h₀ pseudo-cancels per cell. At sub-millisecond ages, where h₀ is about 10⁴ /s, that is about 10⁴ pseudo-cancels,
  more than the data of one cell. A capped prior with weight min(κ, a₀ / h₀) pseudo-cancels recovers the same cells to
  ±5 %; the plain prior is a₀ → ∞.
* **The capped prior is carried to increment 4.** On the leave-one-day-out held-out cancel likelihood (a₀ ∈ {0.3, 1,
  3, 10, 30}) it gains in six of eight stock-eras, from +0.001 (NVDA C) to +0.0145 nats per cancel (INTC A). On AMD A
  and NVDA A the plain prior stays best (−0.0003 and −0.0007 at a₀ = 30), so a₀ is chosen per stock-era by
  cross-validation. In closed loop it cuts the moment error J (mean squared error in real across-day sd) from 20.9 to
  4.8 on INTC era A, where the spread error falls from +14 to +5.7 sd. AMD A goes from 3.42 to 2.05 and MSFT A from
  2.68 to 2.23; era C and NVDA are unchanged (`reports/stage7_increment4.md`).
* **Replace marks by location** are recovered within 0.8–2.1 % on average (coverage 0.55–0.63). The intervals are
  tight, and a small bias, as for the excitation below, is enough to push the truth outside them.
* **Excitation.** With the fixed generator the market-order parents' children moved from −7 % (§9) to −1.4 … −1.8 % on
  average over the parent types. The spectral radius is 4.2–4.7 % low and the eight largest α cells are 2.8–2.9 % low,
  with z of the mean 20–60: a small but real bias. The leading suspect is children that produce no order in the
  generator (an ADD child whose offset has no feasible price, an MKT child facing an empty side), which the model
  counts as events; checking it needs an instrumented build. It is small next to the closed-loop level errors of §8.2
  (factors up to 2.6).

## 8. Development screen

### 8.1 First round: M0 to M3 (`m3_screen_v1.json`)

304 closed-loop runs of M2 and M3 beside the 312 runs of M0 and M1 from increment 2 (leave-one-day-out fits, real
09:45 book, two seeds; four development stocks × two eras). Kept for the record: these runs predate the shrinkage, SQUAREM and the fix of
the hidden-only parents (§9), so the second round (§8.2) supersedes them. Failing metrics per cell (Tier A of 8, Tier B of 5):

| Cell | M0 A/B | M1 A/B | M2 A/B | M3 A/B |
|---|---|---|---|---|
| AMD A | 2/2 | 1/1 | 2/1 | 1/1 |
| AMD C | 5/3 | 4/4 | 3/4 | 3/4 |
| MSFT A | 2/2 | 2/1 | 2/1 | 1/1 |
| MSFT C | 3/3 | 3/4 | 2/4 | 2/4 |
| INTC A | 3/2 | 3/1 | 5/2 | 2/1 |
| INTC C | 1/2 | 1/1 | 1/1 | 1/0 |
| NVDA A | 2/2 | 2/1 | 2/1 | 2/1 |
| NVDA C | 3/2 | 6/2 | 5/2 | 2/2 |
| **Total (of 64 / 40)** | **21/18** | **22/15** | **22/16** | **14/14** |

Cells failing per metric (of 8): M-OF-07 cancel position 6 → 8 → 6 → **3**; M-BS-02 L1 size 1 → 4 → 2 → 2; M-BS-03
shape 0 → 1 → 2 → **0**; M-BS-04 imbalance 2 → 1 → 3 → **0**; M-OF-03 clustering 8 → 8 → 8 → 7 (the median simulated gap
moved from about 10 ms to 1 ms; real 40–140 µs in 2019–21, below 1 µs in 2025–26); M-OF-11 sweeps 8 → 5 → 5 → 6;
M-OF-04 sizes 0 → 3 → 3 → 3; M-OF-05 placement 4 → 3 → 4 → 3; M-OF-06 lifetimes 8 → 2 → 2 → 2.

### 8.2 Second round: the M3 variants (`m3_screen.json`)

760 closed-loop runs (M3, M3q, M3qd, M3qr, M3qdr × 4 stocks × 19 days × 2 seeds; leave-one-day-out fits; real 09:45 book),
with the first-round M0 and M1 runs of increment 2 beside them. Failing metrics per cell (Tier A / Tier B) and the
per-day pass rate over all metrics and cells (988 stock-days × metric per model):

| Cell | M0 A/B | M1 A/B | M3 A/B | M3q A/B | M3qd A/B | M3qr A/B | M3qdr A/B |
|---|---|---|---|---|---|---|---|
| AMD A | 2/2 | 1/1 | 1/1 | 1/1 | 0/1 | 1/1 | 0/1 |
| AMD C | 5/3 | 4/4 | 5/4 | 4/4 | 4/4 | 4/4 | 4/4 |
| MSFT A | 2/2 | 2/1 | 1/1 | 1/1 | 0/1 | 1/1 | 0/1 |
| MSFT C | 3/3 | 3/4 | 2/3 | 2/3 | 3/3 | 2/3 | 3/3 |
| INTC A | 3/2 | 3/1 | 2/1 | 3/1 | 4/1 | 3/1 | 4/1 |
| INTC C | 1/2 | 1/1 | 1/0 | 0/0 | 1/0 | 0/0 | 0/0 |
| NVDA A | 2/2 | 2/1 | 2/1 | 2/1 | 2/1 | 2/1 | 2/1 |
| NVDA C | 3/2 | 6/2 | 2/2 | 3/3 | 2/2 | 3/3 | 2/2 |
| **Total (of 64 / 40)** | **21/18** | **22/15** | **16/13** | **16/14** | **16/13** | **16/14** | **15/13** |
| Per-day pass rate | 0.639 | 0.703 | 0.761 | 0.753 | 0.765 | 0.755 | 0.771 |

Cells failing per metric (of 8):

| Metric | M0 | M1 | M3 | M3q | M3qd | M3qr | M3qdr |
|---|---|---|---|---|---|---|---|
| M-BS-01 | 0 | 0 | 0 | 1 | 2 | 1 | 2 |
| M-BS-02 | 1 | 4 | 2 | 2 | 2 | 2 | 2 |
| M-BS-03 | 0 | 1 | 0 | 0 | 0 | 0 | 0 |
| M-BS-04 | 2 | 1 | 1 | 0 | 0 | 0 | 0 |
| M-BS-10 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| M-OF-05 | 4 | 3 | 3 | 3 | 4 | 3 | 4 |
| M-OF-07 | 6 | 8 | 4 | 4 | 5 | 4 | 4 |
| M-OF-11 | 8 | 5 | 6 | 6 | 3 | 6 | 3 |
| M-OF-01 | 2 | 2 | 1 | 1 | 1 | 1 | 1 |
| M-OF-01s | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| M-OF-03 | 8 | 8 | 7 | 7 | 7 | 7 | 7 |
| M-OF-04 | 0 | 3 | 3 | 3 | 3 | 3 | 3 |
| M-OF-06 | 8 | 2 | 2 | 3 | 2 | 3 | 2 |

* **The M3 family against M1:** cancel position (M-OF-07) 8 → 4 cells, L1 size (M-BS-02) 4 → 2, book shape (M-BS-03)
  1 → 0, lifetimes stay repaired (2), clustering 8 → 7 (the median gap moved an order of magnitude closer but not
  enough; INTC era C passes).
* **Between the variants** the differences are a few cells: the distance covariate repairs sweeps (M-OF-11 6 → 3 cells)
  and costs two spread cells (M-BS-01, mostly INTC era A, where a thinner near book opens the spread more often).
  M3qdr has the fewest failures and the highest pass rate; the margins over M3 (1 Tier A failure, 0.010 in pass rate)
  are within what one or two days decide.
* **Closed-loop event rates** (median over days, simulated / real, M3qdr): adds 0.84 (AMD A), 1.27 (AMD C), 1.00
  (MSFT A), 1.93 (MSFT C), 0.92 (INTC A), 1.82 (INTC C), 1.72 (NVDA A), 0.92 (NVDA C); market orders 0.92, 1.47, 0.95,
  1.72, 0.88, 2.63, 1.80, 0.89. M1 and M3 miss by similar factors: the level is not calibrated in closed loop by any
  model so far.
* **What no variant repairs:** M-OF-03 clustering (7 cells), M-OF-05 placement and M-OF-04 sizes in the era-C cells,
  M-OF-06 lifetimes in AMD and MSFT era C (sub-millisecond replace dynamics of 2025–26, EV-11), M-OF-11 sweeps on the
  one-tick 2019–21 books.

**Decision.** M3qdr is carried into increment 4 as the candidate, M3 as the parsimonious fallback; the size covariate
stays in M3qdr for now (it does no harm) and is a candidate for removal at model selection (increment 5, G7).

## 9. Engineering notes

* **Planned cancels beyond the representable horizon.** Converting a remaining life of more than ≈ 292 years to a
  nanosecond time saturated the cast and wrapped the sum to a negative time, so the order was cancelled at once. It
  happened with the near-zero tail hazards of old deep orders in 9 AMD era-A folds of the first M2/M3 (overflow
  probability up to 13 % for some classes) and was caught by the estimator's alignment check (400 cancels at the warm
  start). All event times now go through `m0::after` (None = never); M1-9 checks it and fails with the old conversion.
  No M1 fit of increment 2 could overflow (checked on all 76); the other 67 M2/M3 fits could not either, so the
  first-round runs on them are valid.
* **Market orders that fill only hidden interest were not parents in simulation.** The observer counts such a group
  as a market-order row (side from its average price against the quotes, AS-30), so the estimator sees it as a
  parent; the generator registered parents from visible executions only, so those parents never had children. The
  first recovery set of the second round showed it: children per market-order parent −7 % with the EM converged.
  M1-8 had no hidden adds; it now has them (209 hidden-only groups) and checks the parents one for one. The affected
  runs (the first screen runs of the second round and the recovery in progress) were discarded and rerun with the
  fixed generator; the fits were not affected (the estimator side was right). It also explains part of the
  closed-loop activity deficit of the first round: hidden-only groups were up to a quarter of the simulated market
  orders.
* **E-step speed.** One exponential per decay instead of per (parent type, decay), and the α denominators once per
  day: 2.9× faster, identical bit for bit (checked on a full EM). SQUAREM saves another 4–8× in E-steps.
* **Cluster nodes.** n91, n92, n95, n96 (2010 Westmere E5620) and n97, n117, n119, n173 (Sandy Bridge) run the E-step
  about four times slower; they are excluded in the increment-3 scripts. Many day-partition nodes sat in COMPLETING
  for hours; 8-core requests start where 12-core ones wait. Binaries for n65 are the static musl build (glibc 2.28).
* **Model names.** `flow-sim` accepted only `m0` and `m1`, while the screen's task file names the runs `m2`/`m3`;
  caught before any run. It now accepts all four and checks the parameter blocks against the name. The second round's
  variant names (`m3q`, `m3qdr`, …) would have failed again in the cluster script; it now passes the base model
  (`${MODEL:0:2}`), caught before any run.
* **Where the second round ran.** With 34 of the day partition's nodes stuck in COMPLETING for hours, the INTC and NVDA
  preparation (`prep23`) and all 760 screen runs ran on the 40-core workstation instead of n65
  (`scripts/local_screen_sims.sh`: the steps of `n65_m1_sims.sh`, glibc build of the same source; logs of the glibc
  and musl builds are byte-identical, Stage 6 increment 4); AMD and MSFT were prepared on n65, the recovery ran there.
  Only parameter files, day statistics and aggregate statistics moved between the two.
* **Stale binaries, twice.** Once the library was rebuilt without the tool after the stratified change (3–10×
  mismatches in an exactness check; the runs were discarded); once after the replace marks by location, when the old
  `flow-sim` silently ignored the new parameter fields and M3qr reproduced M3q number for number. The parameter structs
  now reject unknown fields (`serde(deny_unknown_fields)`), so a binary older than its parameter file fails instead of
  running a different model; every existing parameter file still parses.

## 10. Tests

| Suite | Result |
|---|---|
| Rust workspace | 92 passed, 2 ignored (87 of increment 2 + M1-7 … M1-11); clippy and fmt clean |
| `crates/mscl-flow/tests/observe.rs` | O-3 extended: the joint at-best exposure (class × age × third × imbalance × size) and the behind-best exposure (class × age × distance, settled lazily) against a per-interval brute force, with at least three size and four distance bins exercised |
| `crates/mscl-flow/tests/m1.rs` | M1-7 stratified at-best hazard (compensators at and away from the best); M1-8 excitation by branching, now with hidden adds (parents one for one with the observer, 209 hidden-only groups; failed before the fix); M1-9 planned cancels beyond the representable horizon (fails with the old conversion); M1-10 distance covariate (cancels behind the best by distance bin against their compensators, several seeds); M1-11 replace marks by location |
| Python | 44 passed (42 of increment 2 + PH-1 Hawkes EM recovery through a branching simulation + PM1-7 recovery of the stratified covariates by the ECM, which fails when the size update is disabled) |
| Consistency on real data | At-best plus behind-best exposure equals the population's lifetimes from the orders table (10⁻¹² relative); all 491 re-extracted symbol-days have the counts of increment 2 (6,398 fields); SQUAREM and plain EM reach the same maximum |

## 11. Design decisions and assumptions

* **Deviations from the plan:** the planned M2 marks were built, tested and dropped (§2.1; option `m2m`); the
  stratified hazard with shrinkage and covariates is new; the excitation grid reaches 10 µs and is not seasonal; the
  excitation EM uses SQUAREM; M4 is deferred to increment 4.
* **Assumptions:** AS-34 (excitation acts on ADD and MKT arrivals only; same-nanosecond parents do not excite) and
  AS-35 (the stratified cancellation hazard with its main-effect covariates and shrinkage).
* **Literature used where the plan failed:** proportional hazards with time-varying strata and covariates
  [cox1972regression]; empirical-Bayes shrinkage of rates [clayton1987empirical]; the queue size as the state of the
  cancellation intensity [huang2015simulating] and the distance from the best as its covariate (Cont–Stoikov–Talreja);
  the cluster representation of Hawkes processes for exact simulation [hawkes1974cluster], its EM
  [veen2008estimation] and SQUAREM [varadhan2008simple]; queue-reactive Hawkes [wu2019queue].

## 12. Next (increment 4)

0. **Capped cancellation prior** (§7): a₀ per stock-era by leave-one-day-out held-out likelihood.
1. **Closed-loop calibration** (the planned increment 4, with a concrete target). The remaining book-state failures
   trace to the composition of the simulated queue (§2.4): market orders at 0.6–0.85 of the real rate, fewer price
   moves, older queues. Simulated moments / indirect inference (S3, eq. 9) of the market-order and add baseline levels
   and their queue dependence, with event rates by type, the L1 size distribution, the price-move rate and the at-best
   age composition as target moments; corrections ≤ 1.5× or flagged (V-CAL-3).
2. **Excited cancellations and parent-anchored child marks** (M-OF-03, the last Tier B failure in nearly every cell).
   In the real data 15–19 % of the non-replace cancels follow a same-side population event within 10 µs (42–49 % within
   100 µs), 59–71 % of them at the parent's price and 60–73 % at the best; M3 does not excite cancels at all, and only
   a third of its fast ADD → ADD pairs are at the parent's price (real: three quarters). Cancels as children choosing
   an order at the parent's level, ADD children at the parent's price with an estimated probability (a mark kernel in
   the EM).
3. **M4** (flow memory) with sign-autocorrelation and impact metrics and its placebo test (deferred from increment 3).
4. C1 vs C2 by queue-advance curves (EXP-5 preview); the redesign of M-OF-01s before the metric set is frozen.

## 13. Reproduce

```bash
cd mscl_v2 && export PATH=$HOME/.cargo/bin:$PATH
cargo test --release --workspace
PYTHONPATH=python .venv/bin/python -m pytest -q python/tests
# local, 30 Dec 2019 (in sample): marks and cancellation-variant ablations
PYTHONPATH=python .venv/bin/python -m mscl_v2.exp.m2_ablation run runs/stage7_inc3/m2_ablation.json --set marks
PYTHONPATH=python .venv/bin/python -m mscl_v2.exp.m2_ablation run runs/stage7_inc3/m2q_ablation.json --set cancel
# n65 (static musl flow-extract / flow-sim in bin/, project venv .venv):
sbatch --array=0-19%10 scripts/cluster/n65_flow_extract.sh
sbatch --array=0-3 -c 8 scripts/cluster/n65_m3_prep.sh       # day stats, LOO fits of every variant, excitation, ladder
sbatch -c 1 -t 30 --wrap "PYTHONPATH=python .venv/bin/python -m mscl_v2.exp.m3_recovery truth INTC && \
  PYTHONPATH=python .venv/bin/python -m mscl_v2.exp.m3_recovery truth AMD"
sbatch --array=0-19%4 scripts/cluster/n65_m3_recov.sh        # 10 sets × 10 days, INTC and AMD
sbatch scripts/cluster/n65_m3_recov_cancel.sh                 # identified-rate cancel check of the saved sets
TASKS=runs/stage7_inc3/screen_tasks_v2.txt sbatch --export=ALL --array=0-455%10 scripts/cluster/n65_m1_sims.sh
PYTHONPATH=python .venv/bin/python -m mscl_v2.exp.m1_screen report runs/stage7_inc3/m3_screen.json AMD MSFT INTC NVDA
PYTHONPATH=python .venv/bin/python -m mscl_v2.exp.m3_recovery analyze runs/stage7_inc3/m3_recovery.json INTC AMD
```
