# Stage 7, increment 1: flow observer, first benchmark metrics, M0 baseline end to end

**Date:** 2 Dec 2026.

**Scope:** the measurement layer that every later Stage 7 model is fitted on and judged by, and the first model of the
candidate ladder (M0, the Poisson baseline B-POI), run through the whole loop:

real day → flow tables → fit → simulation from the real book → the same flow tables → metrics → real-to-real bands.

**Delivered:**
* `crates/mscl-flow`: the flow observer (`observe.rs`), its Arrow tables (`tables.rs`) and the M0 generator (`m0.rs`);
* tools `flow-extract` (real day → flow tables) and `flow-sim` (warm start from the real book, then a background
  model; the observer records it);
* Python: `bench/` (table loading, 12 metrics, R2R bands and the pass test), `calib/m0.py` (M0 estimator with
  day-block bootstrap), `exp/` (M0 development screen, M0 recovery);
* flow tables for all 491 real symbol-days on n65;
* the M0 recovery check and the M0 development screen on 4 stocks × 20 days.

## 1. What was built

| Component | Location | Content |
|---|---|---|
| Flow observer | `crates/mscl-flow/src/observe.rs` | Reads only the public feed events of an engine stream. Writes one row per book-changing event (ADD, CANCEL, PCANCEL, MKT aggressor group), with offsets in ticks from the same-side and opposite best, queue position and age for cancels, the aggressor group's size, levels and hidden part, and the book state before the event. Also order lifetimes, a 100-ms book grid, and exact exposure integrals (orders, volume and level presence at each distance from the opposite best). As a kernel `Recorder` it records simulations live |
| Tables | `tables.rs` | `<stem>.flow.arrow`, `.orders.arrow`, `.grid.arrow` (LZ4, 65,536-row batches) and `<stem>.flow.json` |
| M0 generator | `m0.rs` | Cont–Stoikov–Talreja on the real tick grid: adds at rate λ_s(i) at distance i from the opposite best, whole-order cancels at rate θ_s(i) per resting background order (uniform choice within the level), market orders at rate μ_s with empirical sizes. Exact simulation by a time change: one Exp(1) budget per event, rescaled after every engine batch, so event k always uses block k of its streams (common random numbers). Never cancels strategy orders |
| Tools | `crates/mscl-tools/src/bin/flow_extract.rs`, `flow_sim.rs` | Real day from the feed start → flow tables; warm start at T0 from the real book (the real stream stops there), then the model until T1 |
| Metrics | `python/mscl_v2/bench/metrics.py` | Tier A: M-BS-01 spread by time of day, M-BS-02 L1 queue size, M-BS-03 book shape, M-BS-04 imbalance, M-BS-10 empty-side time, M-OF-05 placement offsets by spread, M-OF-07 cancel queue position, M-OF-11 sweep profile. Tier B: M-OF-01 rates, M-OF-03 inter-arrival times, M-OF-04 sizes, M-OF-06 cancellation-lifetime survival |
| R2R | `bench/r2r.py` | Band = 90 % quantile of real-to-real distances; pass if d(sim, real) ≤ band; metric passes unless the pass rate is significantly below 0.9 (exact binomial, α = 0.05); ρ = d / median R2R |
| M0 estimator | `python/mscl_v2/calib/m0.py` | Pooled MLE (counts / exposure), maximum distance D covering 99.5 % of adds, day-block bootstrap |
| Drivers | `python/mscl_v2/exp/m0_screen.py`, `m0_recovery.py`; `scripts/cluster/n65_*` | Leave-one-day-out fits, closed-loop runs, statistics, report |

**Python on n65.** A project venv (`/wd/users/s24124/mscl_v2/.venv`, from the miniconda base interpreter; the user's
`py_env` untouched) with the locked numpy 2.5.5 and pyarrow 26.0.1, so simulations and statistics run on the
cluster and only small JSON results come back. Python is 3.13.5 there, 3.12.3 on the login node.

## 2. The flow observer: definitions and why they are safe

**Public events only.** Nothing private (owners, order types, inbound messages) is read, so everything in the tables
is observable in real data, and a simulated run is measured exactly as a real day.

**Two conventions forced by the real feed** (registered as assumptions):
* **AS-30, hidden-trade side.** Nasdaq fills the side of non-cross `P` messages with `B` whatever the resting side
  (7,178 of 7,178 on AAPL, 30 Dec 2019). The observer never reads that field. A hidden-only aggressor group gets its
  side from its average price against the quotes before it, and none at the exact midpoint.
* **AS-31, replaces.** A replace is a delete immediately followed by an add on the same side in the same nanosecond,
  which is how both an ITCH `U` and an engine replace reach the feed.

