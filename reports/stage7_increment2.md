# Stage 7, increment 2: M1, the queue-reactive baseline, end to end

**Date:** 3 Dec 2026.

**Scope:** the second rung of the candidate ladder (`order_flow_models.md` §5), M1 = order-level queue-reactive
arrivals with seasonality, cancellation C2 (planned lifetimes with a fleeting component, reactive hazard), replace
marks and hidden adds, run through the same loop as M0 in increment 1:

real day → flow tables → fit → simulation from the real 09:45 book → the same flow tables → metrics → bands,

plus the two checks increment 1 did not have: recovery of the new components through the engine, and the held-out
likelihood of M1 against M0.

**Delivered:**
* the observer's additions for the cancellation models (population, reference best, drift, exact exposures), and all
  491 real symbol-days re-extracted with them;
* `crates/mscl-flow/src/m1.rs`, the M1 generator, and `flow-sim --model m1`;
* `python/mscl_v2/calib/m1.py`, the M1 estimator, and the held-out comparison with M0;
* the metric M-OF-01s (intraday shape of the event rates);
* `exp/m1_screen.py` (development screen, M0 rerun beside M1, held-out likelihood) and `exp/m1_recovery.py`;
* results in `runs/stage7_inc2/` (aggregates only; the flow tables, fits and per-day statistics stay in `data/`).

**In one paragraph.** M1 beats M0 out of sample in every stock and era: +0.70 to +2.65 nats per event on held-out
days, every day-bootstrap interval above zero, most of it from the cancellation model. In closed loop it repairs the
lifetime of orders (the fleeting component: M-OF-06 now passes in 6 of 8 cells, from 0) and most of the sweep profile
(M-OF-11). It does not repair clustering (M-OF-03, increment 3), and it creates a new failure: simulated L1 queues
are too long (M-BS-02 fails in 4 cells), because neither its cancellations nor its market orders react to queue size
or position. The real cancellation hazard turned out to depend almost only on age and birth position, hardly at all on
how far the price has moved since birth (≤ 1 % of cancels are reactive in that sense).

## 1. What was built

