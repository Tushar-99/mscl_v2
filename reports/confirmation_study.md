# Confirmation study: new instruments, later days, other venues

Status: work in the main tree, **not committed**. Primary analysis run 10 Dec 2026, 20:59 IST. Pre-registered in `runs/confirm/PREREGISTRATION.md` (frozen 10 Dec
2026 13:06 IST, SHA-256 9bae1592…, before any model was fitted to, simulated on or compared with these data). What
was added after the freeze is listed, with times, in `runs/confirm/NOTES_AFTER_FREEZE.md`; none of it changes the
primary analysis. Runs (all submitted after the freeze): on n65, from the tree `/wd/users/s24124/mscl_v2_conf` with
`scripts/cluster/n65_confirm.sh`: fits, background simulations and closed-loop moments of the new instruments 183234,
agent calibrations 183235–183238 (era A / C × fold 0 / 1), ingest of the later days 183320, later-day fits 183321,
later-day closed-loop moments 183322 and 183452–183467 (resubmitted with 24 CPUs, each after its own calibrations);
venues 183301; secondary fills on the later days 183411–183412. On dgx-b200 (scheduling only, same code, binary and
inputs; one simulation and one complete calibration reproduced n65 exactly first): later-day closed-loop moments of
NVDA and seven new instruments, and the era-C fold-0 calibration of AVGO (`NOTES_AFTER_FREEZE.md`, 17:40–18:30).

## 1. Summary

The primary analysis ran once, on 10 Dec 2026 at 20:59–21:00 IST (n65 clock), after every primary task had
finished (`NOTES_AFTER_FREEZE.md`, 21:00 entry), with the frozen code (`confirm.py` MD5 d8de3ece…, unchanged since
the freeze) and the pre-registration intact (SHA-256 9bae1592…). Raw output: `runs/confirm/results.md` / `.json`;
exploratory sensitivity: `runs/confirm/sensitivity.md` / `.json`.

* **New instruments (40 stock-eras): 5 of 6 tests confirmed.** Queue state over Poisson (LL1) and Hawkes over the
  model before it (LL3) in 40 of 40 (Holm p = 5 × 10⁻¹²). Our order flow (BG) has lower J than Poisson in 34 of 40 and
  than queue-reactive in 36 of 40; the queue-sized market orders (M7) lower it in 35 of 40 (Holm p = 7 × 10⁻⁴ each).
  Median J: M0 11.15, M1 13.77, BG 2.51 (82 % below M1), FULL 2.87.
  **Not confirmed: the agents** (J(FULL) < J(BG)): 23 of 40, Holm p = 0.14, although this test carries a small leak in
  the agents' favour (noted before the results).
* **Later days (24 instruments, 16–18 Dec 2025): 6 of 6 confirmed**, including the agents, 17 of 24 (Holm p = 0.006),
  the leak-free agent test. Median J: M0 21.62, M1 22.71, BG 3.22, FULL 3.23.
* **A failure the tests do not show: runaway spreads** (descriptive; the threshold J > 100 was chosen after the
  results were read). In 7 of 40 new stock-eras BG or FULL runs away (BG 4, FULL 5; BG without M7 2; M0 and M1 none).
  All 7 are wide-spread books (training mean spread ≥ 1.5 ticks, so no refill): 7 of 27 such books, none of the 13
  narrow-spread books. The spread moment drives every one of them; for AMZN and GOOG in era A the simulated spread is
  hundreds of real day-to-day deviations too wide on every test day. On the later days: BG once (COST), M1 once (PFE,
  through volatility). The pre-registered tests rank units, so each runaway counts as one loss; means of J are not
  meaningful here and only medians are reported.
* **Reading.** The order-flow claims of the development study (each mechanism beats the model before it; our order
  flow beats the classical baselines; queue-sized market orders help) replicate on 20 new instruments and on later
  days. The agent claim replicates on the later days only; the development result (agents lower J in 8 of 8
  stock-eras) was optimistic, as the selection on held-out days suggested. The runaway spreads are a model failure on
  wide-spread books that the development stocks did not show.

## 2. Why this study

Every earlier result came from four development stocks (AMD, MSFT, INTC, NVDA) on 19 development days, and several
model choices (the capped prior a0 per stock-era, the trade-gap refill, the M6 decision, the agent configuration per
stock-era, "the better of two calibrations") were selected on those same held-out days. Held-out-day results that
also served to select are optimistic. This study fixes one recipe from the development choices and runs it, unchanged,
on data that played no part in any choice.

