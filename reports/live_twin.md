# Live intraday twin for strategy development under scenarios (programme started 21 Dec 2026)

**Request.** A realistic simulator for developing trading strategies under the scenarios a trader faces during the
day, of a kind not done before. User decisions (21 Dec): *live intraday twin*; scenarios: our choice of the best
grounded set; strategies: market making *and* large-order execution.

**What exists (web search, 21 Dec).** Controllable or regime-conditioned generators of order books: MarS (2025),
DiffLOB (IJCAI 2026), FlowLOB (2026), M3 (2026); strategy stress tests on synthetic order flow (open-source projects).
**Gap:** none (i) re-fits the simulator to the session in progress and scores its forecast of the next half hour
against what the market then did; (ii) tests scenario realism on held-out real episodes with frozen tests; (iii) puts the
strategy's own orders, with real queue position and price impact, inside those scenarios.

**Base.** The paper's order-level simulator (order flow `m3qdrktv`, frozen for the paper; not changed here) and its
warm start: the real day builds the book until time T, the model generates the flow after T (`flow-sim --from T`).
Agent layers for executors and market makers exist (`flow-sim --agents`).

## Steps

1. **Headroom (real data only).** Does the session so far predict the next 30 minutes? Persistence of each day's
   deviation from the stock's usual intraday profile, by statistic. Without persistence, live re-fitting cannot help.
2. **Live re-fit.** At each half hour T, scale the model's rates (by event class and side; cancellation and excitation
   if step 1 says so) to the session so far, shrunk to the usual; window and shrinkage chosen on development stocks.
3. **Forecast test (development).** From the real book at T, simulate T to T+30 min (many seeds); score the 13
   statistics and passive fill rates against the real window (proper scores, interval coverage). Baselines: the static
   twin (no re-fit), the usual value for that time of day, persistence (last window), queue-reactive with the same re-fit.
4. **Scenarios grounded in real episodes.** Windows that start a stress state in real data (top decile of volatility,
   bottom decile of depth, wide spread, strong one-sided flow): the twin started at the onset must reproduce the rest
   of the episode. What-if magnitudes only from empirical quantiles (`stress_testing.md`).
5. **Strategies.** Market maker and executor through the agent layer. Passive fills are scored against the replayed
   queue. Price impact cannot be learned from public order flow (paper, Section 7): the impact layer is calibrated to
   the published square-root law and labelled as calibrated, not tested.
6. **Freeze, then test once.** The 24 stocks sealed for the paper were never used to develop the twin: they are its test
   stocks. Final stress test: three real stress days never downloaded (BX 28 Dec 2018, BX 2 Mar 2020, PSX 28 Dec 2018).

## Log
* 21 Dec: step 1 submitted (job 191344, development stocks, `scripts/twin/headroom.py`).
* 21 Dec, step 1 result (real data, 48 development stock-eras, 456 stock-days, twelve 30-min windows 09:45-15:45):
  the day's deviation from the usual window carries over to the next half hour. Lag-1 correlation of the deviation:
  limit-order and cancellation rates 0.83-0.84, market-order rates 0.75, best sizes 0.80-0.81, spread 0.83, price
  changes 0.83, volatility 0.65, sign memory lag 1 0.54, lag 10 0.25. Pooled shrinkage beta 0.18-0.91 by statistic.
* 21 Dec, step 2: `python/mscl_v2/twin/live.py` (re-fit: season bins of [T, T+30 min) scaled by exp(beta x deviation of
  the last window); cancellation hazards by the excess of cancellations over limit orders).
* 21 Dec, step 3 pass 1 (static and re-fit twin, 6 runs per window, 168 stock-days = every third development day,
  11 decision times 10:15-15:15, `scripts/twin/forecast.py run`). First launch (jobs 191729/191730) lost most runs:
  the job's work directory under /tmp on the compute nodes was removed by something outside the job while it ran
  (FileNotFoundError in 15 891 runs). The 1 564 window files with a failed run were moved to `twin/fc_dev_failed_tmp/`
  (not used); the 284 complete windows were kept. Fix: work directory on the node's /var/tmp, recreated if removed, a
  run repeated once if its files vanish (`live.forward`); relaunched as 8 jobs (191751-191758) that also run pass 2.
* Interim (490 windows, pass 1 only): persistence (usual + beta x last deviation) median J 0.31, mean 0.63; usual 0.94 /
  1.12; static twin 1.82 / 2.33; re-fit twin 1.58 / 2.40. The model alone is far behind persistence (mean J +1.70,
  95 % interval over stock-eras [+1.09, +2.41]); its worst statistic is the spread. The re-fit beats the static twin in
  62 % of windows but not on average: scaling cancellations widens spreads on some books (INTC 2025-26). Past-only
  versions of the forecasts (only days before the forecast day) cost little: persistence +0.03 mean J.
* Design change (before any pass-2 result): **anchored twin.** The static runs of pass 1 give the model's own forecast;
  pass 2 scales limit orders and market orders of [T, T+30 min) by exp(gap), gap = persistence forecast - static mean
  (arm tgt), and also cancellations by the clipped difference, within +-25 % (arm tgtc). Each run draws its own log
  multipliers around the gap from the joint 6 x 6 covariance of the persistence forecast's residuals on development
  stocks (correlations 0.63-0.99: the rates of a busy half hour move together), so the spread of the runs carries the
  forecast's real uncertainty and can be tested for calibration. Seeds of the draws: crc32 of stock and day.
* Step 4 design (pass 3, arm flow, jobs 191759-191766 after each pass-2 job): the window's real rates are given
  (known only afterwards), cancellation excess clipped as in tgtc, no draws. Question: given the flow of a stressed half
  hour, does the twin build the real book (spread, best sizes, price changes, volatility, sign memory)? Scored on Jb
  (J over the 7 book statistics) on all windows and on windows that turned out volatile or thin.
* Step 5 fills: `scripts/twin/schedule.py` writes day-long parameter files in which each half hour from 10:15 is
  anchored to its persistence forecast (arm tgt; cancellation hazards are not time-binned and stay as fitted). The
  paper's fill tool then places the same 3 000 hypothetical orders per day in it; error of the fill share within
  1 / 10 / 60 s against the replayed real queue, as in the paper. Needs the static runs of every half hour of the 76
  development fill days: the 28 in the forecast sample plus 48 more (static only, `twin/fc_fill`, jobs 191767-191769).
