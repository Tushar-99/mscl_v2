# Stage 8, increment 8: market orders that take what is left (M7), screened and rerun through EXP-5

Status: work in the main tree, **not committed**. It builds on increment 7 (048d31a) and is option (a) of its §10,
chosen by the user on 10 Dec ("go with option a"): a background-flow model in which market orders depend on the queue
they meet, screened on held-out days like every Stage 7 model, then EXP-5 rerun. The rules of §2 were fixed before
the screen and the rerun were run. Cluster runs (n65): mechanism check 182516; Experiment 15 = parameters 182522,
agent calibrations 182523, background alone 182524; EXP-5 rerun 182974; analyses 182989 (outputs copied to `runs/stage8_inc8/`).

## 1. Summary

* **Real market orders take what is left (§3).** On all 80 development stock-days, the share of market orders that
  clear the best level falls steeply with the queue they meet; the Stage 7 background drew sizes independently of the
  queue and so rarely traded a level to its end.
* **M7** (§4) draws each background market order's size from the training days' law of "share of the queue taken",
  by queue bin. It uses order-flow data only: no fill data, no literature values.
* **Held-out screen (§7).** M7 lowers the background's held-out J in all 8 stock-eras (mean 4.43 → 3.27) and, with the
  agents recalibrated, wins the Stage 7 screen in 6 of 8 (mean over the new selection 2.84 → 2.41). The rate half
  (M6) was dropped on the first check (§5).
* **EXP-5 rerun (§8).** Passing tests 3 024 → 3 449 of 9 630 (31 → 36 %); every metric improves; G8 is still not met
  as written. The systematic under-fill is gone (failing fill cells: 1 049 under / 490 over → 771 / 721), and about
  40 % of the era-A first-second fill gap closes (0.049 → 0.073 against 0.110). AMD C and MSFT C now over-fill and
  lose passes. G8 remains the user's decision.

## 2. Rules (fixed before the screen and the rerun)

* **No fill-specific parameters.** M7 is a model of the background's market orders, fitted on order-flow data only
  (the real aggressor groups of the training days). Nothing in it refers to the hypothetical order, the replay or the
  fill metrics. No literature values are used.
* **Folds.** M7 parameters for a held-out day d come from the training days of d's leave-one-day-out fit (the same
  days as the background it is added to). Day d is never read.
* **The screen is Stage 7's** (`reports/stage7_increment10.md` §2): per stock-era the configuration with the lower
  held-out J over the test days of both folds is selected. The candidate is the stock-era's selected configuration
  with the M7 sizes added and the agents (labc) recalibrated by the same procedure and bounds (Experiment 15): era A
  and MSFT C on m3qdrx with the wide bounds (as Experiment 13), AMD C, INTC C and NVDA C on m3qdr with the default
  bounds (as Experiment 12). The Tier A screen is reported, as for G7; it does not decide.
* **EXP-5 is rerun on the resulting selection**, with the same design, entries and seeds as increment 6, and judged
  by the unchanged G8 rule of increment 6 §2. The second arm is the background alone with M7 (m3qdrxt). G8 stays the
  user's decision.
* **The rate half (M6) is decided on the first check (§5)**, before the screen: it is carried only if it improves
  the closed loop there. That check uses one held-out day (30 Dec 2019) that is also a test day of the screen, so
  this one choice was made on screen data; it is stated, not hidden.

## 3. Evidence: real market orders take what is left (EV-26; `runs/stage8_inc8/mq_real.md`)

`runs/stage8_inc8/mq_diag.py` on all 80 development stock-days (09:45–15:45, both sides pooled). Per bin of the
displayed best queue that a market order hits: hits per second in that state, the share of hits after which the
level is gone ("clear"), and the median r = visible executed / queue.