## 3. Design (as pre-registered)

* **New instruments.** 20 Nasdaq instruments of the existing ingest never used in development: AAPL, ADBE, AMZN, AVGO,
  CMCSA, COST, CSCO, EA, FB (era A) / META (era C), GOOG, MU, NFLX, PEP, PFE, PYPL, QCOM, SBUX, T, TSLA, VZ; the 11
  era-A and 8 full era-C days; 40 stock-eras; leave-one-day-out fits.
* **Later days.** Nasdaq TotalView-ITCH 16, 17 and 18 Dec 2025 (public sample files, downloaded 10 Dec 2026; never read
  before), all 24 instruments; every model fitted on the 8 full era-C development days only.
* **Other venues (exploratory).** Nasdaq BX and PSX ITCH 5.0 sample files of 8 era-A days: replay through the same
  engine, integrity and FIFO share only.
* **Frozen recipe, no per-instrument selection.** M0 Poisson (Cont, Stoikov, Talreja 2010); M1 queue-reactive (Huang,
  Lehalle, Rosenbaum 2015) with age-dependent cancellations; M2 Cox cancellations; M3 = M2 + Hawkes excitation; BG =
  M3 with the capped prior a0 = 3, the trade-gap refill iff the training days' mean spread is below 1.5 ticks, and the
  queue-sized market orders (M7); FULL = BG + agents (metaorder executors and a GLFT market maker), calibrated by
  CMA-ES (population 8, 16 generations, wide bounds) on one half of the days and tested on the other.
* **Six primary tests** per part (new instruments: unit = stock-era; later days: unit = instrument), one-sided,
  Holm-adjusted at 0.05 within each part:
  1. LL1: held-out log-likelihood of M1 over M0 per event > 0 (sign test);
  2. LL3: Hawkes over M2 per arrival > 0 (sign test);
  3. J-agents: J(FULL) < J(BG alone) on the fold test days (Wilcoxon signed-rank);
  4. J-vs-M1: J(BG) < J(M1) (Wilcoxon);
  5. J-vs-M0: J(BG) < J(M0) (Wilcoxon);
  6. J-M7: J(BG) < J(BG without M7) (Wilcoxon).

  J = mean z² over test days and 13 closed-loop moments, z in units of the real across-day sd of the stock-era.

## 4. Results: new instruments

Unit: stock-era (20 instruments × 2 eras); FB in era A, META in era C. All 40 units complete (`missing`: none).

| Test | Units | Wins | Median difference | Hodges–Lehmann | p | p (Holm) | Confirmed |
|---|---|---|---|---|---|---|---|
| LL1: M1 over M0, nats / event | 40 | 40 | +1.01 | – | 9.1 × 10⁻¹³ | 5.5 × 10⁻¹² | **yes** |
| LL3: M3 over M2, nats / arrival | 40 | 40 | +3.76 | – | 9.1 × 10⁻¹³ | 5.5 × 10⁻¹² | **yes** |
| J-agents: FULL < BG | 40 | 23 | −0.09 | −0.22 | 0.14 | 0.14 | **no** |
| J-vs-M1: BG < M1 | 40 | 36 | −7.69 | −11.04 | 1.8 × 10⁻⁴ | 7.1 × 10⁻⁴ | **yes** |
| J-vs-M0: BG < M0 | 40 | 34 | −7.43 | −8.89 | 2.1 × 10⁻⁴ | 7.1 × 10⁻⁴ | **yes** |
| J-M7: BG < BG without M7 | 40 | 35 | −1.05 | −1.41 | 2.3 × 10⁻⁴ | 7.1 × 10⁻⁴ | **yes** |

* **Likelihood.** Every one of the 40 day-bootstrap intervals lies above zero for both gains: LL1 +0.57 to +2.07 nats
  per event, LL3 +2.85 to +5.07 nats per arrival (per-unit table in `results.md`); in development the ranges were
  +0.7 to +2.7 and +2.8 to +4.1.
* **J.** Median over stock-eras: M0 11.15, M1 13.77, BG without M7 4.83, BG 2.51, FULL 2.87. The four BG losses
  against M1 are AMZN A, AVGO A, COST C and GOOG A, the BG runaways.