* Step 5 impact: `ImpactOverlay` and the `Refill` agent added to `crates/mscl-agents` (probe option `impact`; off by
  default). With it off, the new binary `bin/flow-sim-t` gives byte-identical flow, grid and order files to the paper's
  `bin/flow-sim-a` (MSFT 2019-07-30 10:30-10:40, with and without a probe). Test `scripts/twin/impact.py`: from 10:30 with
  the real book until then, TWAP of phi x V_hat over 30 min, V_hat and sigma_hat estimated live from 09:45-10:30;
  arms own / sqrt (refill of children that do not clear the level) / sqrtall (every child refilled); Y = 0.75 (centre of
  the earlier simulator's pre-registered band 0.5-1), tau0 1 s. Selection rule fixed before the runs: delta in
  [0.4, 0.6] and Y in [0.5, 1]; sqrt preferred if both pass. 12 stock-eras x 2 days x 4 seeds (jobs 191770-191772).
* 21 Dec ~17:45, interim pass 2 (202 windows, 19 stock-days; development): **the anchored twin does not work as
  designed.** Coverage of the rates rises from about 10 % to about 50 % (calibrated: 86 %), but the realised rates move
  only a fraction of the intended amount and the book gets worse. Pooled response of the realised log rate to its own
  log multiplier (regression over 1 272 runs, arm tgt): limit orders 0.37-0.49, market orders 0.29-0.40; mean realised
  shift 0.26-0.28 against an intended 0.39-0.54. Cancellation scaling (tgtc) moves the mean spread by tens of ticks per
  unit. Interpretation: real busy half hours raise all event classes together; scaling some classes of the model alone
  breaks the balance that keeps its book stable.
* Defect found (affects the dev arms live and tgtc only): `refit` and `anchor` scaled `cancel.away` together with the
  planned hazard, but `away` is a relative multiplier of the planned hazard (exposure-weighted mean 1). Orders one or more
  ticks behind the best therefore had their cancellation hazard scaled twice (mc^2 instead of mc). Not used further.
* Next design: **business-time twin** (`live.clock`): the model's clock runs m times faster or slower over the half hour
  (baseline rates and cancellation hazards x m, cancellation age bins / m, excitation delays / m, refill delays / m and
  refill hazards x m; event-time laws unchanged). m from the persistence forecast of the six rates.
* 21 Dec ~17:40, impact interim (10 of 24 stock-days, 240 pairs per arm): **both overlay arms fail the selection rule
  fixed before the runs.** Impact at the end of a 30-min TWAP, in units of the day's sigma (target with Y = 0.75:
  0.007 / 0.024 / 0.075 at 0.01 % / 0.1 % / 1 % of the day's volume): own +0.003 / +0.108 / +0.765 (delta 0.84);
  sqrt +0.002 / +0.106 / +0.434 (delta 0.61, Y 7.2); sqrtall +0.018 / +0.070 / +0.385 (delta 0.69, Y 9.3). The overlay
  itself adds about 0.075 at 1 %; the rest is the simulator's reaction to the strategy's trades even when every child is
  refilled. Live estimates of the day's volume and volatility from 09:45-10:30 are unbiased (median ratio to the real
  day 1.01 and 1.01; IQR 0.82-1.05 and 0.87-1.17).
* Diagnosis and second round (design change after the failure): the model's market-order self-excitation reproduces
  the persistence of real trade signs, which comes mostly from traders splitting their own orders (Toth et al. 2015).
  A strategy's trades therefore draw the background's "continuation" on top of the strategy's own schedule. New model
  option `agent_mkt_no_mkt_kids` (crates/mscl-flow, off by default): a market order whose aggressor is an agent draws
  no market-order children (they are drawn and dropped, so the random streams stay aligned); its limit-order children
  are kept. `bin/flow-sim-t2` with the option off: byte-identical to the paper's binary (same check as above). Arms
  nox0 (option on, every child refilled, no overlay), nox (with the overlay), noxp (overlay, partial refill); same
  stock-days and seeds (jobs 191785-191787, `twin/imp_dev_b`).
* Business-time check (MSFT 2019-07-30 and INTC 2025-12-11 at 11:15, 3 seeds): log m = +-0.5 moves all six realised
  rates by +-0.47 to +-0.54 (response about 1, against 0.3-0.5 for the anchored arms), leaves best sizes, spread and
  sign memory unchanged (|shift| <= 0.07), and moves price changes by +-0.28 to 0.41 and volatility by +-0.33 to 0.72.
  Pass 2 was stopped (464 windows scored) and the pass-3 jobs cancelled; pass 4 (arms clk and oclk, jobs 191775-191782)
  replaces them. Fill test of the clock: `scripts/twin/fill_blocks.py` (4 half hours per fill day, 300 orders, 8 seeds).
* 21 Dec ~17:55, pass 4 interim (764 windows, 72 stock-days): business time set from the persistence forecast (clk)
  lowers mean J against the static twin by 0.19 [0.06, 0.31] (limit-order and cancellation rates improve; market-order
  rates get slightly worse); the book statistics do not change (Jb +0.09 [-0.07, +0.28]). With the half hour's real
  activity given (oclk), J falls by 0.50 but Jb only by 0.06 [-0.07, +0.19]: **the book's error does not come from the
  activity level.** Remaining pass-4 jobs stopped at ~18:05 (three of eight) to free cores; windows done stay valid.
* Diagnosis (pass 1, 1 680 pairs of consecutive windows): the static twin's error persists within a day. Correlation of
  its z error in window k-1 and k: rates 0.75-0.87, best sizes 0.81-0.85, spread 0.65, sign memory lag 1 0.59, lag 10
  0.32, price changes 0.84, volatility 0.75. Mean errors: limit orders -0.5 to -0.6 sd, market orders +0.4, best sizes
  +0.3, spread +1.1, sign lag 1 -0.7, price changes +0.8, volatility -0.75. Carrying the last error forward would cut
  the RMS z by about half for most statistics (spread 3.11 -> 2.25).