**Exactness.** Every book change is a row and carries the state before it, so occupation times (the denominators of
the queue-reactive estimator, eq. 6) are exact. The exposure integrals are exact as well (test O-3).

**Identity (test O-2).** A matching-mode run recorded live, and the same run's public events replayed through a fresh
engine as an ITCH-like stream (hidden sides overwritten with `B`), give identical flow rows, lifetimes, grid samples,
exposure and counts. The check covers 3 × 150,000 messages with replaces, sweeps, hidden-only groups and resting
remainders. Real and simulated data therefore go through identical code.

**Bug fixed in the increment-5 trades table.** `itch-replay` grouped hidden executions by the `P` side field, so
every hidden-only group was labelled seller-initiated, and a hidden execution next to visible ones on the sell side
split the group. Grouping and labelling now follow AS-30 (`crates/mscl-data/src/replay.rs`; test D-2 updated). The
trades tables written on n65 in increment 5 carry the old labels and should be regenerated before any use; the flow
tables supersede them for Stage 7.

## 3. Real flow tables (n65, all 491 symbol-days; `runs/stage7_inc1/flow_extract_summary.json`)

| Quantity | Value |
|---|---|
| Symbol-days | 491, all clean (0 observer anomalies, 0 unknown references, 0 seeds) |
| Rows | 381.2 M adds, 364.9 M cancels, 1.5 M partial cancels, 16.6 M aggressor groups |
| Replace pairs | 152.9 M (40 % of adds) |
| Hidden-only aggressor groups | 5.06 M, of which 1.73 M at the exact midpoint (10.4 % of all groups have no identifiable side) |
| Extraction time | 5,637 CPU-s in total (1–10 s per symbol-day on the login node) |

**New evidence, EV-11** (`analysis/empirical_evidence.md`): replace legs per add are 0.13–0.16 in 2019–21 and
0.48–0.52 in 2025–26; midpoint hidden-only groups rise from 6.5–7.7 % to 8.9–13.7 %. Calibration within era is
therefore necessary at least for the replace mark.

**Tick grid (T-M1 spot check; `runs/stage7_inc1/tick_check.txt`).** In all 491 symbol-days, including the three 2026 days, at most 0.02 % of adds lie off
the $0.01 grid (EA, COST, NFLX), and none lie on a half-penny. No sample stock quoted in $0.005 increments on any
sample day, so the $0.01 profile and the tick-based offsets hold for all of them. This settles the tick question
of T-M1 for the data on hand; days acquired later (G4) need the same check.

## 4. Metrics and real-to-real bands

Units are stock-day windows 09:45–15:45 (design D-D). Book-state metrics use the 100-ms grid (time-weighted),
order-flow metrics the flow rows. Fixed conventions (`bench/metrics.py` docstring):
* W1 standardised by the pooled IQR of the two samples, so real–real and simulated–real distances use one rule;
* conditional distributions are compared by total variation per bin, skipping bins with fewer than 200 events in
  either unit; no usable bin means "insufficient data", never a pass;
* stock-specific bin edges (queue-size and depth terciles) come from the stock's pooled real units of the era.

**Development simplifications** (to be removed for confirmation runs):
* one regime class per era: with 9–11 days per era, volatility terciles are not possible;
* eras: A = 2019-01 … 2021-08 (11 days), C = 2025-11 … 2026-06 (9 days);
* the test has little power: with 11 days a metric is rejected only at ≤ 7 passes, with 9 days at ≤ 5;
* bands built across a whole era also reward a simulation that is close to the era's average (as noted in
  `benchmark_design.md` §3.3), so a pass of a book-state metric is weak evidence. A failure is strong.

## 5. M0 end to end

### 5.1 Estimator and generator

The fit is counts over exact exposure, pooled over days. Example (one day, 30 Dec 2019): INTC adds 7.2 / 7.8 orders
per second on the bid / ask, 0.18 / 0.15 market orders per second, and per-order cancel rates of 0.30 / 0.38 s⁻¹ at
one tick from the opposite best, falling to 0.01–0.02 s⁻¹ five ticks away.

A 6-hour closed-loop run (09:45–15:45 from the real book) takes 2.7 s (PEP) to 7.7 s (INTC) on the login node for 30
Dec 2019. On the n65 nodes the median per stock is 26–83 s, with a maximum of 613 s for NVDA on 12 Jun 2026, whose
fitted M0 generates 3.2 M adds in 6 hours (12 times its 2019 median; INTC 4 times).