| Stock-era | Quantity | < 100 | 100–200 | 200–500 | 500–1k | 1–2k | 2–5k | ≥ 5k |
|---|---|---|---|---|---|---|---|---|
| AMD A (11 d) | hits / s | 3.42 | 1.79 | 0.84 | 0.50 | 0.30 | 0.18 | 0.20 |
| | clear share | 0.84 | 0.70 | 0.45 | 0.32 | 0.24 | 0.15 | 0.07 |
| | median r (≤) | 1.00 | 1.00 | 0.80 | 0.40 | 0.25 | 0.10 | 0.05 |
| | share of time | 0.013 | 0.044 | 0.138 | 0.147 | 0.187 | 0.293 | 0.178 |
| AMD C (8 d) | hits / s | 1.12 | 1.24 | 1.00 | 1.37 | 2.20 | 3.14 | 4.45 |
| | clear share | 0.48 | 0.38 | 0.30 | 0.23 | 0.16 | 0.10 | 0.07 |
| | median r (≤) | 0.75 | 0.45 | 0.30 | 0.20 | 0.10 | 0.05 | 0.05 |
| | share of time | 0.646 | 0.198 | 0.129 | 0.020 | 0.005 | 0.002 | 0.000 |
| MSFT A (11 d) | hits / s | 1.95 | 1.02 | 0.50 | 0.23 | 0.24 | 0.58 | 1.33 |
| | clear share | 0.76 | 0.58 | 0.36 | 0.21 | 0.12 | 0.08 | 0.04 |
| | median r (≤) | 1.00 | 1.00 | 0.55 | 0.25 | 0.10 | 0.10 | 0.05 |
| | share of time | 0.061 | 0.168 | 0.395 | 0.286 | 0.078 | 0.008 | 0.003 |
| MSFT C (8 d) | hits / s | 1.39 | 1.08 | 1.16 | 2.32 | 3.45 | 4.81 | 6.84 |
| | clear share | 0.46 | 0.33 | 0.25 | 0.20 | 0.15 | 0.10 | 0.07 |
| | median r (≤) | 0.70 | 0.35 | 0.25 | 0.20 | 0.10 | 0.05 | 0.05 |
| | share of time | 0.769 | 0.168 | 0.056 | 0.005 | 0.002 | 0.001 | 0.000 |
| INTC A (11 d) | hits / s | 5.36 | 2.03 | 0.71 | 0.23 | 0.09 | 0.08 | 0.16 |
| | clear share | 0.83 | 0.70 | 0.45 | 0.29 | 0.17 | 0.06 | 0.04 |
| | median r (≤) | 1.00 | 1.00 | 0.80 | 0.35 | 0.15 | 0.05 | 0.05 |
| | share of time | 0.003 | 0.014 | 0.076 | 0.193 | 0.381 | 0.314 | 0.019 |
| INTC C (8 d) | hits / s | 3.04 | 2.78 | 1.56 | 0.52 | 0.30 | 0.31 | 0.60 |
| | clear share | 0.63 | 0.52 | 0.40 | 0.33 | 0.23 | 0.15 | 0.10 |
| | median r (≤) | 1.00 | 1.00 | 0.60 | 0.35 | 0.15 | 0.05 | 0.05 |
| | share of time | 0.168 | 0.140 | 0.204 | 0.189 | 0.191 | 0.089 | 0.019 |
| NVDA A (11 d) | hits / s | 0.51 | 0.39 | 0.27 | 0.49 | 0.78 | 1.48 | 1.79 |
| | clear share | 0.65 | 0.46 | 0.28 | 0.22 | 0.16 | 0.13 | 0.08 |
| | median r (≤) | 1.00 | 0.95 | 0.50 | 0.20 | 0.15 | 0.05 | 0.05 |
| | share of time | 0.364 | 0.346 | 0.262 | 0.023 | 0.005 | 0.001 | 0.000 |
| NVDA C (8 d) | hits / s | 5.32 | 3.07 | 1.97 | 2.08 | 2.62 | 4.32 | 6.77 |
| | clear share | 0.61 | 0.48 | 0.36 | 0.31 | 0.26 | 0.17 | 0.09 |
| | median r (≤) | 1.00 | 0.95 | 0.55 | 0.30 | 0.20 | 0.10 | 0.05 |
| | share of time | 0.305 | 0.288 | 0.316 | 0.063 | 0.020 | 0.007 | 0.003 |

* **The size law is general.** In every stock-era the share taken and the clear share fall steadily with the queue.
  Below 200 shares a large-tick market order usually takes the whole queue; above 2k shares it takes 5–15 %.
* **The rate law is not.** The hit rate falls with the queue only on the large-tick stocks of era A (EV-25); on the
  small-tick AMD C and MSFT C, and on NVDA, it rises (a thick best queue is rare there, and it is hit).