* Second design: **assimilating twin** (`scripts/twin/assim.py`, `live.knobs`). Four knobs: business time, market orders
  relative to limit orders, odds of placing inside the spread, limit-order size. After each half hour the knobs move to
  cancel part of the twin's error on that half hour (damped least squares on the targets: six rates, two best sizes,
  spread; gain 0.8, ridge 0.1, step cap 1, |theta| <= 2), using a response matrix estimated on 60 development windows by
  +-perturbation of each knob (job 191790). The twin runs every stock-day in time order from 09:45, as a desk would.
  Fill test (`fill_blocks.py`) changed to use the knobs the assimilating twin had at the start of each test half hour.
* 21 Dec ~18:15, impact round 2 interim (14 of 24 stock-days; round 1 at 23 of 24). Impact at the end of the TWAP at
  1 % of the day's volume (target 0.075 sigma): own +0.70, sqrt +0.48, sqrtall +0.29, nox0 -0.07 +- 0.03, nox
  -0.01 +- 0.03, noxp +0.19 +- 0.04 (delta 0.47, Y 1.67). Removing the strategy's market orders as parents of background
  market orders and refilling every child takes the simulator's own reaction to about zero; the overlay then carries the
  impact. Pairs are noisy (standard error about 0.03 sigma, as large as the target at 0.1 % and 1 %).
* Selection rule for round 2, written at 18:15 before the complete round-2 results: same bands as round 1 (pooled delta
  in [0.4, 0.6] and Y in [0.5, 1] over all 24 stock-days); among passing arms nox is preferred if nox0 is within two
  standard errors of zero at every size (the overlay alone carries the impact, as designed), else noxp; if none passes,
  more seeds are not added to rescue it: the failure is reported and the overlay is shipped labelled "imposed".
* Response matrix (60 development windows, 3 seeds, +-delta; median of central differences): clock moves all six rates
  by 1.00 (price changes 0.79, volatility 0.96) and nothing in the book; mkt moves market orders 0.44 and limit orders
  0.2, volatility 0.58; inside moves the spread by -2.69 ticks; size moves best sizes by 1.00 and the spread by -0.89.
  Assimilation run on 216 stock-days (the 168 of the forecast sample and the fill days) submitted, jobs 191838-191845.
* 21 Dec ~18:20, pass 4 final for the record (1 369 windows, 126 stock-days; `twin/score_pass4.json`): business time from
  the persistence forecast lowers mean J against the static twin by 0.26 [0.10, 0.41]; book statistics unchanged (Jb
  +0.16 [-0.10, +0.51]). The first re-fit (live) worsens the book: Jb +1.66 [0.36, 4.20]. The fill-day static pass and
  the last pass-4 job were stopped at 18:18 (superseded by the assimilating twin).
* Note on the sealed stress days, written before any of them was downloaded or read: PSX allocated same-price
  executions pro rata by size until 1 Nov 2019 (`reports/confirmation_study.md` 6.3), and the engine matches by
  price/time, so PSX 2018-12-28 cannot be simulated faithfully and is dropped from the twin's test for that reason. BX
  is price/time (FIFO share 0.998-1.000). BX order flow has never been fitted (the confirmation study replayed BX only);
  a BX test needs the model fitted on other BX days of the same stocks (8 era-A BX days of 2019 are on hand). The 24
  sealed Nasdaq stocks come first.
* 21 Dec ~18:45, impact rounds 1-2 complete (24 stock-days, 192 pairs per size and arm; `twin/impact_dev.json`).
  Impact at the end in sigma at 0.01 % / 0.1 % / 1 % (target 0.007 / 0.024 / 0.075): own +0.005 / +0.068 / +0.691
  (delta 1.00); sqrt -0.010 / +0.071 / +0.484; sqrtall +0.008 / +0.043 / +0.298 (delta 0.80, Y 12.4); nox0 +0.009 /
  -0.025 / -0.065 (+-0.021-0.023); nox +0.009 / -0.018 / -0.008; noxp +0.013 / +0.011 / +0.192 (delta 0.67, Y 4.25).
  **Round 2 fails its rule:** noxp is outside both bands; nox has no positive impact to fit, because the simulator's
  own reaction under nox0 is significantly negative at 1 % (-2.8 standard errors). Likely cause: the latent-liquidity
  orders that refill the strategy's children are themselves excitation parents of the background.
* Third round (new design, rule fixed before the runs, also in `scripts/twin/impact.py`): model option
  `agent_no_parents` (off by default): no event of an agent, nor of the latent liquidity behind it, is an excitation
  parent; the strategy reaches the background only through the book. Arms noxa0 / noxa. Pass: noxa0 within two
  standard errors of zero at every size, and noxa's pooled delta in [0.4, 0.6] and Y in [0.5, 1]. `bin/flow-sim-t3`
  byte-identical to the paper's binary with the options off. Jobs 191852-191854 (`twin/imp_dev_c`).
* 21 Dec ~19:40, assimilating twin, first run complete (216 stock-days, 1 848 scored forecast windows k >= 1;
  `twin/score_asm.json`). Against the static twin (stock-era clustered bootstrap, 95 %): J median 1.29 vs 1.74, mean
  difference -0.24 [-0.53, +0.06] (n.s.); book statistics Jb -0.35 [-0.66, -0.06] (significant); the free statistics
  (sign memory, price changes, volatility) Jn +0.28 [-0.02, +0.64] (worse, n.s.). RMS z: best sizes 0.76-0.88 vs 1.26,
  limit-order rates about 1.0 vs 1.4, spread 2.68 vs 2.99, but market-order rates 1.85-2.00 vs 1.29-1.35 and price
  changes 1.97 vs 1.49 (worse). Coverage of the runs' range stays low (17-24 %, calibrated 86 %). At the onset of thin or
  wide-spread half hours the book improves most (Jb median 2.24 vs 3.60, 2.02 vs 3.27).
* Diagnosis of the market orders: the mkt knob drifts to its bound (mean theta -1.1 to -1.3, 42 % at +-2) and the
  market-order error is still +0.65 to +1.19 sd, growing over the day (RMS 1.42 at k = 1, 2.41 at k = 6). Cause: most of
  the model's market orders are excitation children (of adds and of market orders), and the knob scaled only the
  baseline. Lag-1 correlation of the twin's own errors: rates 0.40, best sizes 0.12-0.30, spread 0.29 (static 0.65-0.87),
  but market orders 0.69-0.72, price changes 0.75, volatility 0.73. Lag-1 correlation of consecutive knob steps: clock
  +0.14, mkt +0.14, inside -0.52, size +0.02: the spread knob overshoots.
