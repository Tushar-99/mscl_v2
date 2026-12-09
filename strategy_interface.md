# Strategy interaction interface

This is the deliverable for brief §5F and the requirements I-01…I-07 and X-05.

**Design goals:**
* Any strategy can be brought in without changing the engine.
* A strategy sees exactly what a real participant would see, after latency (DR-06).
* Every action and outcome is recorded for evaluation.

## 1. Interaction model

* **Event-driven.** A strategy is an object that receives messages and timer callbacks and returns actions.
* **Timing.** The kernel delivers each message at the strategy's local receive time (engine time + feed or ack
  latency). The strategy's actions are stamped with its local decision time plus a configurable computation delay.
  They reach the engine after entry latency.
* **One execution path.** Strategies written in Python run in-process through PyO3 bindings. Performance-critical
  strategies can implement the same trait in Rust.

```
            ┌──────────── strategy process (user code) ────────────┐
md msgs ───►│ on_market_data(msg)        on_trade(msg)             │
exec rpts ─►│ on_execution_report(rpt)   on_timer(t)               │──► actions: submit / cancel / replace /
session ───►│ on_session(state)          on_start(ctx), on_end()   │           modify_qty_down / mass_cancel /
            └──────────────────────────────────────────────────────┘           set_timer
```

## 2. Python API (sketch)

```python
class Strategy(Protocol):
    def on_start(self, ctx: Context) -> None: ...            # instrument, profile summary, subscriptions, RNG
    def on_market_data(self, msg: MarketData) -> None: ...  # MBO / MBP / L1 message per subscription
    def on_trade(self, msg: TradePrint) -> None: ...         # public trade prints (incl. hidden executions)
    def on_execution_report(self, rpt: ExecReport) -> None: ...
    def on_timer(self, t_ns: int, tag: str) -> None: ...
    def on_session(self, state: SessionState) -> None: ...
    def on_end(self) -> None: ...

class Context:
    now_ns: int                                   # local clock (engine time of the last delivered message + delay)
    book: LocalBookView                           # reconstructed ONLY from delivered md messages
    orders: OpenOrders                            # own orders as known from execution reports (may be stale)
    position: Position                            # inventory, cash, fees, realised / unrealised P&L
    rng: numpy.random.Generator                   # strategy's own stream (DR-16)
    def submit(self, side, qty, price=None, tif="DAY", type="LIMIT",
               post_only=False, display_qty=None, hidden=False, tag=None) -> ClientOrderId: ...
    def cancel(self, cl_ord_id) -> None: ...
    def replace(self, cl_ord_id, new_price, new_qty) -> None: ...
    def modify_qty_down(self, cl_ord_id, new_qty) -> None: ...
    def mass_cancel(self, side=None) -> None: ...
    def set_timer(self, delay_ns: int, tag: str) -> None: ...
    def log(self, **fields) -> None: ...          # strategy-side diagnostics into the run record
```

* `LocalBookView` exposes the subscribed level of detail: `best()`, `levels(n)` and `orders_at(price)` (MBO only;
  anonymous IDs in queue order, as published). It is updated only by delivered messages, so it lags the true book by
  the feed latency.
  * "Queue order" is the order in which orders appeared on the feed. It is the strategy's *estimate* of priority:
    ELO class and hidden orders are invisible on the feed, as they are to a real participant.
  * Implemented as `mscl_md::LocalBook`. Kernel test K-6 checks after every delivered packet that it equals the
    publisher's book after the same feed batch.
* `OpenOrders` reflects acknowledged state. Between submit and ack an order is `PENDING_NEW`; after a cancel request
  it is `PENDING_CANCEL`. Fills can arrive in any of these states (races, §5).

## 3. Observation levels (I-02)

| Level | Messages delivered | Typical use |
|---|---|---|
| `L1` | BBO changes (price, displayed size), trade prints | Execution algos, simple market making |
| `MBP-N` | Level updates for the top N price levels per side, trades | Depth-aware strategies, imbalance signals |
| `MBO` | Order-level add / execute / cancel / delete / replace with anonymous IDs, hidden-trade prints | Queue-position-aware strategies |
| `snapshot(Δ)` | Periodic MBP-N snapshot every Δ (e.g. 100 ms) instead of incremental updates | Slower strategies, RL with fixed decision clocks |

