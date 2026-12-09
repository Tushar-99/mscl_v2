# Stage 8, increment 6: EXP-5 on the development data

Status: committed. It builds on increments 3–5 (commit 7a7f802). The run is n65 array 180999 (370 main + 126 background
shards; 482 completed, 14 killed on node n176), the resubmission of those 14 shards as array 181587 (all completed) and the
analysis job 181588 (9 Dec, 14:51–14:58 IST). The design and analysis rules (§2, §3) were fixed before any result was seen.
§4 is generated from the results by `python -m mscl_v2.exp.exp5_report`.

## 1. Summary

| Item | What | Result |
|---|---|---|
| Fork driver | `crates/mscl-tools/src/bin/exp5.rs`: one warm pass per stock-day; at each entry time the process forks once per seed. Each copy ends the real stream, reseeds, installs the agents, places the hypothetical order and runs to t_a + H + 10 s | A copy equals a fresh closed-loop run warm-started at the same time: same event-log hash over > 100 k records (`crates/mscl-tools/tests/fork.rs`). The test fails if the background or the simulation is not reseeded |
| Kernel | `Sim::warm_advance`, `end_replays`, `reseed`; `M1::reseed` (`crates/mscl-kernel/src/lib.rs`, `crates/mscl-flow/src/m1.rs`). `warm()` = `apply_replays_before` + warm end, unchanged in effect | Every existing warm-start test passes unchanged (§5) |
| Reference | The real day replayed with the hypothetical order (EV-06 generalised): strict / exact / upper; touch, trade-through; MBP power law n = 1, 2, 3; FIFO queue ahead; mids | Inside the same binary, on the same entries |
| Design | 76 stock-days (4 stocks × 19 non-half development days), 3,000 entries each; 8 seeds, 256 for 300 time-stratified entries | 98,400 simulated runs per stock-day, 7.5 M in total (+ 1.8 M background-alone) |
| Analysis | `python/mscl_v2/exp/exp5_analysis.py`: the acceptance rule of `execution_validation.md` §3 for M-EX-01…05, Holm, TOST; naive rules; latency; E-4 | §4 |
| Report | `python/mscl_v2/exp/exp5_report.py`: tables and the G8 evaluation as written | §4 |
| Pilot | n65 job 180996 (NVDA 12 Dec 2025, 40 entries): 1,312 runs, 0 failed, 3.0 CPU-s per 60-s run and 11 CPU-s per 300-s run on the busiest stock-day; background alone 2.3 CPU-s | Cost model for the sharding (§2.4) |
| Result | All 76 stock-days in both arms, 0 failed runs; 3,024 of 9,630 fine cells × horizons pass M-EX-01…05 (31 %); simulated passive orders under-fill (1,049 of the 1,551 failing M-EX-01 any cells × horizons); markouts fail most (11 / 643 pass at 0.1 s); the background alone passes more than the selected configuration (1,280 vs 1,129 of 2,680); a queue-position rule on the real replay passes 100 % of days | **G8's EXP-5 condition is not met as written; the G8 decision is the user's** (§4, `runs/stage8_inc6/failing_cells.csv`) |

## 2. Design (`execution_validation.md` §2, `experimental_protocol.md` EXP-5)

### 2.1 Entries

* 3,000 decision times t_e per stock-day, uniform within 13 equal time-of-day strata of [09:45, 15:38).
* Each entry is one hypothetical non-cancelling limit order:
  * side: buy or sell;
  * size Q: 1 lot (100 shares), the day's median ADD size, 5 × median ADD (when the median ADD is 100 shares, the first
    two levels have the same size; they stay separate design levels);
  * placement: join the best; one tick behind; inside at best + 1 tick (only when the spread is ≥ 3 ticks);
  * entry latency L: 0, 50 µs, 1 ms. The price is set from the real book at t_e; the order arrives at t_a = t_e + L.
* Horizon H = 60 s. For the deep-queue entries it is 300 s. Deep-queue entries are on large-tick days (median spread one
  tick) and are join entries whose queue ahead is in the top third of the day's join entries (17 % of the entries on
  NVDA 12 Dec 2025).
* Each run continues 10 s past H, for the markouts.
* Entries whose price would cross at arrival are kept in the files and dropped in the analysis.

### 2.2 Simulation: the selected Stage 7 configuration

For a held-out day d of stock-era (S, E):

