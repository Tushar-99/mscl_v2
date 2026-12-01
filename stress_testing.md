# Stress testing

This is the deliverable for brief §6C. It answers the brief's question 6, **how strategies can be stress-tested before
deployment**, together with `strategy_testing.md`.

**Rule (brief §6C).** No arbitrary shock magnitudes. Every scenario takes its magnitude from one of:
* an **empirical quantile** of a measured indicator on real data (calibration block, labelled);
* a **real episode** (M4 warm start from its real state, with its regime parameter set);
* a **documented exchange mechanism** (LULD, halts).

Scenarios that can be grounded in none of these are run only as labelled **sensitivity tests**, not as "realistic
stress".

## 1. Three ways to generate stress

| Method | How | Grounding |
|---|---|---|
| **R: regime parameter sets** | Window-level (30-min) re-estimates of intensity scales, spread / depth levels, flow-memory θ and hidden share give an empirical distribution of conditions. Parameter sets at chosen quantiles (e.g. 90th, 99th percentile of realised volatility) are simulated (`calibration_methodology.md` §9) | Empirical quantiles of real windows |
| **E: episode warm starts** | M4 from the real book at the start of real stress windows (D-S design), run under the matching regime set | Real episodes |
| **I: injected events** | Background events of empirical extreme size: a sweep, a cancel burst, an add burst, a background metaorder. Injected into M3 / M4 as ordinary background orders, never as price moves | Empirical extreme quantiles of event sizes |

## 2. Stress indicators (computed on real data, every window)

| Indicator | Definition | Used by |
|---|---|---|
| RV_1s, RV_1m | Realised volatility of mid returns over 1-s / 1-min grids in trailing 5-min windows | ST-01, ST-10 |
| Depth_5 | Displayed depth within 5 ticks of the best, min of the sides | ST-02, ST-06 |
| Spread_mean | Mean spread in ticks over 1 min | ST-03 |
| SV_run | Signed marketable volume in 1- and 5-min windows (and run lengths of same-sign marketable orders) | ST-04 |
| Depl_rate | Best-queue depletion rate (shares/s removed from the best by executions and cancels) | ST-05 |
| WD_1s | Fraction of Depth_5 removed within 1 s by cancels | ST-06, ST-08 |
| Sweep_levels | Levels consumed by a single aggressor | ST-07 |
| Cancel_burst | Cancels on one side in 100 ms | ST-08 |
| Add_burst | Adds on one side in 100 ms | ST-09 |
| Jump_1s | \|1-s mid change\| in spreads | ST-10 |
| Msg_rate | Venue message rate per 100 ms | ST-12 |
| β·D | OFI impact coefficient × depth per window (M-PR-04) | ST-13 |
| Markout_passive | Mean 10-s markout of real passive executions per window | ST-14 |

## 3. Scenario catalogue

