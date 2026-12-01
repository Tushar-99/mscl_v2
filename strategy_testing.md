# Strategy testing and pre-deployment validation

This is the deliverable for brief §6, and the simulator's primary application. It describes how an independently
developed strategy is brought into MSCL v2, evaluated, stressed and reported, and where simulation stops and live
evidence must take over. It answers the brief's question 6 together with `stress_testing.md`.

**Principle (brief §14).** The simulator is optimised to *expose* how strategies behave, not to make them look
profitable. Nothing in this workflow tunes the market to a strategy (S-04).

## 1. Workflow for an external strategy

```
1 onboard ─► 2 mechanics smoke tests ─► 3 envelope check ─► 4 baseline runs (M2, M3)
   ─► 5 stress (ST-xx) ─► 6 robustness grid ─► 7 report ─► 8 shadow / paper (E-7) ─► deployment decision
```

| Step | Content | Output |
|---|---|---|
| 1. Onboard | Implement `Strategy` (`strategy_interface.md`) or an adapter. Declare: observation level, latency profile (from the strategy's own logs if possible), fee tier, risk limits, decision clock, instruments, intended size | Strategy manifest (hashed) |
| 2. Mechanics smoke tests | Deterministic micro-scenarios: partial fills; rejects of each reason; post-only rejection after a move; cancel–fill races; halts and resumes; empty-book side; replace priority loss. The strategy must handle each without crashing, position drift or accounting breaks | Pass / fail list |
| 3. Envelope check | Does the strategy operate where the simulator is validated (`benchmark_design.md` §4)? Its order sizes relative to depth, placements, horizons and regimes are compared with the validated cells | Envelope coverage (% of the strategy's actions inside validated cells) |
| 4. Baseline runs | Confirmation days, M2 (replay + injection) and M3 (generative), seeds × parameter draws | Metrics (§4) with CIs; M3 − M2 reaction gap |
| 5. Stress | ST-01…ST-15 relevant to the strategy class | Stress table (`stress_testing.md` §5) |
| 6. Robustness | Factorial / LHS grid (§5) | Sensitivity indices, failure regions |
| 7. Report | §7 template | Report + run manifests |
| 8. Shadow / paper | E-7 (`execution_validation.md` §8) | Predictive coverage; go / no-go input |

## 2. Data discipline for strategies developed or tuned in the simulator

* Strategies may be tuned only on **calibration- and tuning-block** simulations. Confirmation days, seeds reserved for
  confirmation, and held-out parameter draws are used once, for the final report.
* The RL adapter enforces split-aware resets (`strategy_interface.md` §9).
* Comparing many strategy variants inflates apparent performance. Report the number of variants tried, and adjust
  the selection by a data-snooping-robust procedure (White's reality check [white2000reality] or a deflated Sharpe
  ratio [bailey2014deflated]) when choosing among variants.

## 3. Reference strategies (Experiment 9 and sanity checks)

| Strategy | Class | Why included |
|---|---|---|
| TWAP (marketable children) | Aggressive execution | Impact and cost benchmark [almgren2001optimal] |
| VWAP (volume curve from training days) | Execution | Seasonality interaction |
| POV (5 %, 10 % of observed trade-feed volume) | Execution | Reacts to flow; information firewall test (uses the feed, not engine counters) |
| Passive-then-aggressive (join best; reprice on moves; cross at the deadline) | Passive execution | Queue position, adverse selection, latency |
| Almgren–Chriss / Obizhaeva–Wang schedules | Execution | Classical optimal-execution benchmarks [obizhaeva2013optimal] |
| Avellaneda–Stoikov market maker with inventory skew [avellaneda2008high] | Market making | Fill realism on both sides; adverse selection; inventory risk |
| Order-book-imbalance taker (I > threshold → marketable) | Short-horizon | Signal decay with latency |
| RL execution agent (PPO, trained on calibration-block simulations) | RL | Overfitting to simulator artefacts; envelope check |

These are *probes of the simulator*, not candidate trading strategies.

## 4. Metrics

### 4.1 Execution evaluation (brief §6A)

| Metric | Definition (`mathematical_models.md` §11) |
|---|---|
| Fill probability, partial-fill probability | Per order type and placement; KM with censoring |
| Execution time | Time to first and complete fill |
| Queue position | True A(t) at entry and at fill (diagnostic only) |
| Order rejection rate | By reason code |
| Cancellation rate | Cancels / orders; too-late cancels |
| Slippage | Per child vs decision-time and arrival-time mid |
| Implementation shortfall | Executed part + opportunity cost + fees |
| Effective / realised spread | Per fill |
| Adverse selection | Markouts at 0.1 / 1 / 10 / 60 s |
| Market impact | Pathwise CRN I(t) during and after execution |
| Transaction costs | Exchange fees and rebates by liquidity flag; add-ons (commissions) separately |

### 4.2 Strategy performance (brief §6B)

| Metric | Notes |
|---|---|
| Executed quantity, completion rate | Per parent order |
| Execution quality | IS distribution (mean, median, 95th / 99th pct) |
| Average execution price vs VWAP / arrival | |
| Market impact | Per parent; decomposed into mechanical / reactive / memory (Experiment 6 switches) |
| Inventory exposure | Inventory path, max \|q\|, time beyond limits |
| Inventory risk | Variance of inventory-marked P&L; CVaR of daily P&L |
| Execution speed | Participation achieved; time to complete |
| Opportunity cost | Unexecuted quantity × adverse price move |
| Risk-adjusted performance | For market making: P&L / σ(P&L) per day, with CIs, reported **only** alongside the reaction-uncertainty range. Never as a single headline |
| P&L decomposition | Spread capture − adverse selection − fees + rebates − inventory mark |

### 4.3 Uncertainty reporting

Every metric is reported with three separate intervals:
1. **seed variability** (Monte Carlo);
2. **parameter uncertainty** (K draws);
3. **day-to-day variability** (confirmation days).

A conclusion stands only if it holds across all three (e.g. IS of A < IS of B in ≥ 90 % of draws and days).

## 5. Robustness design (brief §6D, Experiment 10)

| Factor | Levels |
|---|---|
| Instrument | Development set + held-out stocks (both tick regimes) |
| Period | Era 1, era 2 |
| Volatility regime | Regime sets at the 10 / 50 / 90 / 99th pct |
| Liquidity (depth) regime | 1 / 10 / 50 / 90th pct |
| Spread regime | 50 / 90 / 99th pct |
| Queue conditions | Entry-state strata (queue-ahead terciles) |
| Latency | `colo_fast`, `colo_typical`, `remote`, the user's profile, ×2 / ×5 tails |
| Fees | Tier variants; no-rebate counterfactual |
| Impact uncertainty | Flow-memory scale at the bootstrap 5 / 50 / 95th pct and ×2 |
| Parameter draws | K ≥ 20 |
| Seeds | ≥ 4 per grid point |

* **Sampling.** Latin-hypercube over the continuous factors, crossed with the categorical ones; ≥ 2,000 points
  (`computational_requirements.md`).
* **Analysis:**
  * variance decomposition (Sobol first-order and total indices from a regression or Gaussian-process emulator of
    the grid);
  * **failure regions**: the conditions where IS exceeds a user threshold, P&L < 0, or inventory limits are hit,
    described by a shallow classification tree with bootstrap stability;
  * **stability of conclusions**: does the ranking of strategy variants change across parameter draws?
* **Output.** "Strategy S is robust to <factors>; it fails when <conditions>. Parameter uncertainty explains <x %>
  of outcome variance." If x is large, the simulator cannot settle the question and the report says so.

## 6. Stress evaluation

See `stress_testing.md` §5. Each strategy gets a stress table (scenario × metric, difference vs normal with CI,
Grounded / Sensitivity label) and a list of observed failure modes.

## 7. Report template

```
STRATEGY REPORT  <strategy id, manifest hash>          simulator <version, commit>, benchmark <version>
Data: <venue, stocks, era, confirmation days>          Parameter set <hash>, draws K, seeds N
Latency profile: <…>  (source: user logs | assumption AS-10)       Fees: <schedule, date>
Observation level: <L1 | MBP-N | MBO>

1. Validated envelope: <% of the strategy's actions inside validated cells>; failing cells it relies on: <…>
2. Mechanics smoke tests: pass/fail list
3. Baseline results (M3, with seed / parameter / day intervals); M2 comparison (reaction gap)
4. Execution diagnostics: fills vs replay for small-order components (E-2 / E-3 status)
5. Stress table (Grounded / Sensitivity)
6. Robustness: sensitivity indices, failure regions, conclusion stability
7. Large-order cost range: [M2, M3, M3 × impact ×2]
8. E-7 status: not done | done (coverage, bias)
9. Statement (assumptions_and_limitations.md §3), and the list of open limitations relevant to this strategy
```

## 8. From simulation to deployment

| Gate | Requirement | Evidence |
|---|---|---|
| D-1 Simulation | Steps 1–7 complete; envelope coverage ≥ 80 % of actions; the edge survives the large-order cost range and the latency-profile sensitivity; conclusions stable across parameter draws | Report |
| D-2 Shadow / paper | E-7: predictive coverage 0.85–0.95 for fills, costs and markouts over ≥ 20 days; no significant bias | E-7 report |
| D-3 Small live | Live size ≤ the replay-validated small-order regime; continuous comparison with simulator predictions; kill criteria fixed in advance | Live monitoring |
| D-4 Scale-up | Re-run Experiments 6 and 9 at the new size with the user-impact adjustment (if fitted); repeat D-2 at size | Updated report |

**A profitable simulated strategy is not a viable live strategy (brief §6B).** At D-1 the simulator can *reject*
strategies: they fail mechanics, fail under grounded stress, or have edges smaller than the simulator's own
uncertainty. It can only *admit* strategies to the next gate. It never certifies them.