### 5.2 Recovery through the engine (EXP-2a for the baseline; `runs/stage7_inc1/m0_recovery.json`)

Truth: M0 fitted on all 11 era-A days. Twenty datasets of 40 synthetic days per stock (INTC large-tick, AMD small-tick).
Each synthetic day starts from a real 09:45 book and runs M0 until 15:45. Each dataset is refitted with the real-data
estimator, with 90 % day-block bootstrap intervals (B = 200).

| Parameter group | INTC coverage | INTC rel. bias | INTC rel. RMSE | AMD coverage | AMD rel. bias | AMD rel. RMSE |
|---|---|---|---|---|---|---|
| add_rate (i = 1…5, both sides) | 0.89 | -0.01 % | 0.13 % | 0.90 | -0.01 % | 0.11 % |
| cancel_rate (i = 1…5, both sides) | 0.89 | +0.01 % | 0.17 % | 0.87 | +0.00 % | 0.13 % |
| mkt_rate (both sides) | 0.85 | +0.04 % | 0.23 % | 0.95 | +0.00 % | 0.15 % |
| mean add size | 0.85 | -0.00 % | 0.04 % | 0.90 | -0.00 % | 0.04 % |
| mean mkt size | 0.85 | -0.09 % | 0.60 % | 0.90 | +0.07 % | 0.41 % |

* **Gate (coverage ≥ 0.8 for identified groups): passed** for every group in both tick regimes. Coverage is
  0.85–0.95. The single-parameter groups have 20 intervals each (one per dataset), so their coverage carries a
  binomial standard error of about 0.08; the near-touch rate groups have 200 intervals each.
* **Bias.** No group's mean relative bias exceeds 0.1 %. The largest standardised mean bias over the 10 near-touch
  rates is 2.6 SE (INTC add rates), consistent with chance across 10 parameters.
* **Maximum distance D**, chosen to cover 99.5 % of adds: 161 ticks (INTC) and 189 ticks (AMD).
* **What this establishes.** The chain generator → engine → observer → estimator → bootstrap is unbiased with
  credible intervals for M0's identified parameters, including market-order sizes passed through the engine. It is
  the EXP-2a design (20 datasets × 40 days × 2 regimes) applied to the baseline; the full EXP-2a for the selected model
  is increment 5.
* **A correction to an early smoke test.** On one day (INTC, 30 Dec 2019) the mean executed market-order size came
  back 4 % low. With 20 × 40 days the bias is −0.09 %. The single-day gap was sampling noise of a heavy-tailed size
  distribution, not truncation by the engine.

### 5.3 Development screen (`runs/stage7_inc1/m0_screen.json`)

M0 fitted leave-one-day-out within each era; each day simulated from its real 09:45 book with 2 seeds (merged); 160
closed-loop runs, all clean.

Passes of simulated days / days evaluated, with the median ρ (distance over the median real-to-real distance; 1 =
as different as two real days of the era) in brackets. **Bold ✗** = the metric fails (pass rate significantly below
0.9). A = era 2019–21, C = era 2025–26.