* **Agents.** FULL beats BG in 23 of 40; it removes BG's runaway on AMZN A and COST C but runs away itself on ADBE A,
  AVGO C and MU C (AVGO A and GOOG A run away under both). With the agents, 1-minute volatility is at the real level
  (|z| ≤ 0.9) in 24 of 40 stock-eras, against 12 for BG, 20 for M0 and 0 for M1 (secondary, descriptive).

## 5. Results: later days

Unit: instrument (20 new + 4 development instruments); every model fitted on the 8 full era-C development days
only; 3 test days, 2 seeds; FULL = mean over the two era-C agent folds. All 24 units complete.

| Test | Units | Wins | Median difference | Hodges–Lehmann | p | p (Holm) | Confirmed |
|---|---|---|---|---|---|---|---|
| LL1: M1 over M0, nats / event | 24 | 24 | +1.16 | – | 6.0 × 10⁻⁸ | 3.6 × 10⁻⁷ | **yes** |
| LL3: M3 over M2, nats / arrival | 24 | 24 | +3.98 | – | 6.0 × 10⁻⁸ | 3.6 × 10⁻⁷ | **yes** |
| J-agents: FULL < BG | 24 | 17 | −0.64 | −1.49 | 0.0058 | 0.0058 | **yes** |
| J-vs-M1: BG < M1 | 24 | 23 | −9.75 | −13.19 | 4.5 × 10⁻⁵ | 1.8 × 10⁻⁴ | **yes** |
| J-vs-M0: BG < M0 | 24 | 21 | −10.81 | −11.94 | 7.0 × 10⁻⁴ | 0.0021 | **yes** |
| J-M7: BG < BG without M7 | 24 | 19 | −1.15 | −1.43 | 0.0010 | 0.0021 | **yes** |

* **J.** Median over instruments: M0 21.62, M1 22.71, BG without M7 5.00, BG 3.22, FULL 3.23 (BG on the agents'
  evaluation runs 3.33). Every model is further from the later days than from held-out development days (median J of
  M0 11.15 → 21.62, M1 13.77 → 22.71, BG 2.51 → 3.22; different units, so indicative only), consistent with the market
  drifting between the fitting period and the later days.
* **Runaways.** BG on COST (J 229, the spread too wide on all 3 days, as on COST in era C) and M1 on PFE (J 118,
  volatility); FULL none.
* **Agents.** The agent test is clean here: 16–18 Dec 2025 were never in any fit. FULL beats BG in 17 of 24
  instruments, among them 3 of the 4 development instruments (not MSFT: 2.18 against 1.97).

## 6. Secondary and exploratory

### 6.1 Descriptive (pre-registered secondary)

* **Volatility at the real level** (1-minute realised variance, |z| ≤ 0.9). New instruments: FULL 24 of 40, BG 12,
  M0 20, M1 0. Later days: BG 4 of 24, M0 13, M1 0 (FULL is not tabulated for the later days by the frozen analysis).
  Poisson often has the right volatility while missing the other moments; queue-reactive never does.
* **Effect sizes:** medians and Hodges–Lehmann estimates in the tables of sections 4 and 5; per-unit tables in
  `runs/confirm/results.md`.
* **Secondary fills on the later days** (EXP-5 on 16–18 Dec 2025 for the 4 development instruments, same design as
  Stage 8 increment 6 with the frozen recipe; one run per era-C agent fold). All 192 tasks completed (183411: 109,
  183412: 83; 0 failed) by 23:53 IST; analysed with the unchanged `exp5 analyze` per fold
  (`runs/confirm/exp5_oot_f{0,1}/exp5_results.json`, log `runs/confirm/exp5_oot_analyze.log`): 12 stock-days per arm,
  1 180 800 runs (main) and 288 000 (order flow alone), 0 failed, 1 entry dropped of 35 999.

