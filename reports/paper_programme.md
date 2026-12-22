# Paper programme: working log (started 19 Dec 2026)

Status: not committed. Runs on n65, tree `/wd/users/s24124/mscl_v2_run`; scripts copied to `scripts/paper/`.
The 40 new stock-eras of the December confirmation study are **development data from here on**: the fix below was
found on them.

## 1. Runaway spreads: cause and fix

* **Cause 1.** An add excites further orders only if it is within 200 ticks of the opposite best. Placement is relative
  to the same-side best. Once the spread passes 200 ticks no order excites anything, activity collapses and the book
  stays empty (AMZN era A: about 200 000 adds fall to 27 000).
* **Cause 2.** The placement law does not depend on the spread above 50 ticks, so a wide spread has no restoring force and
  diffuses. Real inside orders improve the price by a roughly constant fraction of the spread (about 0.1–0.3 from 10 to
  200 ticks), a share of them by one tick at any spread, and they are more frequent at wider spreads.
* **Fix (`pop_slide`, `wide`).** The excitation window slides with the spread. Above 50 ticks an inside offset keeps its
  ticks (probability 1 − w) or scales with the spread (w), and the odds of an inside add are × (s/50)^β. w and β per side
  by maximum likelihood on the training days (`wide_law.py`). Spreads ≤ 50 ticks: unchanged, bit for bit.
* **Choice between variants by held-out likelihood of real orders, not by simulation.** Pure scaling (w = 1) loses to the
  fixed law on GOOG A; the mixture with inside odds beats the fixed law on every stock-era with more than 50 held-out
  wide-spread adds (GOOG A +0.006 nats per add, AMZN A +0.084, COST C +0.019, MU C +0.019, TSLA A +0.109, META C +0.074).
* **Closed loop, 40 stock-eras, 2 seeds.** J > 100 in 4 → 0; maximum 4.0e7 → 11.7; median 2.51 → 2.37. AMZN A
  5 367 → 3.6, GOOG A 4.0e7 → 2.0, AVGO A 329 → 2.1, COST C 279 → 7.1. Narrow books change only through the random path
  (brief spreads above 50 ticks).

## 2. Hidden liquidity: what public order flow says

* **Question.** Does order flow remember past prices, as latent-liquidity models require? Rate of real arrivals over the
  fitted intensity, by the displacement of the mid from its exponential average (30 s and 10 min), estimated on training
  days (`anchor2.py`). Nothing is fitted to impact.
* **Result.** Market orders of both sides speed up by 20–60 % when the price is displaced (held-out gain in nearly every
  stock-era; NVDA A, TSLA A weakest). Trading against the move exceeds trading with it only at 30 s (ratio 1.0–1.3 in the
  outer bins). At 10 min the ratio is 0.8–1.15, mostly below 1: **no long-lived restoring flow**. Limit-order arrivals hardly react.
* **In simulation (`anchor`).** J rises in 38 of the 39 stock-eras finished. **Not adopted** (rule: held-out screen).
  Paired impact probes with and without it are running, for the record.
* **Related.** Nigmatulin et al., LOB-Impact Benchmark (arXiv 2610.27100, Oct 2026): five neural generators, exponents
  0.63–1.21, too large and without relaxation.

## 3. Baselines

* **Agent-based:** ABIDES RMSC04 as published and with 127 random configurations of nine agent parameters per stock-era
  (the search budget of our agents: 8 × 16), chosen on the fold's training days, scored with the same 13 moments.
* **Neural:** 2-layer GRU event generator (4.2 M parameters) in closed loop with an order-level book, trained by maximum
  likelihood on the fold's training days. Book-engine tests: the first version left residual volume after inexact cancels
  and stuck the price; cancels now conserve volume and the book opens with the real resting orders.

## 4. Data for the final confirmation

No unseen full Nasdaq day exists publicly. Sealed until the model, baselines and tests are frozen: 24 Nasdaq stocks never
extracted from the raw files, and the BX / PSX days 28 Dec 2018 and BX 2 Mar 2020.