| Metric | Tier | AMD A | AMD C | MSFT A | MSFT C | INTC A | INTC C | NVDA A | NVDA C |
|---|---|---|---|---|---|---|---|---|---|
| M-BS-01 spread distribution by time of day | A | 10/11 (0.3) | 8/9 (0.7) | 8/11 (0.7) | 8/9 (1.2) | 10/11 (0.8) | 8/9 (0.1) | 10/11 (1.1) | 7/9 (0.2) |
| M-BS-02 L1 queue size (log1p), each side | A | 10/11 (0.9) | **3/9 (1.6) ✗** | 11/11 (1.0) | 9/9 (0.9) | 10/11 (1.1) | 9/9 (1.2) | 9/11 (1.4) | 9/9 (0.7) |
| M-BS-03 book shape d = 0…19 ticks | A | 11/11 (1.0) | 9/9 (0.2) | 11/11 (0.6) | 8/9 (0.8) | 10/11 (0.5) | 9/9 (0.7) | 10/11 (0.6) | 9/9 (0.8) |
| M-BS-04 L1 imbalance | A | 10/11 (0.8) | **0/9 (3.1) ✗** | 10/11 (0.8) | 9/9 (0.6) | 10/11 (1.3) | 9/9 (1.0) | **7/11 (1.6) ✗** | 8/9 (0.9) |
| M-BS-10 share of time with an empty side | A | 11/11 (0.0) | 9/9 (0.0) | 11/11 (0.0) | 9/9 (0.0) | 11/11 (0.0) | 9/9 (0.0) | 11/11 (0.0) | 9/9 (0.0) |
| M-OF-05 ADD placement offset by spread bin | A/B | 11/11 (1.2) | **0/9 (4.6) ✗** | 9/11 (1.4) | **0/9 (4.2) ✗** | **4/11 (1.5) ✗** | 9/9 (1.2) | 8/11 (1.3) | 6/9 (1.7) |
| M-OF-07 cancel queue-position profile at the best | A | **0/11 (1.9) ✗** | **2/9 (1.7) ✗** | **1/11 (2.5) ✗** | **1/9 (1.7) ✗** | **0/11 (3.1) ✗** | 8/9 (1.1) | 9/11 (0.8) | **0/9 (2.3) ✗** |
| M-OF-11 sweep profile by opposite depth | A | **0/11 (5.0) ✗** | **0/9 (4.2) ✗** | **0/11 (9.2) ✗** | **0/9 (9.6) ✗** | **0/11 (7.8) ✗** | 6/9 (1.6) | **0/11 (5.5) ✗** | **0/9 (3.7) ✗** |
| M-OF-01 event rates by type, side, 5-min bin | B | 11/11 (0.9) | 9/9 (1.6) | 11/11 (0.8) | 9/9 (1.1) | 10/11 (0.8) | 9/9 (0.7) | 11/11 (0.7) | 9/9 (0.9) |
| M-OF-03 inter-arrival times (log10 s) | B | **0/11 (6.9) ✗** | **0/9 (41.7) ✗** | **0/11 (5.7) ✗** | **0/9 (19.9) ✗** | **0/11 (12.4) ✗** | **0/9 (3.6) ✗** | **0/11 (6.3) ✗** | **0/9 (11.7) ✗** |
| M-OF-04 ADD and MKT size distributions | B | 11/11 (0.9) | 9/9 (0.7) | 11/11 (0.9) | 9/9 (0.8) | 11/11 (0.7) | 9/9 (1.2) | 10/11 (0.6) | 9/9 (0.8) |
| M-OF-06 cancellation-lifetime survival (KM) | B | **0/11 (17.4) ✗** | **0/9 (252.9) ✗** | **0/11 (8.3) ✗** | **0/9 (54.6) ✗** | **0/11 (62.0) ✗** | **0/9 (8.2) ✗** | **6/11 (11.9) ✗** | **0/9 (73.8) ✗** |

**Where M0 fails, and why** (pooled over days; `diagnostics` in the JSON):

| Metric | Real | M0 | Missing component |
|---|---|---|---|
| M-OF-06 lifetimes | 9–42 % of cancelled orders die within 1 ms (S(1 ms) = 0.58–0.91) | none (S(1 ms) ≈ 1.00) | Fleeting component of the cancellation model (C2, increment 2) |
| M-OF-03 inter-arrival | median gap 10⁻³·⁹ to 10⁻⁶·⁵ s | 10⁻¹·⁶ to 10⁻²·⁶ s | Excitation (Hawkes, increment 3) and same-nanosecond bursts |
| M-OF-11 sweeps | groups taking ≥ 2 levels: 0.3–2 %; hidden-only groups 5–33 % | ≥ 2 levels: 3–34 %; hidden-only 0 % | Market-order size conditional on opposite depth (marks, increment 3); hidden flow (increment 2) |
| M-OF-07 cancel position | at large-tick bests, cancels concentrate at the back of the queue (INTC 2019–21: 47 % in the last two deciles) | uniform within the level (20 %) | State- and position-dependent cancellation (C1 / C2 reactive hazard) |
| M-OF-05 placement (small-tick, 2025–26) | offsets depend on the spread | M0 places by distance from the opposite best only | State-dependent offsets (marks) |
| M-BS-02 / 04 (AMD 2025–26), M-BS-04 (NVDA 2019–21) | — | L1 queue sizes and imbalance off | Queue-reactive baselines (increment 2) |

**What the passes mean.** M0 is a deliberately weak baseline, and it fails 5 of the 8 Tier A metrics (M-BS-02, M-BS-04, M-OF-05, M-OF-07, M-OF-11) in at least one
stock-era cell, and every lifetime and timing metric everywhere. That the metrics separate it so clearly is the first
check that they discriminate. The book-state passes are weak evidence (§4): with 9–11 days the test rejects only
large failures. Several ρ well below 1 (AMD spreads 0.26, INTC 2025–26 spreads 0.14, NVDA 2025–26 spreads 0.18)
show a simulation fitted on other days of the era sitting closer to each day than real days sit to one another; the
regime-matched bands of the confirmation design are meant to remove exactly that effect.