| Quantity | Fold 0 | Fold 1 | Development, 2025–26 days | Development, all days |
|---|---|---|---|---|
| Fill tests passing (fine cells, six metrics) | 889 / 3 417 (26 %) | 895 / 3 417 (26 %) | 1 353 / 4 988 (27 %) | 3 449 / 9 630 (36 %) |
| Failing fill-probability cells: too few / too many fills | 191 / 424 | 208 / 401 | | 771 / 721 |
| Join orders filled within 1 s: simulated / real | 0.25 / 0.24 | 0.21 / 0.24 | 0.23 / 0.26 | |

  Every later-day cell has exactly 3 days (development cells: 3 to more than 10), so its band comes from 3 day pairs
  and a pass needs all 3 days. Like for like, the development era-C cells with exactly 3 days pass 27 % (356 / 1 337).
  The later days therefore pass as often as the development days of the same period; the 36 % of the development
  study includes 2019–21, which passes more often. Within 1 s the simulated fill rate is at the real level (0.21–0.25
  against 0.24); the failures now lean to too many fills, as noted for AMD and MSFT in 2025–26 after the queue-sized
  market orders. The yardsticks in the last two columns and the 3-day comparison were chosen after the results were
  read (descriptive).

### 6.2 Sensitivity (exploratory, `runs/confirm/sensitivity.md`; designed after the freeze, before the results)

| Comparison | Part | Robust J (median abs z): wins, p | One unit per instrument: wins, p | Leave-one-moment-out: largest p |
|---|---|---|---|---|
| J-agents | new | 23/40, 0.21 | 14/21, 0.14 | 0.21 |
| J-vs-M1 | new | 36/40, 1.2 × 10⁻⁶ | 17/21, 0.10 | 2.1 × 10⁻⁴ |
| J-vs-M0 | new | 30/40, 0.0053 | 17/21, 0.10 | 0.062 |
| J-M7 | new | 28/40, 0.0063 | 17/21, 0.10 | 0.12 |
| J-agents | later | 15/24, 0.076 | 17/24, 0.0058 | 0.016 |
| J-vs-M1 | later | 19/24, 3.7 × 10⁻⁴ | 23/24, 4.5 × 10⁻⁵ | 0.004 |
| J-vs-M0 | later | 19/24, 0.0027 | 21/24, 7.0 × 10⁻⁴ | 0.24 |
| J-M7 | later | 14/24, 0.19 | 19/24, 0.0010 | 0.66 |

* The order-flow comparisons against M1 hold under every variant. Against M0 they hold under the robust error but
  rest on single moments in some variants (largest leave-one-moment-out p 0.062 and 0.24; Poisson's worst moment is
  the trade-sign autocorrelation at lag 1, mean z² 172 and 190).
* The M7 gain on the later days does not survive the robust error (14 of 24) or leaving out its strongest moment;
  on the new instruments it does under the robust error (28 of 40). Its per-unit gain is small (median −1.1 in J).
* With one unit per instrument, the new-instrument p-values rise to 0.10–0.14 despite 17 of 21 wins, most likely
  because averaging the two eras lets a runaway era dominate its instrument and the Wilcoxon ranks those losses
  highest.
* Per-moment mean z² (new instruments) is dominated by the spread for BG (1.3 × 10⁷) and FULL (8.3 × 10⁶): the
  runaways. Apart from the spread, BG's largest are the add and cancel rates and volatility (5–7) and FULL's are
  volatility (7.3) and the best-queue sizes (about 5); these means include the runaway units.

### 6.3 Other venues: BX and PSX through the same engine (exploratory; `runs/confirm/venues.md`)

Nasdaq BX and PSX ITCH 5.0 sample files of 8 era-A days (30 Jan, 27 Mar, 30 May, 30 Jul, 30 Aug, 30 Oct, 30 Dec 2019,
30 Jan 2020; 9.3 GiB) were ingested and replayed for the 24 instruments of the ingest (META does not exist in era A):
`scripts/cluster/n65_venues.sh`, array 183301.

* **Replay.** All 384 venue symbol-days replay clean through the unchanged engine and ingest (0 crossed books,
  0 executions away from the best price, 0 replay anomalies; 28.1 M messages). The exchange layer needed no change
  for either venue.
* **FIFO share** (visible executions that hit the oldest visible order at their price), pooled per day:

