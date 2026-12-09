# Stage 8, increment 4: reference strategies, smoke scenarios, execution metrics

Status: committed together with increments 3 and 5 (one commit).

## 1. Summary

| Item | What | Result |
|---|---|---|
| Reference strategies | `mscl_v2.strategies`: TWAP, VWAP, POV, passive-then-aggressive, Almgren–Chriss schedule, Avellaneda–Stoikov market maker, imbalance taker (`strategy_testing.md` §3) | Each uses only its `Context`. Every decision is recorded with local time and local mid |
| Smoke scenarios | `mscl_v2.smoke`: partial fills, halt and resume, price-band rejects, one side empty, fast market with remote latency, binding risk limits (§1 step 2) | **42 of 42 pass**: 7 strategies × 6 scenarios, with the account audit, position = fills, order quantities, nothing stuck pending, and no over-execution or inventory limit |
| End to end | `mscl_v2.reference.run_one` / CLI: each strategy in M2 (replay) and M3 (closed loop with the Stage 7 agents) on INTC 30 Dec 2019 | All 14 runs complete; account audit passes; 0.3–2.6 s per 30-minute run |
| Execution metrics | `mscl_v2.execution` (§4.1): IS (execution, opportunity, fees), VWAP slippage, child slippage, effective and realised spread, markouts at 0.1 / 1 / 10 / 60 s, reject and cancel rates, Kaplan–Meier fill probability of resting orders; market-making decomposition | Checked by hand on synthetic fills (RS-1…RS-6) |
| Evaluation mid | `Simulation(record_bbo=True)`: the publisher's BBO after every batch and every print, at engine time; `bbo_series()`, `trade_series()` | Never crossed or locked; prints consistent with the prior BBO (RS-7) |
| Run record | `execution.accounting_series` (position, cash, marked P&L on a 1 s grid) → Arrow IPC `accounting_<owner>.arrow` beside the event log | Ends at the market-making P&L (RS-5) |
| Firewall | PF-6: a strategy holding its `Simulation` cannot read any run state while the run is in progress | Every accessor raises (the binding holds the simulation mutably during `run_until`) |

## 2. Reference strategies (`python/mscl_v2/strategies.py`)

These are probes of the simulator, not candidate strategies. The parameters are fixed in the code and are not tuned.

| Strategy | Rule | Orders (tags) |
|---|---|---|
| `TWAP(side, qty, start, end, n=…)` | n equal slices; each slice takes the shortfall against the linear schedule | Marketable IOC, at most 2 ticks through the opposite best (`child`); the remainder at `end` (`deadline`) |
| `VWAP(…, curve)` | As TWAP, with the schedule from a cumulative volume curve (`reference.volume_curve`, from training days). Without a curve it falls back to uniform, which is the same as TWAP | as TWAP |
| `POV(…, rho=0.05, check_s=1)` | Every second, takes the shortfall against ρ/(1−ρ) × the volume others printed since the start (trade feed, own fills subtracted) | `child`, `deadline` |
| `PassiveThenAggressive(…, check_s=0.25)` | Rests at the same-side best and is repriced (replace) when the best moves; crosses the remainder at `end` | `passive`, `cross` |
| `AlmgrenChriss(…, kappa_T=2)` | Holdings x(t) = Q sinh(κ(T−t)) / sinh(κT) on n slices | `child`, `deadline` |
| `AvellanedaStoikov(start, end, gamma=0.1, k=1.5, tau_s=60, q_max=5, requote_s=0.5)` | Reservation price r = s − qγσ²τ and half-spread δ = γσ²τ/2 + ln(1+γ/k)/γ in ticks, rolling horizon τ, σ from the strategy's own mid samples; post-only quotes; flattens at `end` | `quote`, `flatten` |
| `ImbalanceTaker(start, end, theta=0.6, hold_s=5, cooldown_s=2)` | Takes one lot when the L1 imbalance exceeds θ; exits after `hold_s` | `entry`, `exit` |

## 3. Smoke scenarios (`python/mscl_v2/smoke.py`)

Each scenario is a scripted book plus Poisson noise, and every reference strategy runs on it (MBO, `colo_typical`,
or `remote` in the fast market).

| Scenario | Condition met | Example outcomes |
|---|---|---|
| `partial_fills` | Thin levels: children fill partly | IOC remainders expire |
| `halt_resume` | Trading halt for 5 s mid-window | `rejected:Session` during the halt; work resumes after |
| `band_rejects` | A LULD band just beyond the opposite best | `rejected:PriceBand` for children priced 2 ticks through |
| `empty_side` | The ask side empties for a while | No child without a quote (`no_quote` decision) |
| `fast_market` | Bursts of quote changes; remote latency | AS: `PostOnlyWouldTake`, `TooLate` cancels, message-rate risk rejects |
| `tight_risk` | Order size 150, 3 orders/s, position 300, collar 2 % | `risk_rejected:max_order_qty`, `message_rate` |

Checks after every run: `audit_account` (T-18 identity), position = signed fills, 0 ≤ leaves ≤ qty and
filled + leaves ≤ qty, no order pending for more than 1 s at the end, no execution beyond the parent (execution
strategies) or inventory within the limit (others). The first version of `tight_risk` (order size 60) blocked every
child of the execution strategies, which tested only the rejection path. The limit is now 150, so some children pass
and others are blocked.