The level is a run parameter and is recorded in the run record, so the same strategy can be tested under different
data subscriptions.

## 4. Information firewall (I-03, SC-7)

**What a strategy can never obtain:**
* engine internals: the true current book before feed latency, the event queue, RNG state;
* hidden resting orders and their quantities. Hidden *executions* are visible as trade prints only;
* owner identities of other orders, or which orders belong to background layers;
* future events, including the planned lifetimes of background orders (C2);
* the true queue position of its own orders (it can only estimate it from MBO messages, as in reality);
* calibrated parameters of the background model, unless the experiment explicitly grants them and labels the run
  "oracle-informed".

**How it is enforced and tested:**
* The strategy process holds only the `Context` handle. The Rust core exposes no other object through the bindings.
* **T-19.** For every run, the strategy's `LocalBookView` at each callback equals a reconstruction from the messages
  delivered up to that time. A randomised audit replays the delivered stream and checks that no callback depended on
  undelivered data: the strategy RNG is seeded independently, and the actions must be identical when engine-only
  information is perturbed.
* **Leak canaries.** Hidden orders with distinctive sizes are planted in test runs. Any appearance of those sizes in
  strategy logs fails the test.

**Implemented (Stage 8 increment 2, 9 Dec 2026; `reports/stage8_increment2.md`).**
* *Perturbation audit* (`crates/mscl-kernel/tests/firewall.rs`, `python/tests/test_firewall.py`): probed strategies
  (Rust and Python; MBO, MBP-5 and L1; three latency profiles) record every input with its local time and feed
  sequence. Each run is repeated with engine-only information perturbed, and the inputs and actions are compared:
  * hidden canary orders and a participant that only listens: identical;
  * another participant whose hidden orders take engine order ids: identical up to a renaming of order ids, and the
    renaming does not encode the number of hidden orders.
* *Canaries* sit beyond a price band behind a displayed order that can never trade (`firewall.rs`, `setting()`), so
  by construction they never trade nor become the best price. Background models read the true book (AS-05); a
  canary that became the best price would legitimately change the visible flow.
* *Future information*: orders injected from t* on change nothing a strategy receives or does before t*.
* Two leaks were found and fixed: the report sequence number was the engine's global event counter, and order ids came
  from one counter shared by all participants, hidden orders included (§5, Identifiers).

## 5. Execution reports and races (X-03, X-05)

| Report | Fields |
|---|---|
| `Ack` | cl_ord_id, order_id, engine_ts, seq |
| `Reject` | cl_ord_id, reason (`matching_engine_specification.md` §3.2) |
| `Fill` | order_id, trade_id, price, qty, leaves_qty, liquidity {ADD, REMOVE, HIDDEN_ADD}, fee, engine_ts |
| `CancelAck` | order_id, cancelled_qty |
| `CancelReject` | cl_ord_id, reason {TOO_LATE, UNKNOWN, INVALID_QTY}; for a refused replace, also the replacement's cl_ord_id (it was never created; like FIX `CxlRejResponseTo`) |
| `ReplaceAck` | old_id, new_id (new priority) |
| `Expired` | order_id, leaves_qty (IOC / FOK / market remainder) |

**Identifiers (implemented, Stage 6 increment 2).**
* A strategy names its orders with client order ids (`cl_ord_id`), allocated by `Context`.
* The kernel assigns the engine order id when the message reaches the engine, from one counter shared by all
  participants, hidden orders included.
* **Public ids (Stage 8 increment 2).** Everything a strategy receives carries the *public* id: the MBO feed, Glimpse
  snapshots and execution reports. The public id is a keyed pseudo-random permutation of the engine id
  (`mscl_md::PublicIds`; key from RNG stream `ORDER_IDS`). It is unique and fixed for the life of an order. The
  differences between engine ids would count the orders the strategy never saw; public ids carry no such count.
  A real venue numbers orders across thousands of symbols, so the gaps in one symbol's ids carry little
  information. Queue order is the feed arrival order, not the id.