* Second design (changes made after the first run, on development data; the sealed stocks are untouched):
  (1) the mkt knob also scales the market-order children of every parent; upward the children factor is capped where
  the excitation's branching radius reaches 0.9 (`live.mkt_kid_cap`; factor 1.3-2.1, median 1.8; without the cap e^1
  gives radius 1.32, explosive); (2) the spread knob's gain is halved (ASM_KGAIN 1,1,0.5,1); (3) the mkt column of the
  response matrix is re-measured on the same 60 windows (other columns unchanged: they are measured at mkt = 0); job
  191869, `twin/asm2`. The fill test (job 191864) was stopped: it used the first design's knobs.
* 21 Dec ~19:45, impact round 3 complete (24 stock-days, 192 pairs per size; `twin/impact_dev3.json`). At 0.01 % / 0.1 %
  / 1 %: noxa0 -0.016 / -0.019 / -0.137 (+-0.017-0.023), noxa -0.016 / -0.011 / -0.080. **Round 3 fails its rule**:
  with the strategy cut off from the excitation, the simulator's reaction to a 1 % buy program is a price fall of 6
  standard errors. Across the arms the simulator's own reaction at 1 % runs from +0.69 (as in the paper) through +0.41
  (no refill), +0.12 (partial refill) to -0.07 / -0.14 (every child refilled): its sign and size are set by how much of
  the taken volume latent liquidity puts back, which the order-book data do not identify. By the round-2 rule no further
  rounds are run. **Shipped impact layer, labelled "imposed":** in the twin's execution results the strategy's own impact
  is the square-root propagator by assumption (Y 0.75, tau0 1 s), added to the counterfactual (dry) run of the same
  scenario and seed; the simulator's own reaction to the strategy is not used. It is calibrated to the literature's
  band, not validated.
* Scenario library, fixed 21 Dec ~20:05 before the oracle runs of the second design (none has been run on it):
  - Classes, from the real half hour against the same half hour of the stock-era's other days (z in across-day sd):
    *volatile* (volatility z in the top decile of development windows), *thin* (mean of the two best-size z's in the
    bottom decile), *wide* (spread z in the top decile), *busy* and *quiet* (mean of the six rate z's in the top / bottom
    decile). A window can be in several classes.
  - Shift of class c: the median over development windows of class c of (oracle knobs - assimilated knobs), where the
    oracle knobs are one full damped least-squares step from the twin's knobs toward the window's real targets
    (`assim.py oracle`). Deployed scenario c for the next half hour: the assimilated knobs + the shift of class c.
  - Development check: shifts estimated leaving out the window's stock (leave-stock-out), arm scn_c run on the class-c
    windows of the development stocks. Sealed test (run once with the frozen shifts): on sealed windows that turned out
    to be in class c, scenario c against the plain assimilated twin. A scenario is called realistic if its J is lower
    than the assimilated twin's on its own class (stock-era clustered bootstrap 95 % CI below zero) and its Jn (the
    statistics no knob targets: sign memory, price changes, volatility) is not worse (CI upper end below +0.25).
  - Limitation fixed in advance: the knobs act on both sides alike, so one-sided pressure (a buying or selling wave) is
    not a scenario of this library.
* 21 Dec ~19:55, re-measured response (job 191870; `twin/asm2/jacobian.json`, central and one-sided slopes against the
  static twin's runs of the same windows and seeds): the market-order knob is strongly asymmetric. Upward (excitation
  near its stability bound) +0.4 moves market orders by 4.3 per log unit, limit orders 2.4, volatility 7.2; downward
  1.85, 0.66 and 2.8. The spread knob too: inside odds up narrow the spread by 1.2 ticks per log unit, down widen it by
  3.8 (the first run's central slope 2.69 explains its overshoot when the knob sat below zero). The model has too many
  market orders and too little volatility at the same time (static mean errors +0.4 and -0.75 sd), so lowering market
  orders alone lowers volatility further.
* Second design, final (replaces the halved spread gain above, before any second-design run was scored; jobs
  191871-191878 were cancelled unfinished): (1) market-order children in the mkt knob with the stability cap;
  (2) the response matrix at the current knobs takes each knob's one-sided slope on the side the knob is on
  (`assim.jac_at`), gain 0.8 for all knobs; (3) price changes and volatility join the assimilation's targets (they
  matter to both strategies, and the forecast is scored on the next half hour, never on the window that set the knobs).
  The oracle keeps the first design's targets, so sign memory, price changes and volatility stay free there.
  Jobs 191886-191893, `twin/asm2`.
* Market-maker demonstration (`scripts/twin/mm.py`): defect found in the smoke test before any real run: the agent's
  inventory is kept in whole lots (truncated), so after partial fills P&L valued with it was off by up to tens of
  thousands of dollars; P&L uses the share inventory (bought - sold).
* 21 Dec ~22:05, second design complete (216 stock-days, 1 848 scored windows; `twin/score_asm2.json`). Against the
  static twin: J -> +0.04 [-0.33, +0.47] (no gain), book statistics Jb +0.86 [+0.13, +1.69] (**worse**, significant),
  Jn -0.03 [-0.36, +0.32] (no longer a clean out-of-target check: price changes and volatility were targets). The
  market-order fix works (RMS z 1.85-2.00 -> 1.28-1.37, as static; price changes 1.97 -> 1.40, volatility 1.70 -> 1.43),
  best sizes and the six rates stay as good as the first run, but the spread fails: RMS z 4.10 (first run 2.68, static
  2.99), |z| > 6 in 7.8 % of windows (static 3.5 %), errors up to +42 sd. **Second design rejected.**