## 4. End-to-end runs (INTC, 30 Dec 2019, 10:00–10:30, buy 20 000; seed 1)

M3 is the m3qdrx background (LOO parameters of the day) plus labc agents at the prior's centre (`abm_calib.X0`; the
fitted agents of Stage 7 are on n65, and increment 6 uses those). The record is `runs/stage8_inc4/ref_INTC.json`.

| Strategy | Mode | Executed | IS (bp) | VWAP slip. (bp) | Eff. spread (bp) | Markout 10 s (bp) |
|---|---|---|---|---|---|---|
| TWAP | M2 | 20 000 | −0.90 | 3.44 | 1.56 | −2.71 |
| TWAP | M3 | 20 000 | −5.58 | 1.06 | 1.42 | −0.46 |
| POV | M2 | 16 668 | −0.03 | 2.37 | 1.49 | −0.53 |
| POV | M3 | 20 000 | 0.56 | 2.72 | 1.74 | −0.24 |
| Passive → aggressive | M2 | 20 000 | 2.39 | 6.75 | −1.65 | −5.90 |
| Passive → aggressive | M3 | 20 000 | 8.48 | −11.53 | −1.70 | 1.03 |
| Almgren–Chriss | M2 | 20 000 | −0.47 | 3.87 | 1.09 | −3.05 |
| Almgren–Chriss | M3 | 20 000 | 8.35 | −3.19 | 1.61 | −0.73 |

| Strategy | Mode | Fills | P&L ($) | Spread capture ($) | Adverse selection ($) | Max inventory |
|---|---|---|---|---|---|---|
| Avellaneda–Stoikov | M2 | 73 | 3.58 | 10.03 | −8.75 | 400 |
| Avellaneda–Stoikov | M3 | 10 | −26.33 | 3.17 | −2.50 | 300 |
| Imbalance taker | M2 | 340 | −69.70 | −142.60 | 62.24 | 100 |
| Imbalance taker | M3 | 309 | −79.00 | −105.50 | 23.00 | 100 |

These runs only show that the pipeline works end to end. They are one day and one seed, so they say nothing about
cost levels. VWAP equals TWAP here because no training-day curve was given, and the same day's curve would be
lookahead. Execution validation is EXP-5 (increment 6).

## 5. Metric definitions (`python/mscl_v2/execution.py`)

All prices are in price units (1e-4 $). The mid m_t is the publisher's at engine time, never the strategy's delayed
view, and it is undefined while a side is empty. ε = +1 for a buy and −1 for a sell.

* IS = ε(P̄ − m₀)/m₀ · X/Q + ε(m_T − m₀)/m₀ · (Q − X)/Q + fees/(m₀Q), in bp. m₀ is the mid at the parent's
  decision time and m_T the mid at its end.
* VWAP slippage = ε(P̄ − VWAP_mkt)/VWAP_mkt. VWAP_mkt is taken over prints in [t₀, T] with the strategy's own fills
  removed once.
* Effective spread 2ε(P − m_t)/m_t; realised spread 2ε(P − m_{t+h})/m_t; markout ε(m_{t+h} − P)/m_t.
  Each is a quantity-weighted mean, also given by liquidity flag.
* Fill probability (resting orders, tag `passive` or `quote`). A replacement chain counts as one order, timed from
  its first sending to its first fill. Chains with no fill are censored at the end of the window, so this is a lower
  bound for cancelled chains, whose cancel times are not in the order record. The estimator is Kaplan–Meier.
* Market making: P&L = cash + q_T m_T − fees = spread capture Σε(m_t − P)q + adverse selection
  Σε(m_{t+h} − m_t)q + inventory mark.

## 6. Tests

`python/tests/test_reference.py`:

| Test | Checks |
|---|---|
| RS-1 | The mid is a right-continuous step function and is NaN while a side is empty |
| RS-2 | IS by hand: executed part, opportunity cost, fee part; VWAP excludes own fills; the sell sign |
| RS-3 | Effective and realised spread and markouts by hand |
| RS-4 | Kaplan–Meier equals the empirical CDF without censoring, and a hand case with censoring and ties |
| RS-5 | The market-making decomposition adds up; the accounting series ends at the same P&L |
| RS-6 | Reject rate by reason; replacement chains; censoring; Arrow write |
| RS-7 | BBO series never crossed; the first print of each batch is inside the prior BBO and sweeps are monotone; off by default (raises) |
| RS-8 | 42 smoke runs pass, and the adverse conditions actually occur (band, session, risk rejects) |
| RS-9 (×14) | Each strategy in M2 and M3 (labc agents), INTC 10:00–10:03: account audit, no kill, executed ≤ Q, completion > ½ (except POV), final position = executed, MM inventory bound |

`python/tests/test_firewall.py` PF-6: the `Simulation` cannot be read from inside a callback.
`python/tests/test_bindings.py` P-10: the surface gains `bbo_series` and `trade_series`.

| Suite | Result |
|---|---|
| `cargo test --release --workspace` | all pass (0 failed) |
| `cargo clippy --release --workspace --all-targets -- -D warnings` | clean |
| `pytest python/tests` | 91 passed (increment 3: 68) |

## 7. Next

Increment 5: Gymnasium adapter with split-aware resets.