* The `Ack` reports the public id. It is the id that appears on the MBO feed, so a strategy can find its own orders
  there, and the ids of other orders reveal nothing about their owners.
* The run record's `events` table keeps engine ids; `reports` holds what the strategy received (public ids).
  `Simulation.public_order_id` / `engine_order_id` convert (analysis only).
* `ExecReport.seq` counts the reports of the strategy's own order-entry session (1, 2, …; 0 for local risk
  rejects). Until increment 2 it was the engine's global event sequence, which counted hidden events between two
  reports.
* A replace creates a new exchange id (new priority).
* `PENDING` as a cancel-reject reason is not used. Order entry is a FIFO session, so a cancel always reaches the
  engine after the order it cancels (`queue_dynamics_and_execution.md` §5.5).

Race outcomes the strategy must handle:
* a fill after it sent a cancel;
* `CancelReject{TOO_LATE}`;
* a replace rejected because the order filled;
* a post-only rejected because the market moved during entry latency.

## 6. Accounting (I-05)

Per strategy, from fills only:

| Quantity | Definition |
|---|---|
| Position q_t | Σ signed fill quantities |
| Cash C_t | −Σ signed (price × qty) − Σ fees + Σ rebates |
| Fees | From the profile fee schedule by liquidity flag and tier |
| Mark-to-market P&L | C_t + q_t × m_t (mid); also marked to the micro-price and to the next trade |
| Realised / unrealised | FIFO lot matching of fills |
| Execution benchmark fields | Decision price, arrival mid, interval VWAP, close (if simulated) |

Identity checked by T-18: C_t + q_t·P_ref is consistent with every fill and fee.

## 7. Risk checks (I-06)

These are strategy-side, before entry latency. They are configurable and **off by default only in unit tests**:
* max order size;
* max position;
* price collar versus the local mid;
* message-rate limit (orders / s);
* max open orders;
* kill switch on drawdown.

Violations are logged and the action is blocked. They are not silently clipped.

## 8. Strategy types supported without engine changes (I-04)

| Strategy class | How it uses the API |
|---|---|
| Market making | Two-sided limit orders; replace on fills / quote changes; MBO for queue estimates; inventory from `Position` |
| Passive execution | Limit at the best or inside; cancel / replace to chase; deadline → marketable |
| Aggressive execution, order splitting, TWAP / VWAP / POV | Timers + marketable orders; volume from trade prints (not from engine counters, unlike `mscl_lob` `execution.py:94`) |
| Liquidity seeking | MBP-N depth; IOC sweeps |
| Order-book-imbalance signals | L1 / MBP features from `LocalBookView` |
| Reinforcement learning | Gymnasium adapter (§9) |
| Custom / production code | Adapter that maps the strategy's own order-entry calls onto `Context`; an OUCH-like message adapter is a COULD item |

## 9. Gymnasium adapter for RL

* **Shape.** `MSCLEnv(gymnasium.Env)` wraps one simulation run. A step advances the kernel to the next decision time
  (fixed clock, e.g. every 1 s, or event-triggered).
* **Observation.** A user-defined feature map of `Context`. **Reward.** User-defined; standard choices are provided
  (IS, markout-adjusted P&L).
* **Action.** Mapped to `Context` actions.
* **Resets.** A reset samples (stock, day, start time, parameter draw, seed) from a split declared at construction
  (train / tune / test). Test-split resets are refused while training (C-01).
* **Vectorisation.** Many independent environment processes (CPU) rather than a batched GPU book (DR-15).

## 10. Multiple strategies (I-07)

* Several strategies can run in one simulation, each with its own latency profile, fees, observation level and RNG
  stream.
* Used to study crowding (two copies of the same strategy) and interaction with a reference market maker. The
  default for evaluations is a single strategy.

## 11. Run record (per strategy)

* The run record holds: all actions (with local and engine timestamps), all delivered messages (optionally sampled),
  all execution reports, the accounting time series, and diagnostics (true queue positions, counterfactual pairs).
* It is stored as Arrow / Parquet with the run manifest (`reproducibility_protocol.md`).

