# Confirmation study: pre-registration

Frozen on 10 Dec 2026, 13:10 IST, before any model was fitted to, simulated on or compared with the data below. The
SHA-256 of this file is recorded in `runs/confirm/prereg.sha256` and in the session log at the time of freezing.
Code state at freezing: git HEAD 78cf93d plus the uncommitted Stage 8 increment 8 tree (M7 market-order sizes;
`git diff` SHA-256 aa578139…). No part of this design is changed after results; anything added later is labelled
exploratory.

## 1. Why

Every result so far comes from four development stocks (AMD, MSFT, INTC, NVDA) on the 19 full development days,
and several model choices were selected on those same held-out days. This study asks whether the development
findings hold on data that played no part in any choice: **other instruments** and **later days**.

## 2. Data

* **Out-of-instrument (OOI).** The 20 Nasdaq instruments of the existing ITCH ingest that were never used in
  development: AAPL, ADBE, AMZN, AVGO, CMCSA, COST, CSCO, EA, FB/META, GOOG, MU, NFLX, PEP, PFE, PYPL, QCOM, SBUX,
  T, TSLA, VZ. Facebook/Meta is `FB` in era A and `META` in era C (in the other era each ticker is a different
  security and is excluded). Days: the 11 era-A and 8 full era-C development days (`exp/common.py`); all 40
  stock-eras have clean tables on every day. Unit of analysis: the stock-era.
* **Out-of-time (OOT).** Nasdaq TotalView-ITCH 16, 17 and 18 Dec 2025 (public sample files S121625, S121725,
  S121825, downloaded 10 Dec 2026), all 24 instruments (4 development + 20 OOI) with clean tables. They follow the
  era-C development week (8–12 Dec 2025) and were never read by this simulator. Every model is fitted on the 8 full
  era-C development days only.
* **Out-of-venue (exploratory).** Nasdaq BX and PSX ITCH sample files of the era-A days, if downloaded in time:
  exact-replay conformance of the matching engine and the FIFO share only.

## 3. Frozen recipe (no per-instrument selection)

All fits use only the training days of the fold: leave-one-day-out (LOO) within the stock-era for OOI, all 8 era-C
development days for OOT.

| Name | Model | Source |
|---|---|---|
| M0 | Poisson order flow (Cont, Stoikov, Talreja 2010) | `calib/m0.py` |
| M1 | queue-reactive rates (Huang, Lehalle, Rosenbaum 2015) + age-dependent cancellations | `calib/m1.py` |
| M2 | M2qdr: stratified Cox cancellations at and behind the best, replaces | `calib/m1.py` (model m2qdr) |
| M3 | M2 + Hawkes excitation | `calib/hawkes.py` (model m3qdr) |
| BG | M3 with the capped prior a0 = 3 for every stock-era, plus the trade-gap refill iff the mean real spread of the training days is below 1.5 ticks, plus M7 market-order sizes from the training days | params `m3qdrkt` |
| FULL | BG + agents (metaorder executors + GLFT market maker, config labc), CMA-ES population 8 × 16 generations, wide bounds, 2 folds of alternate days (calibrate on one half, test on the other), 2 evaluation seeds | Experiment 13/15 procedure |

The a0 = 3 and the 1.5-tick refill rule summarise the development choices (median selected a0; refill was kept on
exactly the development stock-eras below 1.5 ticks) and are fixed for every new stock-era. For the four development
stocks on OOT days, FULL is the configuration selected in development (Experiment 15 selection), with its existing
agent calibrations; nothing is recalibrated.

## 4. Outcomes and tests

Held-out log-likelihood (LL) per event, from `m1.heldout_ll` and `hawkes.arrival_ll` on days not in the fit.
Closed-loop error J: 13 moments of 09:45–15:45 (order, cancel and trade rates per side, best-queue sizes per side,
mean spread, trade-sign autocorrelation at lags 1 and 10, mid changes per minute, 1-minute realised variance);
z = (simulated mean over seeds − real) / real across-day sd of the stock-era's development days; J = mean z² over
test days and moments.

Primary, OOI (unit = stock-era; one-sided tests; Holm across the six at α = 0.05):

1. **LL1:** M1 − M0 per event > 0. Sign test of the stock-era point estimates; also the count with a day-bootstrap
   95 % CI above 0.
2. **LL3:** M3 − M2 per arrival > 0. As 1.
3. **J-agents:** J(FULL) < J(BG alone, unscaled, no agents), on the fold test days. Wilcoxon signed-rank.
4. **J-vs-M1:** J(BG) < J(M1 closed loop), all screen days. Wilcoxon signed-rank.
5. **J-vs-M0:** J(BG) < J(M0 closed loop). Wilcoxon signed-rank.
6. **J-M7:** J(BG) < J(BG without M7, params `m3qdrk`). Wilcoxon signed-rank.

Primary, OOT (unit = instrument; Holm across the same six, separately): the same comparisons on 16–18 Dec 2025.
For FULL on OOT both fold calibrations are simulated and their J averaged.

Secondary (descriptive): share of stock-eras with 1-minute volatility |z| ≤ 0.9 per model; per-stock-era J
tables; effect sizes (median paired difference, Hodges–Lehmann). If compute allows: EXP-5 fills on the OOT days for
the development stocks (fill within 1 s, simulation against exact replay), same design as Stage 8 increment 6.

A claim is **confirmed** if its Holm-adjusted p < 0.05; otherwise it is reported as not confirmed, with its numbers.

## 5. Conduct

* Seeds: the evaluation seeds of the screens (`m0_screen.SEEDS`), CMA-ES seeds 4100 + fold, as in development.
* A crashed task may be rerun at most twice with identical settings. No rerun is chosen by its result.
* The analysis runs on 11 Dec 2026 at 12:00 IST, or earlier if every task has finished, on whatever has finished;
  missing units are listed as missing.
* Failures are reported with the same prominence as successes.