| Component | Location | Content |
|---|---|---|
| Observer additions | `crates/mscl-flow/src/observe.rs`, `tables.rs` | Population P of the cancellation models (visible orders placed 1 … 200 ticks from the opposite best; `pop` on add, cancel and lifetime rows); each order's reference best (the same-side best just after it came to rest) and its drift (ticks that best has since moved away from it) on cancel rows and at the end of life; exact exposures of P by current distance from the opposite best (with "beyond" and "no reference" classes) and by drift |
| M1 generator | `crates/mscl-flow/src/m1.rs` | `order_flow_models.md` §5.1: arrivals μ_e(x)·s_e(τ) on state cells (spread bin × bid-queue quintile × ask-queue quintile, bins per stock and era), truncated offset law, empirical sizes, MKT as an IOC limit k ticks through, replace marks, hidden adds; cancellation h_P(age \| class) + h_R(drift); exact time change (one Exp(1) budget, planned cancels scheduled, wake-ups at season edges); common random numbers by event and by birth; adoption of the real resting orders at a warm start with their exact ages; runaway monitor |
| Tool | `flow-sim --model m0\|m1` | Both models from the same warm start |
| Estimator | `python/mscl_v2/calib/m1.py` | Exact sufficient statistics per day; pooled occupation-time MLE of μ and s by iterative proportional fitting with logged cell merges; truncated-multinomial MLE of the offset and replace laws; EM for C2; hidden first pass; day-block bootstrap with fixed merges; held-out log-likelihood against a common-event-set M0 |
| Metric | `bench/metrics.py` | M-OF-01s: intraday shape of the rates (each unit's 5-min counts over its own mean) |
| Drivers | `exp/m1_screen.py`, `exp/m1_recovery.py`; `scripts/cluster/n65_m1_*.sh`, `n65_flow_extract_list.sh` | Leave-one-day-out fits, held-out likelihood, closed-loop runs of M0 and M1, synthetic recovery |

## 2. Observer additions and the re-extraction

* **Why the observer had to change.** The cancellation models need, for every order, its age, its birth state and its
  drift at each moment, and the exact time the population spends in each drift and distance class. The increment-1
  tables had the first two only.
* **Exactness.** O-1 checks every new field and exposure by hand on the hand-built feed (e.g. order 3, a bid at
  99.00, is executed at 9000 with the best at 99.01: drift +1). O-3 checks the new exposures against an independent
  per-order brute force on 60,000 random messages (25 drift bins used). O-2 (live = replayed) covers the new columns.
* **Re-extraction.** All 491 symbol-days were re-extracted (`runs/stage7_inc2/flow_extract_summary.json`). Every count
  of every symbol-day equals increment 1's: the additions changed nothing that existed.
* **Incident.** On node n76, 58 symbol-days failed with "No such file or directory" for `bin/flow-extract` partway
  through, although the file existed: the node lost the binary after it had been replaced on the shared file system.
  They were redone elsewhere (`scripts/cluster/n65_flow_extract_list.sh`, which copies the binary to node-local
  storage). New binaries are now deployed under new names while jobs run.

## 3. M1: model, estimator and what changed on the way

The specification as built, with every deviation from the plan and its reason, is `order_flow_models.md` §5.1. Three
choices were changed during the increment because the data showed the first version was wrong:

* **No day effects in the rates.** The planned estimator (`parameter_estimation.md` §2) fits a day effect u(d) with
  the seasonality. On AMD 2025–26 the days fall into two regimes: in Dec 2025 the spread is 4–9 ticks most of the
  time, in May–Jun 2026 it is ≥ 10 ticks 96–99 % of the time. The day effects then absorb the cell effects
  (u = 0.08–0.21 for the December days, 2.0–2.7 for the 2026 days), the cell rates absorb the inverse (12× too many
  market orders predicted at a 4–5-tick spread), and the held-out log-likelihood of market orders was −2 to −9.5
  nats per event. The simulated day is an average day (u = 1), so the consistent estimator is the pooled one; the
  held-out market-order likelihood is now positive on 7 of 8 AMD 2025–26 days.
* **Spread bins per stock and era.** The fixed proposal (1, 2, 3, 4–5, 6–9, ≥ 10 ticks) put all of AMD's 2026 time in
  one bin. The bins are now time-weighted sextiles of the stock-era's spread, as §3 of `order_flow_models.md`
  intended ("bins chosen from training-day quantiles"): e.g. AMD 2025–26 {1–5, 6, 7–9, 10–15, 16–27, ≥ 28}, a
  large-tick stock {1, ≥ 2}.
* **Replace sizes.** A replace that changes the size drew the new size from the add sizes, which can return the old
  size; the realised same-size share was then above its parameter (recovery: 0.946 against 0.906). The redraw now
  excludes the old size (M1-2 checks the realised share).

**The early close.** 28 Nov 2025 closed at 13:00, so its 09:45–15:45 window holds three hours of post-close extended
trading (2,800 rows after 13:15 against about a million on other days). It is excluded from the increment-2 screen
for both models (`exp/common.py`, `HALF_DAYS`); era C has 8 days.

## 4. The generator is exact

Every intensity of M1 was checked against its compensator, computed from the observer's tables with the estimator's
own sufficient statistics:
* **Free run (M1-2, 1 h):** adds 20,286 vs 20,358 and 20,629 vs 20,466 expected; market orders 3,920 vs 3,943 and
  3,924 vs 3,967; cancellations of the population 24,183 vs 24,488 and 24,605 vs 24,374 (planned + reactive); planned
  and reactive counts separately, replace share, same-size share and the truncated offset law all within 5 SD.
* **Real fit through the engine (PM1-6):** a fit on INTC 30 Dec 2019, simulated for an hour from the real book,
  generates counts equal to the fitted rates integrated over the simulated states, and cancellations equal to the C2
  compensator (including the adopted real orders).
* **All 152 screen runs:** observed adds are 0.995–0.999 of the expected; the shortfall is adds placed inside the
  spread that execute against hidden orders on arrival and so never appear as adds (§7). All runs are clean (no feed
  anomaly) and none has a runaway minute (the largest minute is 2.2× the real rate of its time of day).

## 5. What the real fits say

Leave-one-day-out fits, 4 development stocks × 2 eras (values of the first fold; reactive share averaged over the folds):

| Stock, era | Spread bins (ticks) | Groups after merging (of cells) | Planned cancel within 1 ms, order joining the best | Reactive share of cancels | Replace probability | Hidden-add rate (first pass, /s) |
|---|---|---|---|---|---|---|
| AMD 2019–21 | 1, ≥ 2 | 43–48 of 75 | 0.36 | 0.1 % | 0.09–0.10 | 1.2–1.4 |
| AMD 2025–26 | ≤ 5, 6, 7–9, 10–15, 16–27, ≥ 28 | 149 of 175 | 0.14 | 0.6–1.0 % | 0.13–0.17 | 1.8 |
| MSFT 2019–21 | 1, 2, ≥ 3 | 69–72 of 100 | 0.28 | 0.1–0.3 % | 0.07 | 0.8–0.9 |
| MSFT 2025–26 | ≤ 4, 5, 6, 7, 8–9, ≥ 10 | 150 of 175 | 0.14 | 0.7–1.0 % | 0.03–0.05 | 3.4–3.8 |
| INTC 2019–21 | 1, ≥ 2 | 32–42 of 75 | 0.36 | 0.03 % | 0.11 | 0.6–0.7 |
| INTC 2025–26 | 1, 2, 3, ≥ 4 | 88–89 of 125 | 0.30 | 0.04–0.1 % | 0.41 | 1.9–2.0 |
| NVDA 2019–21 | ≤ 3, 4, 5, 6–7, 8–10, ≥ 11 | 150 of 175 | 0.11–0.12 | 0.2 % | 0.11 | 0.4 |
| NVDA 2025–26 | 1, 2, ≥ 3 | 75 of 100 | 0.32 | 0.1–0.2 % | 0.11 | 5.5–5.6 |

* **Fleeting orders are an age effect.** The planned hazard peaks at 30–100 µs (e.g. about 7,000/s for INTC orders
  joining the best): 11–36 % of such orders are cancelled within 1 ms if nothing else ends them first.
* **Drift barely matters.** Raw cancel rates are highest at drift 0 (0.15/s on INTC, 0.34–0.40/s on AAPL) and lower
  after the price has moved (0.03–0.04/s at ±1 tick). Orders left behind are mostly old, patient orders; given their
  age, a price move adds almost no hazard. The EM attributes 0.03–1.0 % of cancels to the reactive part. Reactions
  right after a move are excitation (increment 3).

## 6. Held-out likelihood: M1 against M0

Each day is scored with the fits on the other days of its era (leave one day out). Both models are scored on the same
events, with 0.5 pseudo-counts in both so that no held-out event has probability zero; M0 is increment 1's model
re-expressed on the common event sets (constant arrival rates, placement by distance from the opposite best, per-order
cancel rate by current distance with "beyond 200" and "no reference" classes). Components:
* **MKT times / ADD times:** arrival times by side (non-replace adds of the population);
* **ADD placement:** the price of those adds given the book (spreads below 50 ticks);
* **Cancellations:** which order of the population is cancelled, and when (replace legs included).

Mean over days of M1 − M0 in nats per event, with day-bootstrap 95 % intervals:

| Stock, era | MKT times | ADD times | ADD placement | Cancellations | All four |
|---|---|---|---|---|---|
| AMD 2019–21 | +0.56 [+0.30, +0.84] | +0.18 [+0.10, +0.25] | +0.15 [+0.11, +0.20] | +3.33 [+2.95, +3.66] | +1.25 [+1.12, +1.37] |
| AMD 2025–26 | +0.14 [+0.08, +0.19] | +0.07 [+0.03, +0.11] | +0.66 [+0.56, +0.79] | +2.86 [+2.52, +3.22] | +1.20 [+1.04, +1.35] |
| MSFT 2019–21 | +0.37 [+0.31, +0.44] | +0.02 [+0.01, +0.04] | +0.14 [+0.11, +0.18] | +2.03 [+1.81, +2.30] | +0.74 [+0.66, +0.83] |
| MSFT 2025–26 | +0.11 [+0.03, +0.18] | +0.08 [+0.04, +0.12] | +0.40 [+0.33, +0.47] | +1.79 [+1.55, +2.08] | +0.72 [+0.63, +0.83] |
| INTC 2019–21 | +0.70 [+0.57, +0.83] | +0.29 [+0.22, +0.38] | +0.11 [+0.10, +0.12] | +3.27 [+3.10, +3.48] | +1.26 [+1.19, +1.36] |
| INTC 2025–26 | +1.11 [+0.46, +1.84] | +0.63 [+0.32, +1.04] | +0.39 [+0.33, +0.45] | +5.83 [+4.81, +7.28] | +2.65 [+2.22, +3.28] |
| NVDA 2019–21 | +0.14 [-0.08, +0.30] | +0.00 [-0.02, +0.04] | +0.27 [+0.17, +0.44] | +1.84 [+1.63, +2.12] | +0.70 [+0.60, +0.83] |
| NVDA 2025–26 | +0.22 [+0.17, +0.29] | +0.18 [+0.07, +0.31] | +0.29 [+0.21, +0.39] | +2.64 [+2.24, +3.08] | +1.05 [+0.88, +1.25] |

* **Every cell:** M1 is better in total, with intervals well above zero, and better on every held-out day.
* **Cancellations carry most of it** (+1.8 to +5.8 nats per cancel): the age-dependent hazard with its fleeting part
  against M0's constant per-order rate.
* **Placement** gains everywhere, most in 2025–26 (+0.29 to +0.66), where the spread is wide and an offset from the
  own best describes in-spread placement far better than a distance from the opposite best.
* **Arrival times** gain less, and not significantly in two places: NVDA 2019–21 (market orders and adds) and MSFT
  2019–21 adds (+0.02). The state cells and the seasonality explain little of the timing there; clustering is
  increment 3.
* **Not in the comparison:** replace legs. M1 explains each as a mark of a cancel in the same nanosecond; M0 can only
  produce it as an independent add, whose chance of landing in that nanosecond is about λ × 10⁻⁹. Including them
  would add some 20 nats per replace to M1's side and swamp everything else.

## 7. Recovery through the engine (`runs/stage7_inc2/m1_recovery.json`)

Design (EXP-2a in miniature, as for M0 in increment 1, with 20 days per dataset instead of 40):
* **Truths:** M1 fitted on all 2019–21 days of INTC and of AMD (`fit`); and INTC with the reactive hazards switched on
  (0.005–0.05 /s by drift bucket; `react`), because the real fit's reactive part is nearly zero and its
  identification through the engine must still be shown.
* **Data:** 20 datasets × 20 synthetic days per truth (1,200 simulated days), each day from a real 09:45 book of the
  era, simulated to 15:45 and recorded by the observer exactly like a real day.
* **Refit:** each dataset with the real-data estimator, using the truth's bins, offset support and cell merges;
  90 % day-block bootstrap intervals (200 draws).
* **Checked cells:** the rates are checked in the 6 cells per side that are unmerged in the truth and occupied ≥ 600 s
  in every dataset, so that they are cells the simulation actually visits.

Coverage of the 90 % intervals (gate ≥ 0.8), with the mean relative bias:

| Group | INTC 2019–21 | AMD 2019–21 | INTC 2019–21, reactive on |
|---|---|---|---|
| Rates μ, ADD (6 occupied cells × 2 sides) | 0.85 (+0.03 %) | 0.83 (+0.00 %) | 0.85 (-0.02 %) |
| Rates μ, MKT | 0.86 (-0.12 %) | 0.87 (+0.03 %) | 0.87 (+0.17 %) |
| Seasonality, ADD (6 bins × 2 sides) | 0.84 (-0.02 %) | 0.89 (-0.01 %) | 0.89 (-0.02 %) |
| Seasonality, MKT | 0.83 (+0.14 %) | 0.90 (-0.21 %) | 0.87 (+0.14 %) |
| Planned hazard (8 class × age cells × 2 sides) | 0.88 (-0.02 %) | 0.88 (-0.01 %) | 0.83 (+0.01 %) |
| Reactive hazard (5 drift buckets × 2 sides) | 0.47 (truth ≈ 0) | 0.65 (truth ≈ 0) | 0.93 (-0.08 %) |
| Offsets at a one-tick spread, p(δ = 0, 1, 2 \| δ ≥ 0) | 0.88 | 0.83 | 0.84 |
| Quote improvement at a two-tick spread, p(−1 \| δ ≥ −1) | 0.00 | 0.00 | 0.00 |
| Replace probability and same-size share | 0.79 (-0.04 %) | 0.53 (-0.18 %) | 0.79 (-0.06 %) |
| Replace price change p(Δ = −1, 0, +1) | 0.77 (+0.14 %) | 0.22 (+0.40 %) | 0.85 (+0.14 %) |
| MKT limit k = 0 (not identified) | 0.00 (+0.27 %) | 0.00 (+0.30 %) | 0.00 (+0.28 %) |

* **Identified and recovered:** rates, seasonality, the planned hazard, the one-tick offset law, and the reactive hazard
  when it exists (`react`: estimates 0.0202 against 0.020, 0.0502 against 0.050, …; coverage 0.93). The planned /
  reactive split is therefore identified through the engine, and the near-zero reactive estimate on real data is a
  finding, not a blind spot. Biases are ≤ 0.2 %.
* **Reactive hazard with a truth of zero:** at the boundary, the bootstrap intervals (bounded at 0) need not cover;
  not a check of anything.
* **Biased by what the feed shows, not by the estimator:**
  * The two-tick quote-improvement probability comes out 5–7 % low in every truth. Hidden orders left at an old touch
    form hidden-only levels inside the displayed spread; a displayed add placed there executes against them on arrival
    and appears in the feed as a hidden trade, not as an add. The generator draws offsets exactly (§4); the feed hides
    part of them.
  * The replace marks: by the same mechanism, a replace whose new price lands on hidden interest executes and is not
    a replace in the feed. The bias is 0.04–0.4 % relative but the estimates are so precise (SD 0.0001 on a
    probability of 0.10) that coverage drops to 0.77–0.79 on INTC and 0.22–0.53 on AMD, which has more hidden
    interest at the touch. The intervals themselves are calibrated (half-width = 1.645 SD).
  * Real data has the same blind spot, so these are biases of any public-data estimator. Calibration through the
    engine (increment 4) is where they are corrected: there the comparison runs through the same feed on both sides.
* **Not identified:** the market-order limit k. The feed shows the levels consumed, which the order's size cuts short of
  its limit, so the fitted k = 0 share is always above the truth (+0.3 %). Reported and left to closed-loop calibration.
* **Gate (V-CAL-1, coverage ≥ 0.8 for identified groups):** passed for every group whose parameters the public feed
  identifies; failed by the two feed-biased groups above, which are recorded as such.

## 8. Development screen: M1 beside M0 (`runs/stage7_inc2/m1_screen.json`)

Design as increment 1: 4 stocks × 19 days (era C without the early close) × 2 seeds per model, each day simulated
from its real 09:45 book with its leave-one-day-out fit until 15:45; bands from the real days of the stock-era; a
metric fails when its pass rate is significantly below 0.9. M0 was rerun with the new observer: the simulated event
streams are identical to increment 1's (same counts and generator statistics); 52 of 141 comparable statistic files
differ in the last bits (≤ 1.8 × 10⁻¹⁵) of three metrics, consistent with numpy's CPU-dependent vectorised routines.

Passes / days, M0 → M1 (bold = fails):

| Metric | Tier | AMD 2019–21 | AMD 2025–26 | MSFT 2019–21 | MSFT 2025–26 | INTC 2019–21 | INTC 2025–26 | NVDA 2019–21 | NVDA 2025–26 |
|---|---|---|---|---|---|---|---|---|---|
| M-BS-01 | A | 10/11 → 10/11 | 8/8 → 6/8 | 8/11 → 9/11 | 7/8 → 8/8 | 10/11 → 10/11 | 7/8 → 8/8 | 10/11 → 10/11 | 6/8 → 6/8 |
| M-BS-02 | A | 10/11 → 11/11 | **3/8** → **5/8** | 11/11 → 8/11 | 8/8 → 7/8 | 10/11 → **5/11** | 8/8 → 8/8 | 9/11 → **7/11** | 8/8 → **5/8** |
| M-BS-03 | A | 11/11 → 11/11 | 8/8 → 6/8 | 11/11 → 10/11 | 8/8 → 8/8 | 10/11 → 10/11 | 8/8 → 8/8 | 10/11 → 10/11 | 8/8 → **5/8** |
| M-BS-04 | A | 10/11 → 10/11 | **0/8** → 7/8 | 10/11 → 10/11 | 8/8 → 8/8 | 10/11 → 9/11 | 8/8 → 7/8 | **7/11** → 10/11 | 7/8 → **5/8** |
| M-BS-10 | A | 11/11 → 11/11 | 8/8 → 8/8 | 11/11 → 11/11 | 8/8 → 8/8 | 11/11 → 11/11 | 8/8 → 8/8 | 11/11 → 11/11 | 8/8 → 8/8 |
| M-OF-05 | A/B | 11/11 → 11/11 | **0/8** → **0/8** | 9/11 → 10/11 | **0/8** → **0/8** | **4/11** → 9/11 | 8/8 → 7/8 | 8/11 → 10/11 | **5/8** → **5/8** |
| M-OF-07 | A | **0/11** → **1/11** | **2/8** → **4/8** | **1/11** → **0/11** | **1/8** → **1/8** | **0/11** → **0/11** | 7/8 → **1/8** | 9/11 → **2/11** | **0/8** → **2/8** |
| M-OF-11 | A | **0/11** → 9/11 | **0/8** → **2/8** | **0/11** → **1/11** | **0/8** → **3/8** | **0/11** → **0/11** | **5/8** → 7/8 | **0/11** → 10/11 | **0/8** → **5/8** |
| M-OF-01 | B | 11/11 → 11/11 | **0/8** → **2/8** | 11/11 → 11/11 | **5/8** → **5/8** | 10/11 → 10/11 | 8/8 → 8/8 | 11/11 → 11/11 | 8/8 → 7/8 |
| M-OF-01s | B | 8/11 → 11/11 | 8/8 → 8/8 | 11/11 → 11/11 | 8/8 → 8/8 | 11/11 → 11/11 | 8/8 → 8/8 | 11/11 → 11/11 | 8/8 → 8/8 |
| M-OF-03 | B | **0/11** → **0/11** | **0/8** → **0/8** | **0/11** → **0/11** | **0/8** → **0/8** | **0/11** → **0/11** | **0/8** → **5/8** | **0/11** → **0/11** | **0/8** → **0/8** |
| M-OF-04 | B | 11/11 → 11/11 | 8/8 → **0/8** | 11/11 → 11/11 | 8/8 → **1/8** | 11/11 → 11/11 | 8/8 → 8/8 | 10/11 → 11/11 | 8/8 → **4/8** |
| M-OF-06 | B | **0/11** → 11/11 | **0/8** → **0/8** | **0/11** → 11/11 | **0/8** → **1/8** | **0/11** → 10/11 | **0/8** → 8/8 | **6/11** → 10/11 | **0/8** → 8/8 |

| Failed (cell, metric) pairs | M0 | M1 |
|---|---|---|
| Tier A (8 metrics × 8 cells) | 22 | 22 |
| Tier B (5 metrics × 8 cells) | 18 | 15 |

**What M1 repairs.**
* **Cancellation lifetimes (M-OF-06):** passes in 6 of 8 cells (M0: 0 of 8). Survival at 1 ms / 1 s / 60 s, AMD
  2019–21: real 0.755 / 0.327 / 0.044, M1 0.762 / 0.312 / 0.036, M0 0.999 / 0.617 / 0.118. The two 2025–26 small-tick
  cells still fail (ρ from 331 and 55 down to 62 and 6.3): the real fleeting share there (41 % and 27 % cancelled
  within 1 ms) is twice M1's (14 %), because the birth-class mix the model creates differs (unconditional marks).
* **Sweeps (M-OF-11):** passes in 3 cells (M0: 0); median ρ 0.5–4.5 against M0's 1.3–10.8. M0's market orders walked
  the book (3–36 % of groups took ≥ 2 levels; real 0.3–2 %); M1's stop at their limit, now slightly too often
  (0.03–0.4 %). The level-0 (hidden-only) share
  is produced where it is representable (AMD 2025–26: 14 % against 33 %; MSFT 2025–26: 28 % against 33 %), not where it
  is at the displayed touch (INTC 2019–21: 0 % against 5 %; EV-13).
* **Imbalance (M-BS-04):** repaired in AMD 2025–26 (0/8 → 7/8) and NVDA 2019–21.
* **Placement (M-OF-05):** repaired in INTC 2019–21; the 2025–26 small-tick cells still fail (the offset law does not
  depend on the spread or queue in M1; that is M2).

**What M1 does not repair.**
* **Clustering (M-OF-03):** median inter-arrival 10⁻¹·⁷ to 10⁻²·⁷ s against real 10⁻³·⁹ to 10⁻⁶·⁵ s (M0 10⁻¹·⁶ to
  10⁻²·⁶). Passes only in INTC 2025–26 (5/8). Excitation is increment 3.
* **Cancel position (M-OF-07):** fails in all 8 cells, and is worse than M0 where M0 passed (INTC 2025–26, NVDA
  2019–21). M1 cancels young orders, which sit at the back: 68–75 % of cancels at the best are in the last tenth of
  the queue in AMD and INTC 2019–21, against 23–26 % real. Real cancels also come from the front of the queue
  (6–70 % in the first tenth, against 1–48 % in M1). The hazard needs queue position: the C1 / C2 choice of
  increment 4, decided on queue-advance curves.

**What M1 breaks.**
* **L1 queue size (M-BS-02):** fails in 4 cells (M0: 1). In closed loop the bid queue is in the top real quintile
  26–87 % of the time (real about 20 %). The book drifts to long queues because no cancellation responds to queue
  size or position and the market orders stop at the best; the arrival rates then follow the state (M1 generates
  0.79–1.57× the real adds, 0.90–2.03× the market orders, 0.80–1.56× the cancels). This is the closed-loop drift that
  increment 4's calibration through the engine addresses (S2 diagnostics); it is also the first evidence for the
  state-dependent marks of M2.
* **Sizes (M-OF-04):** fails in three 2025–26 cells (M0: 0). Market-order sizes are drawn unconditionally and stop at
  the best, so on books with small queues (AMD 2025–26 queue quintile edges 6–138 shares) executed sizes shrink.
  Real sizes depend on the opposite depth: an M2 mark (`order_flow_models.md` §2.5).
* **Book shape and imbalance in NVDA 2025–26** (M-BS-03, M-BS-04): a consequence of the long queues.

**M-OF-01s does not discriminate.** M0, with no seasonality at all, passes it nearly everywhere (ρ 0.9–1.1). The
average real profile is 0.31–0.37 (RMS) away from flat, while two real days are typically 0.47–0.52 apart: at 5-min
resolution per type and side, day-to-day bursts swamp the seasonal shape. The metric needs a redesign before the
metric set is frozen (increment 5): coarser bins, pooled types, or a comparison with the era's mean profile. It was not
changed after seeing these results.

**Hidden flow (first pass).** Hidden share of aggressive volume, real against M1: 12–37 % against 4–42 % (median per
cell). The worst are the cells whose real hidden volume is mostly at the displayed touch or the midpoint, which M1 does
not produce (INTC 2019–21: 13.2 % against 3.8 %; EV-13, GAP-8).

## 9. Findings about the data

* **EV-12, deep quotes.** Replace legs are often placed about 7.5 % from the price (2,160 ticks on AAPL, 1,026 on
  PEP), just inside the 8 % band of Nasdaq market-maker quoting obligations [UNV]. Rows more than 200 ticks from the
  opposite best are 1.4–15 % of add and cancel rows on the four local stock-days; adds outside the modelled
  population are 1.3–5.1 % of non-replace adds on the development stocks. They hardly move the median inter-arrival
  time near the book, so they are not the reason for M0's clustering failure. Not generated by M1 (AS-33).
* **EV-13, hidden-only executions at the displayed touch.** On one-tick stocks, 97–99.6 % of the hidden-only groups
  with a known side execute at the displayed touch price without touching the displayed volume there, which displayed
  priority rules out for a hidden order resting at that price. They are 0.3–27 % of hidden volume across the
  development cells (largest on one-tick stocks in 2019–21); midpoint executions are another 8–45 %. Neither is
  representable in the engine; T-M3 classifies them on raw ITCH.
* **Hidden volume** is 12–38 % of aggressive volume on the development stocks (EV-02's range).
* **Two regimes inside era C** for AMD (Dec 2025 against May–Jun 2026, §3), and an early-close day in it.

## 10. Tests

| Suite | Result |
|---|---|
| Rust workspace | 87 passed, 2 ignored (81 + M1-1 … M1-6); clippy and fmt clean |
| `crates/mscl-flow/tests/observe.rs` | O-1 (new fields by hand), O-2 (live = replayed, new columns included), O-3 (new exposures against a per-order brute force) |
| `crates/mscl-flow/tests/m1.rs` | M1-1 validation; M1-2 compensators of every intensity, replace and same-size shares, truncated offsets, determinism; M1-3 common random numbers and ownership; M1-4 hidden adds; M1-5 warm start on PEP (223 real orders adopted, 2,283 deep quotes left); M1-6 lifetime inversion |
| Python | 42 passed (36 + PM1-1 … PM1-6): truncated MLE, IPF with and without day effects, C2 EM unbiased over replications, cell merging, real-day consistency (Σ planned exposure = Σ reactive exposure exactly), closed-loop exactness through the engine |

## 11. Design decisions and assumptions

* **Deviations from the plan** (`order_flow_models.md` §5.1): non-parametric planned hazard instead of a lognormal
  mixture; a piecewise-constant reactive hazard on drift instead of a Cox term; exact time change instead of thinning
  (thinning arrives with M3); pooled rates without day effects; spread bins per stock and era.
* **New assumptions:** AS-32 (hidden adds: displayed add sizes, constant rate × ADD seasonality, first-pass rate and
  placement) and AS-33 (the modelled population is orders placed 1–200 ticks from the opposite best; deep quotes are
  not generated).
* **Not identified from public data, reported as such:** the hidden-add rate and placement (increment 4, simulated
  moments); the market-order limit (the feed shows the levels consumed, cut short by the order's size); in-spread
  placement at spreads the book does not visit.
* **Screen convention:** early-close days are excluded (`HALF_DAYS`).

## 12. Next (increment 3)

M2–M4 as planned: state-dependent marks (offset and size by spread and queue; market-order size by opposite depth),
Hawkes excitation (the clustering failure), flow memory with its placebo test. The screen adds two targets for them:
the queue-length drift (M-BS-02) and the size failures (M-OF-04). Queue-position-dependent cancellation (M-OF-07) is
decided in increment 4 with the C1 / C2 comparison on queue-advance curves, together with the closed-loop calibration
of the hidden flow. M-OF-01s is redesigned before the metric set is frozen.

## 13. Reproduce

```bash
cd mscl_v2 && export PATH=$HOME/.cargo/bin:$PATH
cargo test --release -p mscl-flow                     # O-1…O-3, M0-1…M0-4, M1-1…M1-6 (M0-4, M1-5 need local PEP)
PYTHONPATH=python .venv/bin/python -m pytest -q python/tests/test_m1.py
# n65 (static musl flow-extract / flow-sim in bin/, project venv .venv):
sbatch --array=0-19%10 scripts/cluster/n65_flow_extract.sh
sbatch --array=0-3 scripts/cluster/n65_m1_prep.sh           # bins, M1 day stats, LOO fits, held-out LL, real stats
sbatch --array=0-319%10 scripts/cluster/n65_m1_sims.sh      # tasks: runs/stage7_inc2/screen_tasks.txt (M1 and M0)
sbatch --array=0-59%10 scripts/cluster/n65_m1_recov.sh      # INTC fit, AMD fit, INTC react
PYTHONPATH=python .venv/bin/python -m mscl_v2.exp.m1_screen report runs/stage7_inc2/m1_screen.json
PYTHONPATH=python .venv/bin/python -m mscl_v2.exp.m1_recovery analyze runs/stage7_inc2/m1_recovery.json \
  INTC:A:fit AMD:A:fit INTC:A:react
.venv/bin/python scripts/cluster/aggregate_flow.py > runs/stage7_inc2/flow_extract_summary.json
```