* **The Stage 7 background ignores both.** Its sizes are drawn regardless of the queue, so on INTC 30 Dec 2019 it
  clears levels of 500–1k and 1–2k shares in 12 % and 4 % of hits against 25 % and 11 % real (§5). This is how
  queues fail to be traded down to their end (increment 7 §8).

## 4. Model M7

* **Sizes by the queue hit** (`M1Params.mkt_take`, `crates/mscl-flow/src/m1.rs`). Per side and bin b of the displayed
  queue q at the opposite best (`hawkes.MQ_EDGES`: < 100, 100–200, 200–500, 500–1k, 1–2k, 2–5k, ≥ 5k shares), a list
  of real aggressor groups [r, levels, hidden] that hit a queue of bin b. A market order draws one and becomes an IOC
  order of size round(r · q) + hidden (hidden only when levels = 0), limited to levels − 1 ticks through the best:
  the M2 template rule of Stage 7 increment 3, now indexed by the fine queue bin alone. The draw uses the same random
  numbers as the unconditional size, so the arrival stream is unchanged; arrivals, cancellations and excitation are
  those of the background it is added to.
* **Calibration** (`python -m mscl_v2.exp.m7 build SRC DST`). Templates from the market orders of the fold's training
  days (`provenance.days` of SRC): at most 400 per side and bin (subsampled with a fixed seed), bins with fewer than 30
  pooled with their neighbours (never needed: the thinnest bin, MSFT C at ≥ 5k shares, has 65 groups). Parameters: m3qdrxt =
  m3qdrx + M7 (all 76 stock-days), m3qdrt = m3qdr + M7 (era C, AMD, INTC, NVDA).
* **Why the M2 templates failed and these should not.** The M2 templates (Stage 7 increment 3, option `m2m`) were
  indexed by the coarse state cells (lowest queue bin 0–750 shares on INTC), within which r varies tenfold, so r ·
  q inflated sizes where the closed-loop queue was too long. The fine bins keep q within a factor 2–2.5 of the
  templates' own queues.
* **Rate half (optional).** `--rate` refits the baseline, the excitation and the M6 multipliers by queue bin jointly
  on the same days (`hawkes.em(qmod=True)`, Stage 7 increment 9): parameters m3qdrx7, built for the first check only.

## 5. First check: one held-out day, background alone (`runs/stage8_inc8/local_check.py`)

INTC and AMD, 30 Dec 2019 (held out by every parameter used), background alone, 8 seeds, 09:45–15:45. z = (sim −
real) / sd of the 13 closed-loop moments of Stage 7 (sd = the real across-day sd of era A), J = mean z².

| Stock | Background | J (8 seeds) | spread z | C(1) z | C(10) z | mid changes z | volatility z | L1 ask z |
|---|---|---|---|---|---|---|---|---|
| INTC | Stage 7 background (m3qdrx) | 1.20 ± 0.06 | +1.22 | +0.00 | -1.05 | -0.48 | -3.22 | +0.81 |
| INTC | + M7 sizes (m3qdrxt) | 0.60 ± 0.04 | +1.84 | -0.29 | -1.24 | +0.62 | -0.30 | +0.55 |
| INTC | + M7 sizes and M6 rate (m3qdrx7) | 1.07 ± 0.09 | +1.42 | -1.96 | -1.74 | +0.45 | -1.76 | +0.72 |
| AMD | Stage 7 background (m3qdrx) | 1.84 ± 0.04 | +0.91 | -1.56 | +0.06 | +0.02 | -4.38 | +0.59 |
| AMD | + M7 sizes (m3qdrxt) | 1.05 ± 0.03 | +1.43 | -1.98 | -0.02 | +0.63 | -2.50 | +0.35 |
| AMD | + M7 sizes and M6 rate (m3qdrx7) | 1.58 ± 0.05 | +1.45 | -2.16 | +0.22 | +0.57 | -3.37 | +0.46 |

Clear share by queue hit (real day vs the simulations, 8 seeds):