* Diagnosis (no new runs; counterfactual steps from the saved errors): (1) the volatility target fights the spread target.
  The model is too quiet (volatility -0.64 sd) and its spread too wide (+1.5 sd) at the same time; to raise volatility
  the knobs thin the book (inside odds and size both down), which widens the spread. Without the volatility targets
  the mean step would narrow the spread (inside +0.20) and slow market orders (-0.23); with them the mean steps are
  about 0. 15 % of windows had inside and size both below -0.5, where the spread reacts far more than the one-sided
  slopes say (interaction). (2) The first update learns from the open: at 09:45-10:15 the static twin's error profile is
  unlike the rest of the day (best sizes +1.18 sd, limit orders -1.27, spread -0.66, volatility -2.71; by 11:45 about
  0.2, -0.2, +0.5, -0.6). The spread error alternated by half hour (RMS 6.1 / 2.3 / 5.0 / 2.1 / 5.1 for k = 1-5).
* Third design (development data only; the sealed stocks are untouched): (1) and (2) of the second design kept (market-
  order children with the stability cap, one-sided slopes); (3) targets back to the first design's (six rates, two best
  sizes, spread), so sign memory, price changes and volatility are again free statistics; (4) the innovation is
  corrected by the static twin's time-of-day error profile b_k (median z over development windows, `assim.py bias`,
  leave-stock-out for the development run, all development stocks for the sealed test): theta_{k+1} uses
  e_k - b_k + b_{k+1} instead of e_k (the model's usual error now is not the day's, and its usual error in the next
  half hour is expected). Jobs 191923-191930, `twin/asm3`. Same scoring; the decision between designs is made on
  development windows only and the chosen design is then frozen for the sealed test.
* MM anchors: the first attempt (job 191903) ran 16 workers out of memory (each reloaded every other day of the stock).
  `mm.py anchors` now builds additive per-day summaries once and pools them leave-one-day-out with the same formulas as
  `abm_calib.glft_anchors` (one unit rechecked against the original function in the log). Job 191931.
* 22 Dec ~00:05, third design complete (same 1 848 windows; `twin/score_asm3.json`). Against the static twin: J +0.09
  [-0.29, +0.49], Jb +1.06 [+0.48, +1.70] (worse), Jn +2.34 [+1.51, +3.34] (much worse). Rates and best sizes as good as
  before (RMS z 0.82-0.89), market orders the best yet (1.13 / 1.29), spread 2.96 (static 2.99), but sign memory lag 1
  2.53 (static 1.40) and volatility 2.54 (static 1.78). **Third design rejected.** Cause: without the volatility target
  the mkt knob settles at about -0.5 and, since the second design, it scales the market-order children of market orders
  too; that excitation carries the sign memory and much of the volatility (mean z: sign memory -1.30, volatility
  -1.38). Sources of the model's market orders (154 development windows, static runs): children of market orders 48 %
  (IQR 43-56 %), children of limit orders and cancellations 32 %, baseline 21 %.
* Fourth design (last; written before it is run): as the third, but the mkt knob scales the baseline and the
  market-order children of limit orders and cancellations only (`live.MKT_KIDS = nonmkt`, env TWIN_MKT_KIDS). These are
  the immigrants of the market-order cascades, so the knob scales the whole market-order rate in proportion while the
  market-order-to-market-order excitation (sign memory, clustering) is unchanged. Stability cap as before (radius 0.9;
  AMD 2019-07-30: cap 8.7, radius 0.60 -> 0.70 at +1). The mkt column of the response matrix is re-measured on the same 60
  windows (`twin/asm4`).
* **Selection rule among the designs, fixed before the fourth design's result:** on the 1 848 development windows a
  design is eligible if neither its Jb nor its Jn is significantly worse than the static twin's (lower end of the 95 %
  stock-era bootstrap interval of the difference at most 0); among eligible designs the one with the lowest mean J is
  used for the strategy runs, the scenario library and the sealed test, frozen as it is. If none is eligible, the
  static twin is used and the assimilation is reported as not working. Eligible so far: the first design only (J -0.24,
  Jb -0.35, Jn +0.28 [-0.02, +0.64]). No fifth design will be tried on this question.
* 22 Dec ~01:35, fourth design complete (`twin/score_asm4.json`). Re-measured mkt knob (60 windows): market orders
  +1.13 per log unit, limit orders +0.5, sign memory -0.03, volatility +1.16 (the intended proportional knob). Against
  the static twin: J -0.31 [-0.64, +0.03] (the lowest of the four designs), Jb +0.23 [-0.18, +0.70], **Jn +1.01
  [+0.38, +1.80] (significantly worse)**: sign memory lag 1 RMS z 1.84 (static 1.40), volatility 2.20 (1.78). Not
  eligible by the selection rule.
* **Selection (by the rule fixed before the fourth result): the first design** (mkt knob on the baseline only, central
  response matrix `twin/asm/jacobian.json`, targets six rates + best sizes + spread, gain 0.8, no time-of-day profile;
  in the current code `TWIN_MKT_KIDS=none`, no ASM_BIAS). It is the only design whose book and free statistics are not
  significantly worse than the static twin's. Summary of the four designs on 1 848 development windows, mean J
  difference against the static twin (95 % stock-era bootstrap): first -0.24 [-0.53, +0.06] / Jb -0.35 [-0.66, -0.06] /
  Jn +0.28 [-0.02, +0.64]; second +0.04 / +0.86* / -0.03; third +0.09 / +1.06* / +2.34*; fourth -0.31 / +0.23 /
  +1.01* (* significantly worse). Every design is far behind the persistence forecast (first design J +1.60 [+1.17,
  +2.07]). Lesson: the model cannot match the market-order rate, the volatility and the sign memory of a half hour at
  the same time with these knobs; the rate knobs work, the book's second-order statistics pay for them.
* Checks of the selected design with the current code: the 304 fill-test parameter files rebuilt with
  `TWIN_MKT_KIDS=none` are identical to those written by the first design's own run (provenance tag ignored); an
  assimilation rerun of two stock-days (job 191996, `twin/asm1chk`) is compared with the original run. Fill test of the
  selected design (arm asm1, 608 tasks, job array 191997; static fills reused where they exist).