## 12. Implementation status (Stage 6 increment 3, 1 Dec 2026)

The Python bindings (`mscl_v2._core`, `crates/mscl-py`) implement §1–§5 except the Stage 8 items.
Report: `reports/stage6_increment3.md`.

**Differences from the §2 sketch:**

| Sketch | Implemented |
|---|---|
| `Context.orders`, `Context.position`, accounting (§6), risk checks (§7) | **Stage 8 increment 1** (`mscl_kernel::account`, `reports/stage8_increment1.md`): `ctx.position` (`Position`), `ctx.orders` (open `Order`s), `ctx.order(cl)`, `ctx.risk`; fees and limits are arguments of `add_strategy`. Blocked actions come back as `ExecReport(kind="risk_reject", reason=<rule>)`, locally and with no latency. The kill switch blocks new orders and replacements, never cancels |
| `submit(..., tag=None)` | Implemented (Stage 8 increment 1); replacements inherit the tag. `ctx.log(**fields)` records strategy diagnostics. `submit` also takes `stp=True` (self-trade prevention against the strategy's own orders) |
| `on_session(state: SessionState)` | `state` is a string: `"closed"`, `"continuous"` or `"halted"` |
| `LocalBookView` | `BookView`: `best`, `levels`, `orders_at` (MBO), `mid`, `session`, `last_trade`, `feed_seq`, `subscription` |
| Batched delivery option | `add_strategy(..., batch=True)`: each packet goes to `on_packet(msgs)` after the whole packet is applied to the view |
| Background from Python | **Stage 8 increment 3:** `Simulation.add_flow_background` (M0–M3), `add_background_agents` (L-B, L-C; before any strategy), `mscl_v2.scenario.closed_loop` (warm start from a real day, as `flow-sim`) and `scenario.replay` (M2) (`reports/stage8_increment3.md`) |
| Reference strategies, metrics, run record (§11) | **Stage 8 increment 4:** `mscl_v2.strategies` (seven reference strategies), `mscl_v2.execution` (IS, slippage, spreads, markouts, fill probability, accounting series in Arrow), `mscl_v2.smoke`, `mscl_v2.reference`; `Simulation(record_bbo=True)` with `bbo_series()` / `trade_series()` for the evaluation mid (analysis only: no accessor of `Simulation` works from inside a callback, PF-6) (`reports/stage8_increment4.md`) |
| Gymnasium adapter (§9) | **Stage 8 increment 5:** `mscl_v2.rl.MSCLEnv`: one run per episode on a fixed decision clock; `Splits(train, tune, test)` checked for C-01 at construction; phases `train` → `tune` → `test` move forward only (`env.begin`), test resets refused before `begin("test")`; the agent acts through a bridge strategy's `Context` (the firewall holds); factories for synthetic, M2 and M3 (+ agents) episodes; the episode is `env.episode` (`env.spec` is Gymnasium's) (`reports/stage8_increment5.md`) |
| Latency profile and observation level as run parameters | Required arguments of `Simulation.add_strategy(strategy, latency, subscription)`, recorded by `Simulation.config()` |

**Semantics that the sketch left open:**
* **One trade stream.** Every execution reaches `on_trade` exactly once, at every subscription level. On an MBO
  feed, a displayed execution also reaches `on_market_data` (`kind="execute"`) as a book change.
* **Client ids.** `submit` and `replace` return client order ids immediately. Exchange ids arrive with the ack
  (`ExecReport.order_id`, `new_order_id`). They are public ids (§5; Stage 8 increment 2):
  `Simulation.public_order_id` / `engine_order_id` convert to and from the event log's engine ids, for analysis.
* **Errors.** An exception in a callback stops the run; `Simulation.run_until` raises it.
* **Determinism.** A Python strategy is reproducible when it draws randomness only from `ctx.rng` and reads time
  only from `ctx.now_ns`. It must also not depend on the iteration order of sets of strings, unless
  `PYTHONHASHSEED` is fixed; `config()` records the interpreter version and the hash seed. Test P-13 checks that a
  run gives the same hash in fresh processes.