| Stock | Source | < 100 | 100–200 | 200–500 | 500–1k | 1–2k | 2–5k | ≥ 5k |
|---|---|---|---|---|---|---|---|---|
| INTC | real day | 0.89 | 0.65 | 0.42 | 0.25 | 0.11 | 0.03 | 0.06 |
| INTC | Stage 7 background (m3qdrx) | 0.82 | 0.60 | 0.29 | 0.12 | 0.04 | 0.01 | 0.00 |
| INTC | + M7 sizes (m3qdrxt) | 0.84 | 0.69 | 0.47 | 0.31 | 0.17 | 0.07 | 0.05 |
| INTC | + M7 sizes and M6 rate (m3qdrx7) | 0.84 | 0.71 | 0.46 | 0.30 | 0.17 | 0.08 | 0.03 |
| AMD | real day | 0.85 | 0.66 | 0.40 | 0.28 | 0.15 | 0.09 | 0.08 |
| AMD | Stage 7 background (m3qdrx) | 0.84 | 0.64 | 0.31 | 0.15 | 0.07 | 0.02 | 0.01 |
| AMD | + M7 sizes (m3qdrxt) | 0.86 | 0.71 | 0.44 | 0.35 | 0.22 | 0.13 | 0.06 |
| AMD | + M7 sizes and M6 rate (m3qdrx7) | 0.87 | 0.72 | 0.44 | 0.34 | 0.22 | 0.12 | 0.05 |

* **Sizes alone halve J on both stocks, on every seed** (INTC 1.20 → 0.60, AMD 1.84 → 1.05). The largest
  background error of Stage 7, the realised volatility (−3 to −4 sd), mostly goes (INTC −3.2 → −0.3 sd, AMD −4.4 →
  −2.5 sd): levels that are traded away move the price. The cost is a wider mean spread (+1.2 → +1.8 sd on INTC).
* **The rate half undoes much of it** (J 1.07 and 1.58): the lag-1 trade-sign correlation falls (INTC −1.96 sd) and
  part of the volatility gain is lost, as in Stage 7 increment 9. **M7 is carried to the screen without the rate
  half.**
* By bin of the queue hit, the clear share and the median take now match the real day within a few points (§3).

## 6. Mechanism check on EXP-5 entries (`runs/stage8_inc8/m7check/`)

The design of increment 7's M6 check: EXP-5 entries of INTC and AMD on 30 Dec 2019, background alone, 8 seeds per
entry (job 182516), against the replay (exact rule). Join orders of 1 lot and the median ADD size.

| Stock | h (s) | Source | P(F) | P(D) | P(F given D) | P(away) | P(toward) |
|---|---|---|---|---|---|---|---|
| INTC | 1 | replay | 0.041 | 0.043 | 0.952 | 0.047 | 0.034 |
| INTC | 1 | Stage 7 bg | 0.015 | 0.023 | 0.658 | 0.017 | 0.010 |
| INTC | 1 | M7 sizes | 0.029 | 0.035 | 0.812 | 0.030 | 0.021 |
| INTC | 1 | M7 sizes + rate | 0.027 | 0.033 | 0.826 | 0.028 | 0.019 |
| INTC | 10 | replay | 0.304 | 0.307 | 0.980 | 0.169 | 0.205 |
| INTC | 10 | Stage 7 bg | 0.219 | 0.262 | 0.837 | 0.125 | 0.091 |
| INTC | 10 | M7 sizes | 0.294 | 0.326 | 0.901 | 0.191 | 0.162 |
| INTC | 10 | M7 sizes + rate | 0.238 | 0.268 | 0.889 | 0.177 | 0.141 |
| AMD | 1 | replay | 0.100 | 0.123 | 0.803 | 0.087 | 0.075 |
| AMD | 1 | Stage 7 bg | 0.056 | 0.081 | 0.698 | 0.044 | 0.030 |
| AMD | 1 | M7 sizes | 0.092 | 0.113 | 0.809 | 0.064 | 0.050 |
| AMD | 1 | M7 sizes + rate | 0.084 | 0.106 | 0.797 | 0.065 | 0.045 |
| AMD | 10 | replay | 0.453 | 0.482 | 0.935 | 0.288 | 0.295 |
| AMD | 10 | Stage 7 bg | 0.485 | 0.556 | 0.873 | 0.193 | 0.162 |
| AMD | 10 | M7 sizes | 0.572 | 0.621 | 0.921 | 0.251 | 0.233 |
| AMD | 10 | M7 sizes + rate | 0.507 | 0.562 | 0.901 | 0.238 | 0.205 |