* 22 Dec ~01:55, scenario library built from the selected design (`twin/scenario_library.json`, sha256 2e122900...;
  2 376 development windows, 238 per class). Shifts (clock, mkt, inside, size): volatile +0.07 / -0.14 / -0.02 / +0.02;
  thin -0.01 / -0.44 / -0.01 / -0.06; wide 0.00 / -0.20 / -0.06 / -0.04; busy +0.12 / -0.32 / 0.00 / -0.01; quiet
  -0.10 / -0.50 / +0.01 / +0.08. Every class lowers the market-order knob, which mostly repeats the twin's general excess
  of market orders: the generic shift (median over all windows) is -0.02 / -0.50 / 0.00 / +0.05. **Secondary control
  added before any scenario run** (does not change the fixed rule): arm gen = assimilated knobs + the generic shift
  (leave-stock-out) on the same class windows; a scenario that passes the rule is called stress-specific only if its
  J is also below gen's (95 % CI below 0). Relative to the generic shift the classes move as expected (volatile: market
  orders +0.36, clock +0.09; busy: clock +0.14, market orders +0.18; thin: size -0.11; wide: market orders +0.30, size
  -0.09), but the class-specific parts are small. Development runs: arms scn, orc (ceiling), gen; 4 jobs.
* 22 Dec ~02:00, development strategy runs of the static twin (76 fill days x 4 half hours x 8 seeds): TWAP cost,
  half-spread |error| median 0.19 bp (persistence 0.03, usual 0.15); real drift inside the twin's 50 % / 90 % bands in
  36 % / 76 % of half hours (too narrow: the twin is too quiet); imposed impact 2.18 / 6.91 bp at 0.1 % / 1 %. Market
  maker: median P&L +$18 per half hour, +0.38 bp of traded value (before the ~1.2 bp adverse-selection gap).
* Reproducibility of the selected design: rerun of two stock-days with the current code (`twin/asm1chk`) gives identical
  knobs and statistics in all 12 windows (max difference 0).
