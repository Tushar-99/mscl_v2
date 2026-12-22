# Live intraday twin: protocol of the sealed test (frozen 22 Dec 2026, before any sealed data is read by the twin)

Written after the development work in `reports/live_twin.md` and before the twin's tree for the sealed test exists. The
sealed stocks have never been used to develop the twin. Everything below is run once; a run that fails for an
infrastructure reason (node failure, file system, work directory removed) is repeated unchanged and logged. No code,
parameter, rule or sample changes after the sealed window statistics are extracted.

## What is tested
The selected twin (first design, chosen by the rule fixed before the fourth design's result): from the real book at
the start of each half hour, the paper's order-flow model (leave-one-day-out fits of the sealed study, read only) runs
the next 30 minutes with four knobs (business time, market orders relative to limit orders on the baseline only,
odds of placing inside the spread, limit-order size) that the twin sets after every half hour from its own error on
that half hour: damped least squares on the six rates, two best sizes and the spread, gain 0.8, ridge 0.1, step cap
1, |theta| <= 2, response matrix `twin/asm/jacobian.json` (central differences, development), knobs 0 at 09:45.
6 runs per window, seeds 9000 + 100 k + seed (1-6). Environment: `TWIN_MKT_KIDS=none`, ASM_BIAS unset, ASM_TARGETS
0-8, ASM_KGAIN 1,1,1,1. Baselines: the static twin (knobs 0, same seeds), the usual value of the half hour (mean of
the other days of the stock-era), persistence (usual + beta x the day's deviation in the half hour before; beta from
the development stocks, `SCORE_BETA_HEADROOM=twin/headroom_dev_frozen.json`) and their past-only versions.

## Sample
* Stocks: the 25 stocks sealed for the paper; 24 form the test, BKNG (stress stock of the paper, spreads of hundreds
  of ticks) is reported separately and never pooled. Eras A (2019-21, 11 days) and C (2025-26, 8 days).
* Forecast sample: per stock-era the days sorted by date at positions 0, 3, 6, 9 (the development rule): 168 stock-days
  of the 24 stocks + 7 of BKNG. Windows k = 1-11 (decision times 10:15-15:15).
* Fill and strategy sample: the paper's sealed fill stock-days (`mscl_v2_seal/fill_seal.txt`, model m3qdrktv), sorted
  by stock and date, every second one from the first (76 of 152). Test half hours k = 2, 5, 8, 11.
* The twin is run on the union of both samples (every half hour of each stock-day, in time order).

## Endpoints and rules
1. **Forecast of the next half hour (primary).** Mean Jb (the 7 book statistics: best sizes, spread, sign memory at
   lags 1 and 10, price changes, volatility) of the twin minus the static twin over the forecast windows of the 24
   stocks, 95 % interval by resampling stock-eras (2 000, seed 0; `score.py`). **Pass: upper end below 0**, and Jn
   (sign memory, price changes, volatility: not targeted) not significantly worse (lower end at most 0). Reported with
   it: J, Jb, Jn against static and against persistence (development: the twin loses to persistence, J +1.60), RMS z
   per statistic, coverage of the runs' range, the onset and outcome subsets.
2. **Passive fills.** Same 300 hypothetical orders per half hour as the development fill test (`fill_blocks.py`,
   `fillblk.sh`, 8 seeds), arms static and asm. Endpoint: mean absolute error of the share of orders filled within 10 s
   (cells of the paper), twin minus static, per stock-era, 95 % interval over stock-eras (`fill_cmp.py`). Pass: upper
   end below 0. Reported: 1 s and 60 s, markouts 10 s and 60 s (the twin's known adverse-selection gap).
3. **Scenarios.** Frozen library (`twin/scenario_library.json`: development thresholds and full development shifts).
   On sealed windows that turned out to be in class c (z of the real window against the usual, frozen thresholds),
   scenario c (twin knobs + shift c) against the twin. **Realistic by the rule fixed 21 Dec ~20:05:** J lower (95 %
   interval below 0) and Jn interval upper end below +0.25. Secondary control fixed 22 Dec ~01:55: stress-specific only
   if J is also below that of the generic shift (interval below 0). The oracle step (orc) is reported as the ceiling.
4. **Large-order execution (TWAP of 0.1 % and 1 % of the day's volume over the half hour, 360 children every 5 s).**
   Half-spread cost: median |forecast - real| of the twin against persistence and the usual (`execute.py`). Drift:
   share of real half hours inside the twin's 50 % and 90 % predictive bands; called calibrated if they lie in
   [40, 60] % and [85, 95] %. The impact layer is the square-root law by assumption (Y 0.75, tau0 1 s), labelled
   imposed, not tested.
5. **Market making (GLFT, constants from the other days of the stock-era).** P&L per run and per traded dollar, fills,
   inventory and withdrawals for static, asm and the scenarios that are realistic on the development check (rule 3
   applied to the development runs; decided before any sealed scenario result). Descriptive only: no real market
   maker's book is observed; the twin's passive fills miss about 1.2 bp of adverse selection (development), so P&L is
   biased upward by about that much per share traded.

## Frozen files (sha256, first 16 hex; development tree /wd/users/s24124/mscl_v2_run)
```
656d75e04f0b1beb twin/assim.py            0b3dc7961ab5211a twin/score.py
1e82806fe644159d twin/scenarios.py        344142864b063b2f twin/mm.py
ae0eb3d6f31c4296 twin/execute.py          8b4bdfc5b6c0e042 twin/tasks.py
489fe388ae669462 twin/fill_blocks.py      25b1f1b1207eb63a twin/fill_cmp.py
96b665ed21d68a8a twin/forecast.py         fc53183bae454242 twin/headroom.py
97a2d865506adecc twin/fillblk.sh          3785f6f02c434a75 python/mscl_v2/twin/live.py
7abc2f83d7c2e9ad python/mscl_v2/twin/winstats.py
35071afa25a2181f twin/asm/jacobian.json   2e1229003d75e8ae twin/scenario_library.json
384d4f09ecac5158 twin/headroom_dev.json   e039342b6e714e2f bin/flow-sim-a
1135db0b8c9e1566 bin/exp5_final           c52c120f9871ff04 twin/test_tree.sh
```
The test tree (`scripts/twin/test_tree.sh`) links the sealed study's data and fits read-only and writes its own
`CODE.sha256`.

## Order of work
1. Build the tree; extract the sealed window statistics (`headroom.py extract` with TWIN_STOCKS = the 25 stocks).
2. Unit lists by the sample rules above (printed and logged before any run).
3. Twin runs (union sample) and static runs (forecast sample, `forecast.py run`, TWIN_ARMS=static).
4. Score endpoint 1; scenario runs and endpoint 3; fills and endpoint 2; execution and market making (4, 5).
5. Results appended to `reports/live_twin.md`, whatever they are.