| Stock | h (s) | Source | xa_share | ca_share | nb | dep_exec | dep_cancel | fill_after_cancel | impr | fill |
|---|---|---|---|---|---|---|---|---|---|---|
| INTC | 1 | replay | 0.025 | 0.125 | 0.087 | 0.035 | 0.007 | 0.714 | 0.055 | 0.041 |
| INTC | 1 | Stage 7 bg | 0.026 | 0.151 | 0.116 | 0.015 | 0.008 | 0.048 | 0.019 | 0.015 |
| INTC | 1 | M7 sizes | 0.033 | 0.149 | 0.105 | 0.028 | 0.007 | 0.056 | 0.034 | 0.028 |
| INTC | 1 | M7 sizes + rate | 0.027 | 0.149 | 0.082 | 0.026 | 0.006 | 0.137 | 0.036 | 0.027 |
| INTC | 10 | replay | 0.140 | 0.438 | 0.837 | 0.260 | 0.041 | 0.850 | 0.238 | 0.304 |
| INTC | 10 | Stage 7 bg | 0.158 | 0.513 | 1.256 | 0.193 | 0.069 | 0.433 | 0.164 | 0.219 |
| INTC | 10 | M7 sizes | 0.190 | 0.492 | 1.017 | 0.269 | 0.058 | 0.450 | 0.260 | 0.294 |
| INTC | 10 | M7 sizes + rate | 0.141 | 0.514 | 0.800 | 0.216 | 0.052 | 0.440 | 0.252 | 0.238 |
| AMD | 1 | replay | 0.072 | 0.188 | 0.256 | 0.089 | 0.031 | 0.355 | 0.103 | 0.100 |
| AMD | 1 | Stage 7 bg | 0.067 | 0.226 | 0.292 | 0.053 | 0.027 | 0.206 | 0.069 | 0.056 |
| AMD | 1 | M7 sizes | 0.091 | 0.221 | 0.254 | 0.086 | 0.027 | 0.210 | 0.099 | 0.091 |
| AMD | 1 | M7 sizes + rate | 0.080 | 0.223 | 0.230 | 0.078 | 0.027 | 0.225 | 0.099 | 0.084 |
| AMD | 10 | replay | 0.244 | 0.463 | 1.467 | 0.385 | 0.081 | 0.688 | 0.393 | 0.454 |
| AMD | 10 | Stage 7 bg | 0.263 | 0.571 | 2.563 | 0.390 | 0.166 | 0.614 | 0.307 | 0.485 |
| AMD | 10 | M7 sizes | 0.321 | 0.525 | 1.975 | 0.491 | 0.129 | 0.633 | 0.415 | 0.571 |
| AMD | 10 | M7 sizes + rate | 0.274 | 0.551 | 1.678 | 0.423 | 0.139 | 0.612 | 0.394 | 0.507 |

* **The size half closes most of the fill gap within 10 s.** INTC at 1 s: 0.015 → 0.029 (replay 0.041); at 10 s:
  0.219 → 0.294 (0.304). AMD at 1 s: 0.056 → 0.092 (0.100).
* **Through the named mechanism.** The queue ahead now ends with a trade about as often as in the replay (INTC 1 s:
  0.015 → 0.028, replay 0.035; AMD 0.053 → 0.086, replay 0.089) and moves toward the order double (INTC 1 s 0.010
  → 0.021, replay 0.034).
* **What it does not fix.** After cancels have used up the queue ahead, the simulated order still waits (fill within
  1 s INTC 0.05 → 0.06 against 0.71 in the replay). That is the rate half's territory, and the rate half helps only
  a little (0.14) at the cost of §5.
* **It can over-fill.** AMD at 10 s now fills 0.57 against 0.45 real (0.49 before). At 60 s both stocks already
  over-filled and still do.

## 7. Held-out screen, Experiment 15 (`runs/stage8_inc8/heldout_J15.json`, `heldout_J_bg.json`, `screen_summary.md`)