* **22 Dec ~02:25, sealed-test protocol frozen**: `reports/live_twin_protocol.md` (sha256 31acd354...). Code changes
  made for it before the freeze, none affecting development results: persistence weights from the development headroom
  (`SCORE_BETA_HEADROOM`), frozen scenario shifts for stocks outside the development set, 95 % interval for the fill
  endpoint in `fill_cmp.py`, test-tree script updated (strategy and scenario scripts, library, response matrix).
  Test tree `/wd/users/s24124/mscl_v2_twintest` built (hashes checked against the protocol); sealed window
  statistics job 192042; unit lists by `twin/seal_units.py` (sha256 4bf30f0b..., implements the protocol's sample rules).
* **22 Dec ~03:55, defect in the scenario sharding (found, not fixed in code).** `scenarios.py devrun` drops windows whose
  output already exists *before* it splits the work by `SCN_SHARD`; the four development shards started at different
  times (01:39 to 02:50), so later shards split a shorter list and about 500 of 2 380 window-arms were never run (each
  scenario class had 148-149 of its 238 windows). Which windows were missed depends only on sort order and start times,
  not on any result. A first scoring of the incomplete set was printed (only one class, quiet, passed the rule and
  the control there); it is **not** the result: the rule is applied to the complete set. Completion: one unsharded
  job (192458, `scn_job.sh 0 1`; existing files are skipped). The code is frozen by the sealed protocol, so it is not
  changed; **the sealed scenario run will be one unsharded job**, where the defect cannot occur.
* The first wait script for the sealed statistics job gave up after 2 h with the job still queued (CPU limit shared
  with other work); nothing was submitted. A new wait script runs the same steps once the job completes.
* **22 Dec 04:13, sealed window statistics extracted** (job 192042, 50 stock-eras, 475 stock-days,
  `twin/headroom_seal.json`). Unit lists (`twin/seal_units.py`): forecast sample 175 stock-days (168 of the 24 test
  stocks + 7 BKNG); fill sample 76 stock-days (no BKNG; every fill day is in the window statistics); union 223
  stock-days in 8 twin shards (28 x 7 + 27); static runs on the forecast sample in 4 shards (44, 44, 44, 43). Twin jobs
  192560-192567, static jobs 192568-192571 (16 CPUs, 3 h each).
* **22 Dec 04:50-05:41, sealed runs, infrastructure failure of the twin's output folder.** Static runs (jobs
  192568-192571): complete, 1 925 windows = 175 stock-days x 11. Real-day references (job 192575): TWAP references for
  the 76 fill days and the market maker constants (76 anchors, 0 failed; the job's non-zero exit is the final `rmdir`).
  Twin jobs 192560-192567: every job finished all 12 windows, then failed while saving with
  `OSError: [Errno 107] Transport endpoint is not connected` on the GlusterFS mount (`/wd/users`); 192561 died at start
  (0 s). Only 38 of 223 stock-days were saved. The fault is tied to the folder `twin/asm`: from the login node the
  same file names fail there, while all names write in a fresh folder. Following the protocol (an infrastructure
  failure is repeated unchanged), the twin is rerun with the same code, seeds and unit lists into a fresh folder
  `twin/asmr` (`twin/twt_asm_r.sh` differs from `twt_asm.sh` only in that folder); the 38 saved stock-days were copied
  there byte-identical and are skipped by the run. Jobs 192645-192652. Sealed results are not read yet.
* The GlusterFS fault (05:45, still present) refuses new files of some names in every folder made before ~04:30, in
  both trees (also `logs/`, `twin/`); folders made after it accept all names. Development: the scenario completion
  job (192458) and 4 fill-test tasks (NVDA, Dec 2025) failed on it while saving; the scenario runs continue in a fresh
  folder `twin/scn_dev2` (all 2 434 saved results copied, job 192656 via `twin/jobs2/scn_job2.sh`, which differs from
  `scn_job.sh` only in that folder). Sealed: every output folder of the remaining steps was created fresh before use
  (`twin/scn_seal` was refused, so the scenario runs write to `twin/scn_sealed`); job logs go to `logs2/`. No code,
  parameter or sample changes.
* **22 Dec 06:00-06:09, sealed twin rerun complete** (jobs 192645-192652, 223 of 223 stock-days; 0 failed runs).
  Stage 1 (`twin/jobs_seal/stage1.sh`): per-window files, 24 test stocks and BKNG split by symbolic links into
  separate folders (forecast windows 1 848 = 168 x 11 and 77 = 7 x 11), scoring, then fills (array 192669, 608 tasks),
  scenarios (192670 for the 24 stocks, 192671 for BKNG, one unsharded process each), execution (192672) and market
  making, static and twin (192673) submitted.

### Sealed test, endpoint 1 (primary): forecast of the next half hour, 24 stocks, 1 848 windows, 168 stock-days

**Result: FAILS the pre-set rule.** The twin's book statistics improve on the static twin, but the statistics it does
not target get significantly worse, which the rule does not allow.

| twin minus static (95 % interval, stock-eras) | sealed | development (first design) |
|---|---|---|
| Jb (book statistics; pass if upper end < 0) | **-3.33 [-7.18, -0.59]** (met) | -0.35 [-0.66, -0.06] |
| Jn (not targeted; lower end must be <= 0) | **+0.62 [+0.28, +1.02]** (not met) | +0.28 [-0.02, +0.64] |
| J (all 13) | -2.17 [-4.32, -0.63] | -0.24 [-0.53, +0.06] |

* Against persistence the twin loses again: J +1.12 [+0.11, +1.93], Jb +1.28 [-0.56, +2.70], Jn +1.85 [+1.39, +2.39].
  Medians of J: persistence 0.57, usual 0.98, twin 1.36, static 1.79 (another real day: 2). The twin's J is below the
  static twin's in 66 % of windows and below persistence's in 15 %.
* RMS z by statistic, static -> twin: event rates 1.56-1.78 -> 1.01-1.11 (now close to the usual value, 1.00); best
  bid size 3.72 -> 1.44; spread 4.55 -> 2.74; market orders 1.24-1.28 -> 1.52-1.58 (worse); price changes
  1.57 -> 2.34 (worse); volatility 1.54 -> 1.41; sign memory unchanged. The failure on Jn is the price-change rate:
  the knobs that fix the rates and the book move the mid-price activity (and the market-order rates) away from the
  real one.
* Coverage of the six runs' range stays far below the calibrated 6/7 = 86 % (10-57 %), for static and twin alike: the
  six runs are far too alike to serve as a forecast interval.
* Past-only baselines cost 0.10 (persistence) and 0.17 (usual) in J, as on development.
* Subsets: in all four onset subsets (high volatility, thin best levels, wide spread, one-sided trading) the twin's
  median J is below the static twin's (median Jb is above it for one-sided trading, 2.12 vs 1.98) and above
  persistence's.
* **BKNG (reported separately, 77 windows, 7 days):** the twin is worse than the static twin (J +8.61 [+1.60,
  +13.87], Jn +6.61 [+4.24, +8.39]); both are far from the real book (median J 6.0 static, 7.9 twin; persistence
  0.58). The twin does not handle a book whose spread is hundreds of ticks.
* Development strategy runs of the selected twin (jobs 192016/192017, 76 fill days x 4 half hours x 8 seeds, same
  seeds as static). Execution: half-spread cost |error| median 0.13 bp (static 0.19, persistence 0.03, usual 0.15),
  so the twin is better than static and the usual value but far behind persistence; drift inside the 50 % / 90 %
  bands 34 % / 68 % (static 36 % / 76 %; calibrated would be 50 / 90): the twin's runs are still too alike. Market
  maker: median P&L +$28.80 per half hour (static +$18.34), mean +$239 (static +$69), +0.45 bp of traded value (static
  +0.38), traded 5 197 vs 4 360 per run, withdrawn 13.7 s vs 0.8 s; both before the ~1.2 bp adverse-selection gap,
  which is larger than either margin.
* **22 Dec 07:05, development scenario check complete** (all 238 windows of every class; `twin/scn_dev2`, scores in
  `twin/jobs2/scn_dev_score.json`). Scenario minus twin, J and Jn (95 % intervals), and against the generic shift:
  volatile J -0.04 [-0.45, +0.28], Jn -0.03 [-0.11, +0.05]; thin +0.08 [-0.05, +0.23], +0.19 [+0.04, +0.40]; wide
  +0.10 [+0.02, +0.20], +0.16 [+0.04, +0.34]; busy -0.08 [-0.40, +0.08], +0.06 [-0.02, +0.16]; **quiet -0.33 [-0.54,
  -0.15], -0.10 [-0.24, +0.04], and below the generic shift -0.28 [-0.54, -0.09]**. Only the quiet scenario is
  realistic by the fixed rule and stress-specific by the control (the same verdicts as on the incomplete set). The
  oracle step (ceiling) has J significantly below the twin's only for quiet (-0.29 [-0.56, -0.02]); for volatile its
  Jn is lower (-0.24 [-0.45, -0.02]) but its J is not. Setting the knobs to a stressed window's own rates, sizes and
  spread does not reliably bring the whole book to the real one, so the knobs cannot express these stresses. **Market-making scenario arm for the sealed test, decided now, before any sealed scenario
  result: quiet only** (tasks `twin/jobs_seal/mm_scn_tasks.txt`, 304, job 193291).

### Sealed test, endpoint 4: large-order execution (76 fill days of 16 stock-eras, 4 half hours, buy and sell, 8 seeds)

* Half-spread cost, median |forecast - real| (bp): twin 0.18, static 0.24, persistence 0.13, usual 0.24. The twin
  beats the static twin and the usual value but not persistence, as on development (0.13 / 0.19 / 0.03 / 0.15).
  Supplementary paired check (added after the result; not in the protocol; stock-era resampling, 2 000, seed 0, 608
  half-hour sides): twin minus persistence mean +0.28 bp [+0.13, +0.45], median +0.06 [+0.04, +0.13] (the twin is
  closer in 27 %); minus usual mean +0.15 [-0.04, +0.38], median +0.00 [-0.06, +0.05]; minus static mean -0.06
  [-0.24, +0.13], median -0.02 [-0.07, -0.005] (closer in 64 %). So the twin's cost forecast is worse than
  persistence and not distinguishable from the usual value on the paired view.
* **Drift bands: calibrated by the pre-set rule.** Real half hours inside the twin's 50 % / 90 % bands: 49 % / 87 %
  (rule: [40, 60] and [85, 95]); static 50 % / 85 % (just inside). On development both were too narrow (twin 34 / 68,
  static 36 / 76), so the sealed calibration is not a property the development data showed; it rests on 304 half
  hours of 16 stock-eras.
* Impact (imposed square-root law, not tested): 1.76 / 5.57 bp at 0.1 % / 1 % of the day's volume.
* Development fill test of the selected twin complete (608 tasks; 17 NVDA tasks lost to the GlusterFS fault rerun
  unchanged into the fresh folder `twin/fills_blkr` with all other results copied, job 192919; 304 of 304 half hours
  common; 8 stock-eras). Mean absolute error of the fill share, twin minus static (95 % interval over stock-eras):
  1 s +0.032 [-0.002, +0.080]; **10 s -0.011 [-0.063, +0.039]** (the sealed endpoint's statistic: not below 0 on
  development); 60 s -0.022 [-0.046, -0.004]. Levels: static 0.070 / 0.139 / 0.118, twin 0.102 / 0.128 / 0.096,
  another real day 0.099 / 0.150 / 0.083. Markouts: twin's error slightly larger (10 s 1.31 vs 1.20 bp, bias +1.23
  vs +1.11: the twin keeps the adverse-selection gap).