* **Background.** The M3 parameters fitted without day d (`loo_<d>.json`), scaled by the agent fit's background
  scale.
* **Agents.** The labc fit of the fold that does not contain d.
* **Experiment.** Experiment 13 (m3qdrx, wide bounds) for era A and MSFT C; Experiment 12 (m3qdr, default bounds)
  for AMD C, INTC C and NVDA C (`reports/stage7_increment10.md` §2).
* **Warm start.** One pass through the real day with the background in its warm mode (M1 mirrors the feed and records
  each order's history). At t_e it adopts the resting orders. Then the copy runs closed loop.
* **Second arm, `bg`.** The m3qdrx background alone: unscaled, no agents, 8 seeds, same entries. Stage 7 found it
  better on Tier A order-flow metrics (51 vs 38 of 64). This arm shows what the agents do to fills.

### 2.3 Deviations from the written design

| Written | As run | Why |
|---|---|---|
| M4 warm start | The selected Stage 7 configuration (M3qdr / M3qdrx + labc agents) | M4 was rejected in Stage 7 (increment 7); this is the configuration G7 closed on |
| 32 seeds × 8 parameter draws (256 runs) for the sub-design | 256 seeds at the point estimate; p_sim is the mean over seeds | There is no posterior to draw from: EXP-2a bootstrap coverage is < 0.8 in most groups and the agent parameters are not identified (G7). Parameter uncertainty is therefore **not** in the simulated spread |
| Confirmation block | Development data | The confirmation block waits for G4 data (S9). This is development-grade evidence, as G8 asks |
| ≈ 1–2 CPU-h per stock-day (`computational_requirements.md` §3) | Up to ≈ 100 CPU-h on the busiest era-C stock-days | Era-C days run ~30× more events per second than the EV-01 rates the estimate used |
| Real-order survival (§4) as a secondary check | Not run in this increment | It is a consistency check only (EV-09). The cancel-position profile M-OF-07 is the Stage 7 screen's (`reports/stage7_increment10.md`) |

### 2.4 Running

* `scripts/cluster/n65_exp5.sh` runs as an array on `day,lowpr`, with requeue, from `/wd/users/s24124/mscl_v2_s8`.
  The binary is a static musl build (sha256 51c5fbab…). After it was built, the source only got a type alias and
  rustfmt (no change in behaviour).
* Each task runs one shard of one stock-day (`--shard I/N`, the entries split evenly). Shard counts follow the ITCH
  size (≤ 16 main, ≤ 8 background), largest first.
* A finished shard writes `STEM.json` and is skipped on a rerun, so preemption or a resubmission redoes only what is
  missing.
* The QOS cap is 300 CPUs per user (37 eight-core tasks at a time).
* `scripts/cluster/n65_exp5_analyze.sh` runs after the array (`afterany`).
* A local watcher copies the results back, resubmits any missing shard (up to two rounds), reruns the analysis, and
  fills §4.

## 3. Analysis rules (fixed before the results)

* Failed or rejected runs and entries crossing at arrival are dropped. Sides are pooled.
* **Cell** (the written definition, "fine"): placement × Q × queue-ahead tercile × spread bin (1, 2, ≥ 3 ticks) ×
  volatility tercile.
  * Queue-ahead terciles (per placement) and 5-min realised-volatility terciles are cut per stock-era over all its
    entries. Inside entries have no queue ahead.
  * The "coarse" cell pools spread and volatility (secondary).
* A cell-day is evaluated with ≥ 5 entries. A cell needs ≥ 3 evaluated days.
* **M-EX-01** (any and full fill by h ∈ {0.1, 1, 10, 60} s):
  * R = [p_strict, p_upper];
  * B = q90 over day pairs of |p_exact(i) − p_exact(j)|;
  * p_sim = the mean over entries of the share of seeds filled;
  * a day passes if dist(p_sim, R) ≤ B.
* **M-EX-02:** survival of the time to first fill on a grid of 0.1–60 s. Distance = mean squared difference; band = q90
  of the exact rule's day-pair distances.
* **M-EX-03:** fill ratio at 10 and 60 s, in bins {0, (0, ½], (½, 1), 1}; total variation; R2R. Q > 1 lot only.
* **M-EX-04:** E[A(t_a + h) / A(t_a)] for orders with a queue ahead; mean absolute difference over h; R2R.
  * Replay: the FIFO queue ahead.
  * Simulation: the displayed quantity ahead in the engine's queue.
* **M-EX-05:** markouts ε(m_{t_f + h} − P) / m_{t_e} in bp of first fills; W1; R2R; ≥ 5 fills on each side.
* **Pass:** a cell × h passes when ≥ 90 % of its evaluated days pass (as written).
* **Also reported:**
  * the one-sided binomial p-value of H0 π ≥ 0.9, Holm-adjusted within M-EX;
  * TOST of the pooled day differences with margin B (day-bootstrap 90 % interval inside ±B).
* **Naive rules** (touch, trade-through, MBP n = 1, 2, 3) go through the same M-EX-01 rule.
* **G8, EXP-5 part, as written:** no Tier A M-EX metric fails for small orders (`experimental_protocol.md` EXP-5
  "Failure"). Cell by cell, every evaluated fine cell × h of M-EX-01 (any, full) and M-EX-02…05 must pass.
  * All three sizes count as small (5 × median ADD is the upper end of the no-reaction range).
  * The verdict restricted to 1 lot and median ADD is given beside it.
  * Every development day counts as a normal regime; no stress classification exists before EXP-8.
  * If G8 is not met as written, the failing cells are reported and the decision is the user's.

## 4. Results

<!-- EXP5_RESULTS -->

*Generated by `python -m mscl_v2.exp.exp5_report` from `runs/stage8_inc6/exp5_results.json.gz` (the uncompressed copy is in `/var/tmp/s24124/store/stage8_inc6/`).*

### R1. Runs

| Arm | Stock-days | Runs | Failed runs | Entries kept | Dropped (crossed at arrival) | CPU-h (simulation) |
|---|---|---|---|---|---|---|
| Selected | 76 | 7,478,400 | 0 | 227,993 | 7 | 1034 |
| Background alone | 76 | 1,824,000 | 0 | 227,993 | 7 | 178 |

* Arm `main`: 76 of 76 stock-days complete.
* Arm `bg`: 76 of 76 stock-days complete.

### R2. G8 (EXP-5 part) as written

G8's EXP-5 condition is **not met** as written: 6606 of 9630 evaluated fine cells × horizons of M-EX-01…05 fail the ≥ 90 %-of-days rule (4059 of 6161 for 1 lot and median ADD). Of the 3229 failing M-EX-01 cells × horizons, 405 have a zero band: the replay fill probability is the same on every day (397 of them 0 under every rule), so any simulated fill fails there. The decision on G8 is the user's (failures are listed below and in `runs/stage8_inc6/failing_cells.csv`).

### R3. Selected configuration: cells × horizons passing, fine cells (the written cell definition)

| Metric | 1 lot | median ADD | 5x median ADD | All | Holm rejections (of cells × h) | TOST equivalent |
|---|---|---|---|---|---|---|
| M-EX-01 any | 379 / 900 | 390 / 892 | 360 / 888 | **1129 / 2680** | 84 | 1726 / 2680 |
| M-EX-01 full | 356 / 900 | 365 / 892 | 281 / 888 | **1002 / 2680** | 138 | 1558 / 2680 |
| M-EX-02 | 61 / 225 | 69 / 223 | 57 / 222 | **187 / 670** | 21 | – |
| M-EX-03 | – | 8 / 24 | 58 / 444 | **66 / 468** | 55 | – |
| M-EX-04 | 107 / 208 | 114 / 206 | 109 / 206 | **330 / 620** | 3 | – |
| M-EX-05 | 122 / 840 | 131 / 851 | 57 / 821 | **310 / 2512** | 486 | – |

### R4. Coarse cells (placement × Q × queue-ahead tercile; secondary)

| Metric | 1 lot | median ADD | 5x median ADD | All | Holm rejections (of cells × h) | TOST equivalent |
|---|---|---|---|---|---|---|
| M-EX-01 any | 80 / 204 | 87 / 204 | 66 / 204 | **233 / 612** | 46 | 430 / 612 |
| M-EX-01 full | 81 / 204 | 77 / 204 | 63 / 204 | **221 / 612** | 70 | 392 / 612 |
| M-EX-02 | 12 / 51 | 16 / 51 | 5 / 51 | **33 / 153** | 17 | – |
| M-EX-03 | – | 5 / 10 | 5 / 102 | **10 / 112** | 44 | – |
| M-EX-04 | 31 / 45 | 28 / 45 | 30 / 45 | **89 / 135** | 0 | – |
| M-EX-05 | 22 / 204 | 19 / 204 | 17 / 204 | **58 / 612** | 263 | – |

### R5. By stock-era (fine cells, all sizes; passing / evaluated)

| Stock-era | M-EX-01 any | M-EX-01 full | M-EX-02 | M-EX-03 | M-EX-04 | M-EX-05 |
|---|---|---|---|---|---|---|
| AMD A | 136 / 280 | 133 / 280 | 25 / 70 | 21 / 72 | 40 / 70 | 39 / 245 |
| INTC A | 115 / 216 | 106 / 216 | 12 / 54 | 4 / 36 | 33 / 54 | 39 / 209 |
| MSFT A | 217 / 460 | 179 / 460 | 42 / 115 | 3 / 76 | 83 / 112 | 68 / 438 |
| NVDA A | 109 / 332 | 108 / 332 | 5 / 83 | 9 / 56 | 39 / 71 | 31 / 305 |
| AMD C | 62 / 240 | 76 / 240 | 8 / 60 | 3 / 38 | 7 / 48 | 7 / 228 |
| INTC C | 158 / 392 | 125 / 392 | 20 / 98 | 8 / 64 | 37 / 92 | 32 / 371 |
| MSFT C | 115 / 256 | 107 / 256 | 28 / 64 | 10 / 40 | 31 / 53 | 17 / 247 |
| NVDA C | 217 / 504 | 168 / 504 | 47 / 126 | 8 / 86 | 60 / 120 | 77 / 469 |

### R6. By horizon (fine cells)

| Metric | h (s) | Cells | Pass | Mean share of days passing |
|---|---|---|---|---|
| M-EX-01 any | 0.1 | 670 | 364 | 0.77 |
| M-EX-01 any | 1 | 670 | 325 | 0.80 |
| M-EX-01 any | 10 | 670 | 214 | 0.71 |
| M-EX-01 any | 60 | 670 | 226 | 0.70 |
| M-EX-01 full | 0.1 | 670 | 355 | 0.75 |
| M-EX-01 full | 1 | 670 | 313 | 0.77 |
| M-EX-01 full | 10 | 670 | 168 | 0.64 |
| M-EX-01 full | 60 | 670 | 166 | 0.63 |
| M-EX-03 | 10 | 234 | 33 | 0.50 |
| M-EX-03 | 60 | 234 | 33 | 0.47 |
| M-EX-05 | 0.1 | 643 | 11 | 0.20 |
| M-EX-05 | 1 | 643 | 17 | 0.29 |
| M-EX-05 | 10 | 643 | 86 | 0.56 |
| M-EX-05 | 60 | 583 | 196 | 0.74 |

### R7. Direction of the M-EX-01 failures (fine cells)

| Metric | Failing cells × h | Sim above upper (over-fill) | Sim below strict (under-fill) | Median sim − exact (failing) |
|---|---|---|---|---|
| M-EX-01 any | 1551 | 490 | 1049 | -0.071 |
| M-EX-01 full | 1678 | 426 | 1244 | -0.111 |

### R8. Worst failing cells, 1 lot and median ADD (fine)

| Metric | Stock-era | Cell | h | Days passing | Detail |
|---|---|---|---|---|---|
| M-EX-01 any | NVDA A | join / 1 lot / ahead T1 / spread ≥3 / vol T2 | 0.1 | 0 / 11 | sim 0.014, replay [0.000, 0.000], band 0.000 |
| M-EX-01 any | NVDA A | join / 1 lot / ahead T2 / spread ≥3 / vol T2 | 0.1 | 0 / 11 | sim 0.007, replay [0.000, 0.000], band 0.000 |
| M-EX-01 any | NVDA A | join / median ADD / ahead T2 / spread ≥3 / vol T2 | 0.1 | 0 / 11 | sim 0.011, replay [0.000, 0.000], band 0.000 |
| M-EX-01 full | NVDA A | join / median ADD / ahead T2 / spread ≥3 / vol T2 | 0.1 | 0 / 11 | sim 0.007, replay [0.000, 0.000], band 0.000 |
| M-EX-05 | INTC A | join / 1 lot / ahead T1 / spread 1 / vol T3 | 0.1 | 0 / 11 | distance 1.08, band 0.545 |
| M-EX-05 | INTC A | join / 1 lot / ahead T2 / spread 1 / vol T3 | 0.1 | 0 / 11 | distance 1.2, band 0.638 |
| M-EX-05 | INTC A | join / median ADD / ahead T1 / spread 1 / vol T3 | 0.1 | 0 / 11 | distance 1.04, band 0.613 |
| M-EX-05 | INTC A | join / median ADD / ahead T2 / spread 1 / vol T2 | 0.1 | 0 / 11 | distance 1.02, band 0.56 |
| M-EX-05 | INTC A | join / median ADD / ahead T3 / spread 1 / vol T2 | 0.1 | 0 / 11 | distance 1.09, band 0.633 |
| M-EX-05 | INTC A | behind / median ADD / ahead T1 / spread 1 / vol T3 | 0.1 | 0 / 11 | distance 1.1, band 0.546 |
| M-EX-05 | MSFT A | join / 1 lot / ahead T1 / spread 1 / vol T2 | 0.1 | 0 / 11 | distance 0.464, band 0.253 |
| M-EX-05 | MSFT A | join / median ADD / ahead T1 / spread 1 / vol T3 | 0.1 | 0 / 11 | distance 0.549, band 0.32 |
| M-EX-05 | NVDA A | join / 1 lot / ahead T2 / spread ≥3 / vol T2 | 0.1 | 0 / 11 | distance 0.989, band 0.468 |
| M-EX-05 | NVDA A | join / median ADD / ahead T3 / spread ≥3 / vol T2 | 0.1 | 0 / 11 | distance 1.15, band 0.614 |
| M-EX-05 | INTC A | behind / median ADD / ahead T1 / spread 1 / vol T3 | 1 | 0 / 11 | distance 1.09, band 0.638 |

### R9. Naive fill rules through the same rule (§7), fine cells

| Fill rule | M-EX-01 any: share of days passing | any: mean abs. error vs exact | M-EX-01 full: share of days passing | full: mean abs. error vs exact |
|---|---|---|---|---|
| Simulation (selected) | 0.75 | 0.083 | 0.70 | 0.101 |
| Touch | 0.97 | 0.019 | – | – |
| Trade-through | 0.84 | 0.082 | – | – |
| MBP power law n = 1 | 1.00 | 0.005 | 1.00 | 0.002 |
| MBP power law n = 2 | 1.00 | 0.005 | 1.00 | 0.003 |
| MBP power law n = 3 | 1.00 | 0.005 | 1.00 | 0.003 |

### R10. Background alone vs the selected configuration (M-EX-01, fine cells)

| Arm | M-EX-01 any | M-EX-01 full |
|---|---|---|
| Selected (background + agents) | 1129 / 2680 | 1002 / 2680 |
| Background alone (m3qdrx) | 1280 / 2680 | 1190 / 2680 |

### R11. Entry latency (M-EX-08; join orders, mean over stock-days)

| Era | Latency | h (s) | P(any fill) exact | P(any fill) sim |
|---|---|---|---|---|
| A | 0 µs | 0.1 | 0.012 | 0.010 |
| A | 0 µs | 1 | 0.106 | 0.046 |
| A | 0 µs | 10 | 0.460 | 0.340 |
| A | 0 µs | 60 | 0.757 | 0.719 |
| A | 50 µs | 0.1 | 0.013 | 0.010 |
| A | 50 µs | 1 | 0.109 | 0.045 |
| A | 50 µs | 10 | 0.461 | 0.335 |
| A | 50 µs | 60 | 0.761 | 0.716 |
| A | 1000 µs | 0.1 | 0.011 | 0.008 |
| A | 1000 µs | 1 | 0.108 | 0.044 |
| A | 1000 µs | 10 | 0.467 | 0.336 |
| A | 1000 µs | 60 | 0.765 | 0.719 |
| C | 0 µs | 0.1 | 0.043 | 0.037 |
| C | 0 µs | 1 | 0.246 | 0.199 |
| C | 0 µs | 10 | 0.652 | 0.620 |
| C | 0 µs | 60 | 0.857 | 0.822 |
| C | 50 µs | 0.1 | 0.041 | 0.035 |
| C | 50 µs | 1 | 0.240 | 0.196 |
| C | 50 µs | 10 | 0.650 | 0.611 |
| C | 50 µs | 60 | 0.856 | 0.822 |
| C | 1000 µs | 0.1 | 0.042 | 0.030 |
| C | 1000 µs | 1 | 0.236 | 0.189 |
| C | 1000 µs | 10 | 0.640 | 0.609 |
| C | 1000 µs | 60 | 0.855 | 0.821 |

### R12. Marketable orders (E-4; real aggressors vs simulated background aggressors)

| Era | Size / L1 depth | Cost real (bp of mid) | Cost sim (bp) | Days passing (cost) | Levels real | Levels sim | Hidden share real | Hidden share sim |
|---|---|---|---|---|---|---|---|---|
| A | < 0.25 | 0.60 | 0.83 | 0.82 | 1.01 | 1.00 | 0.34 | 0.07 |
| A | 0.25–0.5 | 0.78 | 0.83 | 0.95 | 1.01 | 1.01 | 0.20 | 0.04 |
| A | 0.5–1 | 0.92 | 0.83 | 0.84 | 1.01 | 1.00 | 0.04 | 0.01 |
| A | 1–2 | 0.75 | 0.83 | 1.00 | 1.23 | 1.10 | 0.34 | 0.21 |
| A | ≥ 2 | 0.92 | 0.90 | 0.89 | 1.34 | 1.16 | 0.58 | 0.58 |
| C | < 0.25 | 0.36 | 0.54 | 0.44 | 1.01 | 1.02 | 0.44 | 0.14 |
| C | 0.25–0.5 | 0.37 | 0.59 | 0.34 | 1.02 | 1.04 | 0.40 | 0.10 |
| C | 0.5–1 | 0.74 | 0.63 | 0.72 | 1.03 | 1.03 | 0.10 | 0.05 |
| C | 1–2 | 0.34 | 0.62 | 0.31 | 1.23 | 1.18 | 0.50 | 0.24 |
| C | ≥ 2 | 0.31 | 0.54 | 0.66 | 1.31 | 1.21 | 0.74 | 0.73 |

<!-- /EXP5_RESULTS -->

## 5. Tests

| Test | What | Result |
|---|---|---|
| `crates/mscl-tools/tests/fork.rs` | Warm advance in three steps, end the replay, reseed, install the agents: the event log equals a fresh closed-loop run (hash, > 100 k records) | Pass; fails if either reseed is removed |
| Rust workspace, clippy `-D warnings` | All crates after the kernel refactor (warm-start tests included) | 114 passed, 0 failed; clippy clean |
| Python suite | Bindings, firewall, closed loop, reference, RL | 98 passed |
| Analysis on real output | Pilot day copied under three dates through `analyze` and `exp5_report` | Runs end to end; every table is produced |
| Analysis at scale | `analyze` on the 70 stock-days complete after the first array (n65 job 181605) | 2 min 16 s, 3.1 GB; no error |
| Full analysis | `analyze` on all 76 stock-days, both arms (n65 job 181588); `exp5_report` fills §4 | About 6 min; no error. The one warning (mean of an empty slice) comes from touch and trade-through, which are undefined for full fills by design; no NaN reaches the results |
| Reference against an independent book | Four deep-queue join entries on INTC 30 Dec 2019 filled within 1 s, rebuilt from raw ITCH with a separate per-order FIFO book (`ref` chains, executions, cancels, replaces) | Queue ahead identical (2,159, 2,293, 4,958, 2,769 shares). Three fills follow the whole queue ahead being cancelled or executed within the second. One is a later order executed with the queue untouched, which `exact` credits and `strict` does not (the EV-06 priority gap) |

## 6. Next

* The G8 decision (the user's; G8 is not met as written). The failing cells are in `runs/stage8_inc6/failing_cells.csv`.
* Diagnosis of the under-fill without tuning: the simulated queue ahead shrinks at about the real rate (M-EX-04, coarse
  cells: mean share of the queue ahead left after 10 s 0.37 sim vs 0.37 replay in era A, 0.14 vs 0.16 in era C), so the
  missing fills come later. Next, measure which events reach a resting order in the real and simulated
  streams (trades through the order, price moving away), and the cancel position profile behind the order.
* 405 failing M-EX-01 cells × horizons have a zero band (the replay fill probability is the same on every day, mostly 0).
  Whether such cells should count is a rule question for the user. The rule is not changed after the results.
* Stage 9 needs the G4 data; EXP-5 there runs on the confirmation block.