Held-out J (13 moments, test days of both folds) per stock-era. Background alone: the background of the Stage 7
selection (m3qdrx; m3qdr for AMD C, INTC C, NVDA C) against the same with the M7 sizes (m3qdrxt; m3qdrt). With agents: the Stage 7 selection against Experiment 15 (the
selection's background + M7, agents recalibrated with the same procedure and bounds).

| Stock-era | Background | + M7 | Stage 7 selection | Experiment 15 | Selected |
|---|---|---|---|---|---|
| AMD A | 3.09 | 2.23 | 1.84 | 1.79 | M7 |
| AMD C | 10.10 | 9.59 | 6.01 | 5.27 | M7 |
| MSFT A | 2.20 | 1.47 | 1.25 | 1.25 | M7 |
| MSFT C | 5.10 | 3.21 | 4.22 | 2.97 | M7 |
| INTC A | 2.56 | 1.34 | 2.25 | 1.53 | M7 |
| INTC C | 2.12 | 1.96 | 1.42 | 1.63 | Stage 7 |
| NVDA A | 4.04 | 2.31 | 3.35 | 2.60 | M7 |
| NVDA C | 6.22 | 4.06 | 2.41 | 2.50 | Stage 7 |
| **Mean** | **4.43** | **3.27** | **2.84** | **2.44** | 6 of 8 (mean 2.41) |

* **M7 lowers the background's held-out J in all 8 stock-eras** (mean 4.43 → 3.27, −26 %); with agents it wins in
  6 of 8 (AMD C on m3qdrt). Experiment 15 has mean J 2.44 over all 8 and the new selection 2.41 (Stage 7 selection
  2.84, −15 %).
* **The agents add less on top of M7.** On INTC A and NVDA A the M7 background alone (1.34, 2.31) is below the M7
  background with agents (1.53, 2.60): the agents were tuned to make up for the missing traded-away levels, and part
  of that job is now done by the order flow. This is a property of the screen, not a choice; it is reported for the
  confirmation study (`reports/confirmation_study.md`), whose J-agents test compares FULL with the M7 background.
* Tier A (64 checks): background 51 → 55 with M7; Stage 7 selection 38, new selection 42.

## 8. EXP-5 rerun on the new selection (`runs/stage8_inc8/exp5_results.md`, `compare.md`)

Same design, entries and seeds as increment 6: 76 / 76 stock-days, 7.48 M closed-loop runs of the selected
configuration (0 failed) and 1.82 M of the background alone (m3qdrxt), 1 260 CPU-h. Arrays 182974 (runs), 182989
(analyses). G8 rule of increment 6 §2, unchanged.

| Metric (fine cells × horizons passing) | Increment 6 | Increment 8 (M7) |
|---|---|---|
| Fill probability, any fill (M-EX-01) | 1 129 / 2 680 (42 %) | 1 168 / 2 680 (44 %) |
| Fill probability, full fill (M-EX-01) | 1 002 / 2 680 (37 %) | 1 030 / 2 680 (38 %) |
| Time-to-fill survival (M-EX-02) | 187 / 670 (28 %) | 253 / 670 (38 %) |
| Fill-ratio distribution (M-EX-03) | 66 / 468 (14 %) | 129 / 468 (28 %) |
| Queue advance (M-EX-04) | 330 / 620 (53 %) | 337 / 620 (54 %) |
| Markouts after a fill (M-EX-05) | 310 / 2 512 (12 %) | 532 / 2 512 (21 %) |
| **All** | **3 024 / 9 630 (31 %)** | **3 449 / 9 630 (36 %)** |

* **G8 is still not met as written** (it asks for every cell). Every metric improves; the markouts and the fill-ratio
  distribution almost double their passes.
* **The under-fill bias is gone.** Failing M-EX-01 "any fill" cells: increment 6 had 1 049 below the replay's strict
  bound and 490 above its upper bound (median sim − exact −0.071); increment 8 has 771 below and 721 above (median
  −0.010). What is left is two-sided error, not a missing mechanism.
* **First-second fills** of join orders (1 lot and median ADD, pooled): era A 0.049 → 0.073 within 1 s (replay 0.110),
  0.369 → 0.430 within 10 s (0.467); era C 0.209 → 0.232 (0.260) and 0.648 → 0.690 (0.659). About 40 % of the era-A
  1-second gap closes; within 10 s era C now slightly over-fills.
* **Not every stock-era gains.** Era A improves on all four stocks (passes over all metrics: AMD A 394 → 425, INTC A 309 → 379,
  MSFT A 592 → 787, NVDA A 301 → 505). AMD C (163 → 154) and MSFT C (308 → 242) lose: their M-EX-01 passes fall (AMD C 62 → 47, MSFT C 115 →
  93) because they now over-fill. INTC C and NVDA C keep the Stage 7 configuration and are unchanged.
* **Background alone** (m3qdrxt) still passes more M-EX-01 cells than the selection with agents (1 316 vs 1 168 any
  fill; increment 6: 1 280 vs 1 129), as in increment 6.