| Day | PSX rule | BX | PSX | Nasdaq (same symbol-days) |
|---|---|---|---|---|
| 30 Jan 2019 | pro rata | 0.998 | 0.877 | 0.982 |
| 27 Mar 2019 | pro rata | 0.999 | 0.859 | 0.984 |
| 30 May 2019 | pro rata | 0.999 | 0.885 | 0.986 |
| 30 Jul 2019 | pro rata | 1.000 | 0.913 | 0.981 |
| 30 Aug 2019 | pro rata | 1.000 | 0.918 | 0.988 |
| 30 Oct 2019 | pro rata | 0.998 | 0.918 | 0.984 |
| 30 Dec 2019 | price/time | 0.998 | 0.974 | 0.986 |
| 30 Jan 2020 | price/time | 0.998 | 0.985 | 0.987 |

* **A rule the check was not told about.** PSX allocated executions among same-price displayed orders pro rata by size
  until 1 Nov 2019 and by price/time afterwards (Nasdaq's PSX article, editor's note of 6 Nov 2019; Federal Register
  2020-07653). The prediction was written before the venue results were read (`NOTES_AFTER_FREEZE.md`, 13:45 IST; the first two venue tasks had finished on the cluster a minute earlier, unread):
  PSX clearly below BX and Nasdaq on the pro-rata days, close to them after the change. It holds: PSX 0.859–0.918 on
  the 6 pro-rata days and 0.974–0.985 on the 2 price/time days (one-sided Mann–Whitney with days as units, p = 0.036,
  the smallest attainable with 6 + 2 days); BX 0.998–1.000 throughout.
* **What it means for the simulator.** The engine's strict price/time priority is right for BX (99.9 %) and close for
  Nasdaq (98.5 %; the rest is the known 1–8 % of non-FIFO executions of EV-07), and would have been wrong for PSX before
  November 2019. The FIFO-share check is sensitive enough to detect an allocation rule from public data alone. PSX's
  shares are not near 0 under pro rata because a level with one visible order is FIFO-consistent under any rule.
* Not done: order-flow fits or simulations on BX/PSX (the study's order-flow tests stay Nasdaq only).

## 7. What this changes

* **Confirmed claims.** On data that played no part in any choice: queue state and Hawkes clustering raise the
  held-out likelihood (40 of 40, 24 of 24); our order flow (BG) is closer to real days than Poisson and queue-reactive;
  queue-sized market orders lower J. These are now confirmed results, not development results.
* **Narrowed claim: agents.** "With agents, held-out error falls in all 8 stock-eras" does not generalise to new
  instruments (23 of 40, not confirmed). On later days of the same instruments the agents help (17 of 24, confirmed).
  The claim becomes: agents help on later days of a calibrated instrument; on a new instrument, not reliably.
* **New failure: runaway spreads on wide-spread books** (7 of 40 new stock-eras; none of 13 narrow-spread books).
  All are books without the refill (which applies only below 1.5 ticks); BG without M7 runs away in 2, BG in 4. The
  mechanism is not yet known. A fix must go through the held-out screen and then a fresh confirmation on new data;
  the frozen results above stay as they are.
* **M7.** Confirmed in both parts, but the later-day gain is small and fragile in the exploratory checks, and M7
  coincides with more runaways on wide-spread books. Keep it, with the runaway investigation first in line.
* **Talk and claims.** Slides 19–23 of `presentation/main.pdf` and the speaker script show these results: verdict
  "mostly" for the confirmation, the agent result as not confirmed on new stocks, the runaways as a limitation.

## 8. Limitations of this study

* **Second-order leak in the new-instrument agent test** (noted before results, `NOTES_AFTER_FREEZE.md`): the agents
  of a fold are calibrated against leave-one-day-out backgrounds that were fitted with the test days included. The
  later-day test is free of it.
* **One frozen recipe** for every instrument: a0 = 3 and the 1.5-tick refill rule summarise development choices; a
  per-instrument choice could do better, but would have to be selected and confirmed again.
* **Three later days** only: the later-day units are instruments, each with 3 days, so per-instrument J is noisy.
* **Same exchange family.** All order-flow tests are on Nasdaq; BX and PSX enter only through replay conformance.
* **The runaway count is descriptive.** The threshold (J > 100) and the split by spread width were chosen after the
  results were read; they describe the failure and point to where to look, and confirm nothing.
* **Agent parameters are not identified** (development finding); the agent tests compare calibrated configurations,
  and their error bars cover seeds, not parameters.
* **The secondary fill tests on the later days** cover 4 instruments and 3 days, so every cell rests on 3 days;
  they are descriptive and compared only with development days of the same period.