## 5. Sealed confirmation: results (analysis run once, 21 Dec 2026 06:28 IST)

Output `n65:/wd/users/s24124/mscl_v2_seal/logs/seal_tables.json` (SHA-256 256699e8…), copied to `paper/data/seal_tables.json`.
Changes after the freeze: `runs/paper/NOTES_AFTER_FREEZE.md` (ABIDES log-name crash: 42 of 608 test runs repeated).

* **Primary tests, all five favour our model (Holm):** vs queue-reactive 23/24 stocks, error ratio 5.2 [4.2, 6.4], p < 0.001;
  vs Poisson 23/24, 4.0 [3.3, 5.9], p < 0.001; vs neural (half fits) 8/8, 10.6 [9.3, 25.5], p = 0.008; vs agent-based best
  of 128 8/8, 16.1 [11.6, 21.9], p = 0.008; 16–18 Dec 2025 vs queue-reactive 22/24, 6.7 [4.2, 11.0], p < 0.001.
* **Stability criterion FAILS:** KLAC 2025–26 runs away in every run (J 3e8; real spread > 200 ticks 25 % of the time);
  queue-reactive runs away there too. The recipe before the repair has J > 100 in 13 of 48 sealed stock-eras; the final model in 1.
* Median J 2.49 (2019–21 1.74, 2025–26 5.19: limit orders and cancellations too few, z ≈ −2.2). 17/48 stock-eras at J ≤ 2.
* Distributions: days in band real 90 %, ours 71 %, queue-reactive 60 %, Poisson 54 %. Fills (8 stocks): error 0.022 / 0.092 /
  0.127 at 1 / 10 / 60 s against another day 0.019 / 0.067 / 0.086 and queue-reactive 0.034 / 0.138 / 0.180; ours fills too often.
* Response to ordinary flow (exploratory): real slope falls 12.8 → 8.5 → 3.2 (1 / 5 / 30 min), ours flat 12.3 → 12.8 → 14.0.
* Development ablations (final): no excitation 3.9×, no refill 3.3×, queue-blind market-order size 1.6×, one cancellation
  age curve 1.0× (13/24, p 0.13, no detectable effect), capped prior small, price memory 1.3× worse.

Paper: `paper/main.pdf` (16 pages), built by `scripts/paper/build.sh`.

## 21 Dec 2026 — stronger baselines (post hoc, frozen part by part in `runs/paper/ADDENDUM_BASELINES.md`)

All on the sealed stocks, real Nasdaq data; our model unchanged. Analysis `scripts/paper/addendum.py seal` -> `paper/data/addendum_seal.json`.

| Baseline | Stocks | Ours better | Error ratio (baseline / ours) [95 %] | Holm p |
|---|---|---|---|---|
| Hawkes queue-reactive (our excitation + order-level age hazards) | 24 | 23 | 2.3 [1.9, 3.1] | < 0.001 |
| Transformer, 87.2 M parameters, pretrained on 119.5 M events, fine-tuned per half | 8 | 8 | 2.4 [1.7, 3.4] | 0.008 |
| ABIDES RMSC04, 12 parameters, CMA-ES (121 runs per fold) | 8 | 8 | 12.6 [4.0, 20.1] | 0.008 |

* Hawkes QR: median J 6.58 (QR 12.6, ours 2.49); runs away in 9/48 stock-eras; best queues too long, volatility far too low.
* Transformer: median J 6.24 (recurrent 30.8 on the same stock-eras); INTU 2019-21 dropped (incomplete runs); rates as good as
  ours, but best queues too long (z +2), lag-1 sign memory too weak (-2.6), too few price changes (-1.5).
* ABIDES-CMA: training J 5.5, test J 29.7 (random search 38.6, better in 11/16); book matched, message rates not (z -6 to -9).
* Schedule changes and one error (interrupted test step, completed with the frozen test step) in `runs/paper/NOTES_AFTER_FREEZE.md`.
* Figures restyled for print (pgf, Latin Modern, `scripts/paper/make_figs.py`); new: summary forest, eight-stock comparison, overview schematic.

Paper: `paper/main.pdf` (21 pages).
