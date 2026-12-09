# Stage 8, increment 1: strategy accounts, order state and risk checks

Status: work in the main tree, not committed. It builds on increment 10 of Stage 7 (78fb12b), which closed G7.

## 1. Summary

| Item | What | Result |
|---|---|---|
| Accounts in the kernel (§2) | `mscl_kernel::account::Account`, one per strategy, updated from the strategy's own actions (at decision time) and its delivered reports (at delivery time, before its callback) | Rust and Python strategies get the same accounting. Nothing reads the engine |
| Accounting (§2) | Position, cash, fees by liquidity flag, FIFO-realised P&L, open lots; exact integers in thousandths of a price unit | **T-18 passes**: the identity holds exactly, and booked fills equal engine fills |
| Order state (§2) | pending_new, live, filled, cancelled, rejected, expired, replaced, risk_rejected; cancel / replace pending flags; links between replaced and replacement orders | A-2 covers ack, partial fill, a fill racing a cancel, replace, a refused replace, reject and IOC expiry |
| Risk checks (§3) | Max order size, worst-case position, price collar, orders per second, open orders, drawdown kill switch | A blocked action is never sent; a `RiskReject` report arrives locally with no latency. Cancels are never blocked |
| Python (§4) | `ctx.position`, `ctx.orders`, `ctx.order(cl)`, `ctx.risk`, `submit(tag=…)`; `add_strategy(fees=…, risk=…)`; `Simulation.account / fills / orders / audit_account` | PA-1…PA-5 pass; fees and limits are recorded in `config()` |
| Passivity | Fees and accounts without limits must not change a run | Event-log hash identical with and without accounts (A-5, PA-5) |

## 2. Accounts

* **Where.** `crates/mscl-kernel/src/account.rs`. The kernel holds an `Rc<RefCell<Account>>` per strategy.
  * `flush` books each action after its risk check.
  * `on_delivery` books each report just before the strategy's `on_report`. The account a callback reads therefore
    includes the report being delivered.
* **What the strategy knows.**
  * Orders are in the acknowledged state, so they may be stale. A cancel sets `cancel_pending`; the order stays
    live until the cancel ack.
  * A fill is booked at its delivery time `t`. The engine time is kept as `engine_ts`.
* **Units and exactness.**
  * Cash, fees and realised P&L are `i128` in thousandths of a price unit (1e-7 $ for `nasdaq_equity`). A schedule
    such as $0.00295 per share is therefore exact.
  * The Python views convert to price units as floats.
* **Fees.**
  * `FeeSchedule {take_fee, make_rebate, hidden_make_rebate, source}`.
  * No numbers are shipped (`lob_mechanics.md` §2). Non-zero fees without a `source` are refused.
  * The default is zero, recorded as `source: none`.
* **FIFO lots.** A fill first closes opposite-sign lots (realised P&L), then opens a lot with the rest. A position
  can flip within one fill.

## 3. Risk checks (`strategy_interface.md` §7)

| Rule | Blocks | Detail |
|---|---|---|
| `max_order_qty` | New order or replacement larger than the limit | |
| `max_position` | Worst-case position (position + open same-side quantity + the new order) beyond the limit | A replace counts instead of the order it replaces |
| `price_collar` | Limit price more than `collar_bps` from the local mid | Market orders are not collared |
| `no_reference_price` | Any limit order while the collar is on and there is no local mid | |
| `message_rate` | More than `max_orders_per_s` new orders and replacements in the last second of local time | Only sent orders count |
| `max_open_orders` | More open orders (pending or live) than the limit, the new one included | |
| `kill_switch` | Every new order and replacement once equity at the local mid has fallen `max_drawdown` below its running peak | Stays engaged for the rest of the run; equity is evaluated at each new order and replacement |

* **Order of checks.** Kill switch, size, collar, position, open orders, then rate. The first failing rule is reported.
* **What a block does.**
  * Nothing is sent, and no latency is drawn.
  * The strategy receives `RiskReject {cl, rule}` at its decision time.
  * The order appears with status `risk_rejected`, and the event is kept in `risk_events`.
* **Never blocked:** cancels, modify-downs and mass cancels.
* **Defaults.** Limits are off unless given, and `config()` records them either way. §7 asks for limits to be on
  outside unit tests. The reference-strategy runner of increment 4 will set them.

## 4. Python API

* **`Context`:**
  * `position`: a `Position` snapshot (qty, cash, fees, realised, bought, sold, n_fills, lots; `mtm(mark)`,
    `unrealised(mark)`).
  * `orders`: the open `Order`s.
  * `order(cl)`: any order by client id.
  * `risk`: limits, the kill-switch flag and the number of blocked actions.
  * `submit(..., tag=None)`: replacements inherit the tag.
* **`Simulation`:**
  * `add_strategy(..., fees=None, risk=None)`.
  * `account(owner)`: summary.
  * `fills(owner)`: every booked fill.
  * `orders(owner)`: every order, with tags.
  * `audit_account(owner)`: T-18, raising AssertionError on failure.
* **`ExecReport.kind`** gains `"risk_reject"`, with `reason` = the rule name.
* **Run record.** `mscl-io` writes `RiskReject` to the Arrow report table like any report (`kind`, `reason`) and reads
  it back. No test exercises this path yet; increment 4 (run record) will.

## 5. Tests

| Test | Checks |
|---|---|
| A-1 | FIFO P&L and fees on a hand-computed sequence with a position flip; C + q·P = realised − fees + unrealised at several marks |
| A-2 | Order states: ack, partial fill, a fill racing a cancel, cancel ack, replace, a replace refused because the order filled (the replacement is never created), reject, IOC expiry |
| A-3 | Each risk rule at its boundary; cancels and mass cancels pass; a replace counts instead of its original; the kill switch stays engaged |
| A-4 | Kernel path: the blocked order never reaches the engine; its `RiskReject` arrives at the decision time; a strategy's callback sees the updated position |
| **T-18** | Four ChaosAgents with different subscriptions and latencies trade for 60 s against Poisson noise, with fees. The identity holds exactly. Every booked fill matches an engine fill of the agent. Every engine fill older than 1 s is booked. Fees follow the schedule |
| A-5 | Event-log hash identical with and without accounts (2 seeds) |
| PA-1 | Python: position equals the sum of fills in every callback; identity; fees and cash recomputed from `fills()` |
| PA-2 | Order statuses and tags; filled + leaves ≤ qty |
| PA-3 | Risk rejects from Python: size, rate and collar, delivered at the decision time; recorded in `config()` |
| PA-4 | Collar alone; validation of fee and risk arguments |
| PA-5 | Run hash identical with and without fees |

* Rust: 108 passed, 2 ignored (`cargo test --release`), up from 102. Python: 53 passed, up from 48. Clippy clean.
* P-10 (the API-surface guard) was updated for the new public names.

## 6. Next (increment 2)

Information firewall:
* the T-19 perturbation audit (actions identical when engine-only information is perturbed);
* leak canaries (planted hidden sizes must never appear in strategy logs);
* T-16 equivalence of strategy and background orders through the Python path.