**A metric that does not do its job yet.** M-OF-01 (event rates by type, side and 5-minute bin) passes in every
cell, although M0 has no intraday seasonality. As defined it compares rate levels, and the day-to-day differences in
overall activity dominate its band. A shape version (rates divided by the day's mean rate) is added with the
seasonality model in increment 2, and the level version stays as a separate statistic.

## 6. Test results

| Test | Content | Result |
|---|---|---|
| O-1 | Hand-built feed: offsets, replace pair, queue positions, buy group clearing a level with its resting remainder, hidden-only group above the mid, four-level sell sweep with a hidden execution, lifetimes, grid, exposure | Pass (exact rows) |
| O-2 | Live vs replayed identity, 3 seeds × 150,000 messages | Identical tables |
| O-3 | Exposure integrals vs brute-force integration of the public book | Equal (relative 10⁻⁹) |
| M0-1 | Parameter validation | Pass |
| M0-2 | One-hour free run with a chaos strategy: adds and market orders by side within 5 SD of λT; cancels by distance within 5 SD of θ × exposure; no background cancel of a strategy order, none rejected; deterministic | Pass |
| M0-3 | Common random numbers: a non-trading MBO subscriber leaves > 10,000 background events identical; with a trading strategy, identical until its first order | Pass |
| M0-4 | Warm start on real PEP (30 Dec 2019): M0 continues from the real book and cancels real resting orders; book valid; no observer anomaly | Pass |
| PF-1…PF-5 | Kaplan–Meier, distance properties (0 on itself, symmetric, TV in [0, 1], one-sided M-BS-10), binomial sizes of `statistical_fidelity.md` §4, M0 estimator and bootstrap on synthetic counts, real-unit statistics | Pass |
| Regression | `cargo test --release --workspace` (81 passed, 2 ignored, including the real-data replays); `cargo clippy` and `cargo fmt --check` clean; Python 36 passed | Pass |

PIO-1 compares the commit recorded in the compiled extension with `HEAD`, so it needs `maturin develop` after each
commit (it failed with the extension built before the increment-5 commit, then passed after the rebuild).

## 7. Design decisions and assumptions

| Item | Decision |
|---|---|
| One observer for real and simulated data | The benchmark's "identical code" convention made structural: estimators and metrics never see engine internals |
| M0 distances from the opposite best (CST), not the same-side best | Adds never cross, the total add rate is state-free, and the estimator needs only counts and the exposure integrals |
| M0 has no partial cancels, hidden flow or seasonality | As specified for the baseline (`order_flow_models.md` §5); partial cancels are 0.4 % of cancels |
| Bin edges per stock and era from pooled real units | Fixed before any simulated unit is scored |
| AS-30, AS-31 | Registered in `assumptions_and_limitations.md` |

## 8. Next (increment 2)

M1 as planned in `implementation_roadmap.md` (Stage 7 increments): seasonality, queue-reactive baselines on state
cells, cancellation C2 with a fleeting component, hidden adds, replace pairs. The screen says where M0 falls short:
no fleeting cancellations, no clustering, no hidden flow, depth-blind market-order sizes, position-blind cancels.
Increment 2 adds the components for the first three and a state-dependent cancel hazard; increment 3 the marks.
M-OF-01 gets its shape version; the screen is rerun for M1 against the same bands.

## 9. Reproduce

```bash
cd mscl_v2 && export PATH=$HOME/.cargo/bin:$PATH
cargo test --release -p mscl-flow                        # O-1…O-3, M0-1…M0-4 (M0-4 needs local PEP data)
PYTHONPATH=python .venv/bin/python -m pytest -q python/tests/test_flow.py
./target/release/flow-extract data/nasdaq/itch/2019-12-30 PEP data/flow/real/2019-12-30
# n65 (static musl flow-extract / flow-sim in bin/, project venv .venv):
sbatch --array=0-19%10 scripts/cluster/n65_flow_extract.sh
sbatch --array=0-3 scripts/cluster/n65_m0_prep.sh
sbatch --array=0-159%40 scripts/cluster/n65_m0_sims.sh       # tasks: runs/stage7_inc1/m0_screen_tasks.txt
sbatch --array=0-39%40 scripts/cluster/n65_m0_recov.sh
PYTHONPATH=python .venv/bin/python -m mscl_v2.exp.m0_screen report runs/stage7_inc1/m0_screen.json
PYTHONPATH=python .venv/bin/python -m mscl_v2.exp.m0_recovery analyze runs/stage7_inc1/m0_recovery.json INTC:A AMD:A
.venv/bin/python scripts/cluster/aggregate_flow.py > runs/stage7_inc1/flow_extract_summary.json
```