### Sealed test, endpoint 2: passive fills (76 fill days, 16 stock-eras, 304 half hours, 300 orders x 8 seeds each)

**Result: FAILS.** Mean absolute error of the share of orders filled within 10 s, twin minus static: **+0.023
[-0.002, +0.052]** (pass needs the upper end below 0; the point estimate is worse). 1 s +0.005 [+0.0003, +0.011]
(worse); 60 s +0.016 [-0.006, +0.042]. Levels (static / twin / another real day): 1 s 0.029 / 0.035 / 0.035; 10 s
0.108 / 0.131 / 0.102; 60 s 0.150 / 0.165 / 0.148. Markouts: the simulated price after a fill is too kind to the
passive order in both (10 s bias +1.63 bp static, +1.79 bp twin; 60 s +0.96 / +1.22), larger than on development
(+1.11 / +1.23). Correcting the half hour's rates and book does not make the queue's fills more realistic.

### Sealed test, endpoint 3: scenarios (frozen library; 24 stocks; windows that turned out to be in each class)

**Result: no scenario is realistic by the fixed rule.** Scenario minus twin, J and Jn (95 % intervals):

| class | windows | J | Jn | J against the generic shift | oracle step minus twin, J |
|---|---|---|---|---|---|
| volatile | 240 | -0.01 [-0.12, +0.09] | +0.01 [-0.07, +0.10] | -0.22 [-0.50, -0.01] | +1.19 [+0.27, +2.23] |
| thin | 140 | +0.13 [+0.04, +0.21] | +0.06 [-0.08, +0.16] | -0.04 [-0.21, +0.13] | -0.09 [-0.43, +0.29] |
| wide | 202 | +0.09 [-0.01, +0.21] | +0.04 [-0.07, +0.16] | +0.12 [-0.10, +0.45] | +0.81 [-0.01, +1.79] |
| busy | 202 | +0.08 [-0.04, +0.21] | +0.10 [+0.04, +0.18] | -0.04 [-0.20, +0.13] | +0.74 [-0.01, +1.70] |
| quiet | 233 | +0.28 [-0.30, +1.54] | -0.26 [-0.43, -0.09] | +0.50 [-0.29, +2.16] | +0.20 [-0.41, +1.04] |

* Quiet, the only scenario realistic on development, does not replicate: its median J is lower than the twin's
  (1.41 vs 1.52) and its Jn is significantly lower, but a few windows with large errors raise its mean J.
* Volatile is below the generic shift (the control) but not below the twin itself, so it is not realistic.
* The oracle step, the ceiling of this design (knobs set to the window's own rates, sizes and spread after the
  fact), is not better than the twin on J in any class and is significantly worse for volatile: these four knobs
  cannot express the stressed half hours of the sealed stocks.
* BKNG (reported separately): 6-8 windows per class from one or two stock-eras; the intervals collapse to a point, so
  the rule's verdicts there (wide and quiet "True") are not interpretable and are not counted.

### Sealed test, endpoint 5: market making (descriptive only; 76 fill days, 4 half hours, 8 seeds; 2 432 runs per arm)

| arm | P&L per half hour, median / mean | bp of traded value, median | shares traded per run | withdrawn |
|---|---|---|---|---|
| static | +$2.20 / +$7.10 | +0.29 | 1 470 | 1.8 s |
| twin | +$5.50 / +$118.63 | +0.38 | 2 222 | 17.3 s |
| twin + quiet scenario | +$3.00 / +$103.16 | +0.34 | 1 718 | 10.3 s |

Every margin is far smaller than the simulated adverse-selection gap measured on the same days (fill test: +1.6 to
+1.8 bp at 10 s), so with real adverse selection all three margins would likely be negative; the differences between
the arms are not evidence of a better or worse strategy. The twin trades more and withdraws more than the static twin.
The quiet scenario arm was chosen on development before any sealed scenario result and did not itself pass on the
sealed data.

### Sealed test: summary (22 Dec 2026, all endpoints run once as frozen)

| endpoint | rule | result |
|---|---|---|
| 1 forecast of the next half hour (primary) | Jb below static and Jn not worse | **fails** (Jb -3.33 [-7.18, -0.59] met; Jn +0.62 [+0.28, +1.02] not) |
| 2 passive fills within 10 s | below static | **fails** (+0.023 [-0.002, +0.052]) |
| 3 scenarios | J below twin and Jn not worse by > 0.25 | **none realistic** (quiet, realistic on development, does not replicate) |
| 4 execution | cost forecast vs persistence and usual; drift bands calibrated | cost: worse than persistence, like the usual value; **bands calibrated** (49 % / 87 %) |
| 5 market making | descriptive | margins below the simulated adverse-selection gap in every arm |

What the sealed test supports: a live correction of the paper's model after every half hour makes its rates, best
sizes and spread much closer to the real next half hour than the uncorrected model (on 24 unseen stocks), and the
predictive bands for a large order's price drift were calibrated on the sealed days. What it does not support: a
twin that beats simply carrying the last half hour forward (persistence wins on every endpoint where it applies), a
twin whose untargeted statistics (price changes, sign memory, volatility) and queue fills are right, or scenarios
that reproduce stressed half hours. BKNG, the very wide-spread stock, is worse in the twin than in the uncorrected
model.

Figure: `reports/figures/live_twin_sealed.{pdf,png}` (`scripts/twin/fig_sealed.py`): the differences above with their
95 % intervals, development against the sealed test.