| ID | Scenario (brief §6C) | Method | Magnitude source | Validation (EXP-8) | Label |
|---|---|---|---|---|---|
| ST-01 | High volatility | R (RV_1m at the 90th / 99th pct) + E (real windows above that pct) | Empirical quantiles | R2R vs real high-RV windows on M-PR-01/03, M-BS-01/02 | Grounded |
| ST-02 | Low liquidity | R (Depth_5 at the 10th / 1st pct) + E | Empirical | R2R on M-BS-02/03, M-LQ-01 | Grounded |
| ST-03 | Spread widening | R (Spread_mean at the 90th / 99th pct) + E | Empirical | R2R on M-BS-01, M-CD-02 | Grounded |
| ST-04 | Sudden order-flow imbalance | I: a background L-B metaorder whose signed volume and duration equal the 99th pct of SV_run; + E (real windows) | Empirical | Mid and depth paths vs real top-1 % SV_run windows | Grounded |
| ST-05 | Rapid queue depletion | E (real windows in the top 1 % of Depl_rate) + R | Empirical | Queue paths, fill curves (M-EX-01) in those windows vs replay | Grounded |
| ST-06 | Liquidity withdrawal | E (real windows in the top 0.1–1 % of WD_1s) + L-C withdrawal rule with thresholds set to reproduce those episodes | Empirical episodes; L-C parameters by simulated moments | Withdrawal size and recovery vs real (M-LQ-01/02) | Grounded if matched; else Sensitivity |
| ST-07 | Large market-order arrivals | I: aggressors with Sweep_levels at the 99.9th pct and the maximum observed in the calibration block, at random times in normal and thin states | Empirical extremes | Post-sweep event study vs real top sweeps (M-LQ-03) | Grounded |
| ST-08 | Correlated cancellations | I: a cancel burst equal to the 99.9th pct of Cancel_burst, across levels; or R with the cancel kernel at the upper bootstrap quantile | Empirical | Depth paths after real bursts | Grounded |
| ST-09 | Sudden liquidity replenishment | I: an add burst at the 99.9th pct of Add_burst | Empirical | Spread and depth paths after real add bursts | Grounded |
| ST-10 | Price jumps | E (real windows with Jump_1s in the top 0.1 %; LULD limit states in the data). *Exogenous news jumps* only with DR-22 (reference-price shift equal to observed jump sizes), labelled | Real episodes; observed jump distribution | Paths vs real jump windows | Grounded (E); Sensitivity (DR-22) |
| ST-11 | Latency deterioration | Latency profile with median and tail scaled by factors from the **user's own logs** (e.g. their 99.9th pct day); otherwise ×2 / ×5 / ×10 | User logs, else sensitivity | Strategy metrics vs latency (EXP-10) | Grounded only with logs |
| ST-12 | Delayed acks and execution congestion | Load-dependent latency (eq. 14) driven by the simulated message rate; congestion term sized so that latency at the 99.9th pct of Msg_rate equals the user-observed (or assumed) peak latency | Msg_rate from data; latency peak from logs or assumption | Race and reject rates (M-EX-09) | Grounded only with logs |
| ST-13 | Market-impact amplification | R (β·D at the 90th / 99th pct windows) + flow-memory θ at its upper bootstrap quantile | Empirical windows + calibration uncertainty | Response functions in those windows (M-PR-07) | Grounded |
| ST-14 | Adverse-selection conditions | R from windows in the bottom decile of Markout_passive (toxic periods) | Empirical | Markouts of hypothetical passive orders in those windows vs replay (M-EX-05) | Grounded |
| ST-15 | Halts, LULD pauses, circuit breakers | Engine session machine: real halt episodes in the data (E); LULD limit states reached endogenously in high-RV regimes; MWCB as a session interruption | Exchange mechanism [luld2012plan] | Session-state timeline vs real; strategy handling (orders rejected, cancels accepted) | Grounded (mechanics) |

**Combined scenarios** (e.g. ST-01 + ST-02 + ST-11) use the joint empirical distribution of the indicators, i.e.
windows that are extreme in both. Independent quantiles are never multiplied: they can create combinations that
never occur.

## 4. Scenario-specific statistics (EXP-8)

For each grounded scenario, the matched real episodes give reference paths over −1 … +10 min of:
* mid and spread;
* depth within 1 / 5 / 10 ticks;
* event rates by type;
* fill probability of hypothetical small orders (replay);
* markouts.

The simulated scenario passes if its paths lie within the R2R bands built from pairs of real episodes of the same
type. Scenarios whose simulated paths fail are relabelled "sensitivity", and the failing statistics are reported.

## 5. Strategy evaluation under stress

For every strategy and scenario (`strategy_testing.md` §6), report:
* the strategy's metrics conditional on the scenario versus the normal regime (difference with CI);
* specific failure modes:
  * inventory limit breaches;
  * fill-rate collapse;
  * IS tail (99th pct);
  * markout deterioration;
  * reject and race rates;
  * behaviour across halts.

The scenario's label (Grounded / Sensitivity) is printed with each result.

## 6. What is not covered

* **Events beyond the calibration data's extremes** (out-of-sample tails). The catalogue reaches only the observed
  extremes; deeper tails are an explicit limitation (GAP-5).
* **Multi-venue contagion and cross-asset shocks** (scope).
* **Exchange outages, erroneous-trade busts, broker failures** (infrastructure, GAP-7).
* **Named market-wide episodes not in the data on hand.** The 23 Nasdaq sample days contain few stress days
  (`mscl_lob` docs/02 §2.3). Acquiring named episode days, e.g. high-volatility macro days, is part of the data plan
  (`dataset_comparison.md` §4).
