# Stage 8, increment 2: information firewall (T-19 audit, canaries, T-16 through Python)

Status: work in the main tree, not committed. It builds on increment 1 (66c6d57).

## 1. Summary

| Item | What | Result |
|---|---|---|
| T-19 perturbation audit (§3) | Probed strategies (Rust and Python; MBO, MBP-5, L1; three latency profiles) record every input. Each run is repeated with engine-only information perturbed | Passes after two fixes. With the fixes undone, the audit fails (§5) |
| Leak F-1 (§2.1) | `ExecReport.seq` was the engine's global event sequence. The difference between two reports counted the hidden events in between | **Fixed:** per-session sequence (1, 2, … per strategy) |
| Leak F-2 (§2.2) | Order ids came from one counter shared by all participants, hidden orders included. The gaps between ids counted the orders a strategy never saw | **Fixed:** strategies see *public* ids, a keyed pseudo-random permutation of engine ids |
| Leak canaries (§3) | Hidden orders with sizes 7 717, 31 337, 4 242 and 9 901, behind an order that can never trade | Never appear in anything a strategy receives, Rust or Python |
| No future information (§3) | Visible orders injected from t* on | Nothing a strategy receives or does before t* changes |
| T-16 through the Python path (§4) | A Python strategy's two orders vs identical background orders entered at the same engine times | Same engine event stream (73 086 events), ids renamed and owner erased |
| Other channels reviewed (§6) | Feed sequence numbers, trade ids, report timestamps, the `Ctx` / `Context` surface | No engine-only leak. One subscription-level item left open (O-1) |
| Reproducibility | Engine, backgrounds and the event log keep engine ids | Event-log hashes of earlier runs unchanged (§7) |

## 2. Leaks found

### 2.1 F-1: report sequence numbers

* **Found by:** the first T-19 run. With hidden canaries planted, the first report after them differed only in `seq`
  (40 335 vs 40 337, the two canary acks).
* **Cause:** `ExecReport.seq` carried the engine envelope's global sequence number. That number counts every engine
  event, hidden acks, fills and cancels included.
* **Fix:** each strategy slot keeps `rep_seq`, which numbers the reports of its own order-entry session (1, 2, …),
  like an OUCH session. Local risk rejects carry 0.
* **Files:** `crates/mscl-kernel/src/lib.rs` (`Slot.rep_seq`, `route_reports`); doc of `ExecReport.seq` in the
  kernel and in `crates/mscl-py/src/objects.rs`.

### 2.2 F-2: order ids from one shared counter

* **Found by:** design review during the audit, then confirmed by test (§5).
* **Cause:** the kernel gives every order, from backgrounds or strategies, the next value of one counter
  (`alloc_id`, `IdAlloc`). The calibrated M1 background sends hidden orders (`m1.rs`, `hidden.rate`). The
  difference between two of a strategy's own ids counted every order that arrived in between: hidden ones, IOCs that
  missed, other strategies' orders. Consecutive visible ids on the MBO feed did the same.
  * An RL agent (increment 5) could learn to read hidden liquidity from these gaps.
  * At a real venue the counter spans thousands of symbols, so one symbol's gaps carry next to no information. The
    leak is an artefact of single-symbol simulation.
* **Fix:** `mscl_md::PublicIds`, a keyed pseudo-random permutation of ids below `SEED_ID_BASE`.
  * Construction: an 8-round Feistel network on 62 bits, with round function splitmix64 on half ⊕ round key. It is
    cycle-walked so that 0 is never produced. Seed ids and 0 are unchanged.
  * The key comes from RNG stream `ORDER_IDS` (11), so each (seed, run) has its own permutation.
  * The publisher maps ids before they enter its public book. The MBO feed, Glimpse snapshots and the audit oracle
    therefore all carry public ids. `route_reports` maps the ids in `Ack`, `Fill`, `CancelAck`, `ReplaceAck` and
    `Expired`.
  * Ids stay unique and fixed for the life of an order. A strategy still finds its own orders on the MBO feed.
    Queue order is the feed arrival rank, not the id, so `orders_at` and queue positions are unaffected.
* **What keeps engine ids:**
  * the engine, the backgrounds (they read the true book; AS-05) and the event log (`arrivals`, `events` tables);
  * `reports` in the run record holds what the strategy received (public ids).
  * `Simulation.public_order_id` / `engine_order_id` convert, for analysis only.
* **Tests:** `public_ids_are_a_keyed_permutation` (`crates/mscl-md`):
  * bijection with exact inverse on 200 000 consecutive ids, and no collisions;
  * consecutive ids are increasing in 50 % ± 1 % of pairs;
  * ids shifted by 1, 37 or 1 000 give outputs closer than 2^40 in at most 3 of 200 000 pairs. Chance alone gives
    about 0.1. A NumPy check of the same construction gives 2 close pairs in 4 million, against 1.9 expected;
  * seed ids and 0 unchanged; no key gives the identity.
* **Deviation:** public ids are not increasing in time. A strategy that inferred order age from ids at a real venue
  must use the feed's add times instead. Recorded as AS-37 in `assumptions_and_limitations.md`. AS-29 (simulated
  ids in replay recognisable by their range) no longer applies to strategies.

## 3. The audit

**Setting.** The same in every run:
* `PoissonNoise` background at 4 000 messages/s.
* Three probed ChaosAgents (1 ms mean gap): MBO / colo_fast, MBP-5 / colo_typical, L1 / remote. The Python version
  uses three acting Python probes plus a Rust chaos agent.
* A price band (LULD) of $70–$130 from the open: sells below $70 and buys above $130 are rejected, and market
  orders stop at the band.
* From 1.5 s, one displayed order each side beyond the band ($65 bid, $135 ask). It can never trade.

**Why the band and the floor.** The first designs failed for a legitimate reason.
* The chaos agents empty one side of the book at times, and a market order then reaches any resting order, hidden
  ones included. Canaries $40 away traded 416 times in 0.5 s.
* Background models read the true book (AS-05). A canary that became the best price changed the visible flow,
  correctly. A perturbation of this kind is not engine-only.
* Behind the floor, a canary can never trade nor become the best price, by construction. The floor itself is
  rarely at the top: 51 to 176 of about 107 000 L1 updates per seed (seeds 1, 2, 3, 5, 7) show a floor price. The
  first of them come right after it is placed at 1.5 s, while one side is thin, and the market re-forms near $100.
* Every run also asserts that no canary executed.

**What the probes record.** Every callback, with:
* local time and feed sequence;
* the message or report (with `seq`);
* for Python probes, at each decision: their book view (three levels a side, last trade, mid, session, the order ids
  at the best bid), position, and number of open orders.
* The kernel recorder logs every action with its local, sent and arrival times.

**Perturbations and results.**

| Test | Perturbation | Compared | Result |
|---|---|---|---|
| `t19_engine_only_perturbation_changes_nothing_delivered` (Rust; seeds 1–3, 20 s) | Hidden canaries (2–12 s, then cancelled) + a listening MBO participant | Inputs and actions, exactly | identical |
| `t19_hidden_orders_of_others_leave_no_trace_in_order_ids` (Rust; seed 11, 12 s) | Another participant sends a hidden order every 5 ms from 2 s on, cancelling each 50 ms later (engine ids consumed) | Inputs up to renaming of order ids; actions exactly; the shifts of the same orders' ids | identical; ≤ 1 % of shifts < 2^40 |
| `canaries_never_reach_a_strategy` (Rust; seed 7) | Canaries | Canary sizes as quantities in any input | none |
| `nothing_from_the_future` (Rust; seed 5) | 200 visible orders from t* = 7 s | Inputs before t* (local time); actions decided before t* | identical; inputs after t* differ |
| PF-1 (Python; seed 1, 6 s) | Canaries + listener | Inputs (72 251 / 71 067 / 43 257 records), orders sent (about 3 000 each), accounts | identical |
| PF-2 (Python; seed 2) | Hidden-order participant | As the Rust test | identical; 13 664 / 1 979 / 1 913 ids renamed, 1 / 0 / 0 shifts < 2^40 |
| PF-3 (Python) | Canaries | `qty=` of canary sizes in any record | none |
| PF-4 (Python) | Visible orders from t* = 4 s | Records before t* | identical |

On the renaming: ids are names, and a consistent renaming carries no information. The renaming also hides numeric
gaps, so the shift test is the check against F-2. Under the old ids, every shift equals the number of hidden orders
placed before that order. Under public ids, shifts look like differences of unrelated 62-bit values.

## 4. T-16 through the Python path (PF-5)

* **Run B:** a Python strategy (MBO, colo_typical), at 3 s, sends a passive sell of 400 at the best ask and an IOC
  sell of 250 two ticks through the best bid.
  * The IOC trades on arrival against other orders (7 + 243, `Remove`).
  * The passive sell is filled later by others (268 + 132, `Add`).
* **Run A:** an idle strategy in the same slot. The same two orders are entered as background script messages at
  the engine times of B's acks.
* **Both runs:** noise at 4 000/s and a Rust chaos agent (it reacts to the MBO feed). Each run is recorded, and
  the `events` tables are compared.
* **Result:** the 73 086 engine events are identical once ids are renamed by first appearance and the strategy's
  ownership is erased.
  * Ids must be renamed because B's strategy order takes a counter value, so every later engine id shifts by one.
  * The chaos agent's behaviour, which depends on the feed, is unchanged as well.
* **Engine-level T-16:** still in `conformance.rs`.

## 5. Power of the audit (mutation checks)

Each fix was undone temporarily, and the tests were rerun.

| Mutation | Rust firewall tests | Python firewall tests |
|---|---|---|
| Report `seq` = engine global sequence (F-1 undone) | `t19_engine_only…` fails at the first report after the canaries (seq 40 335 vs 40 337) | PF-1 and PF-2 fail |
| Engine ids published as they are (`PublicIds::default()`, F-2 undone) | `t19_hidden_orders…` fails: 35 618 of 35 618 id shifts are small | PF-2 fails |

Both fixes were restored, and all tests pass.

## 6. Other channels reviewed

| Channel | Finding |
|---|---|
| Feed sequence (`feed_seq`, batch id) | Counts public batches only; a batch with no public event (hidden order, its cancel) gets no number. Probes record it, so the audit covers it |
| Trade ids | Count executions. Every execution is printed (hidden ones as ITCH `P`), so the count is public |
| `engine_ts` in reports | Engine time of the strategy's own event, as a real ack carries a timestamp |
| Rust `Ctx` | `now`, `owner`, `book` (built from delivered messages), `rng` (own stream), `account` (own actions and delivered reports), order entry, timers |
| Python surface | `Context`, `BookView`, messages, reports (P-10 guards the attribute sets). `Simulation` gains `public_order_id` / `engine_order_id`, for analysis |
| **O-1 (open, subscription level)** | `feed_seq` is the MBO batch number for every subscription. An L1 or MBP subscriber that skips batches without changes at its level sees gaps, i.e. how many deeper-book updates happened. This is public at MBO level, not engine-only. A real L1 feed numbers its own messages. Fix later with a per-subscription counter (the run record's `deliveries.batch_id` and `audit_expected` use the MBO number) |
| Python in-process | A Python strategy runs in the same process, so code that goes looking (e.g. `gc`) could find the `Simulation`. The firewall protects against use of anything not given to the strategy, including by learning agents, which only see what the adapter passes. It is not a sandbox against adversarial code |

## 7. Reproducibility

* The kernel's event-log hash covers arrivals, engine events, deliveries (counts) and actions; it does not cover
  report or market-data content.
* Neither fix changes the engine, a background, an arrival or an action. The only exception would be a strategy whose
  actions depend on report `seq` or on id values.
* Check against the committed code (66c6d57), same 20 s chaos run (noise and three ChaosAgents), seeds 1–3:
  identical SHA-256 for all three seeds (1 068 191, 1 067 507 and 1 063 056 records; e.g. seed 1 `1d5055b9…a97b`).
* Stage 6 and 7 runs (no strategies, or strategies that ignore ids) reproduce bitwise.

## 8. Files

| File | Change |
|---|---|
| `crates/mscl-md/src/lib.rs` | `PublicIds` (permutation, inverse, `apply`); `Publisher::set_public_ids` / `public_ids`; publish maps ids; unit test |
| `crates/mscl-kernel/src/lib.rs` | Keyed public ids at `Sim::new`; reports carry public ids; per-session `rep_seq` |
| `crates/mscl-kernel/src/rng.rs` | Stream `ORDER_IDS` = 11 |
| `crates/mscl-kernel/tests/firewall.rs` | New: T-19 audits, canaries, future information |
| `crates/mscl-kernel/tests/kernel.rs` | K-5/6/10 and K-7 compare via `public_ids()` |
| `crates/mscl-io/src/lib.rs` | Doc: which tables hold engine ids and which public ids |
| `crates/mscl-py/src/lib.rs`, `objects.rs` | `Simulation.public_order_id` / `engine_order_id`; docs of `order_id` and `seq` |
| `python/tests/test_firewall.py` | New: PF-1…PF-5 |
| `python/tests/test_bindings.py` | P-7 expects the public id; P-10 surface |
| `strategy_interface.md` | §4 implemented audit; §5 identifiers, public ids, `seq` |
| `assumptions_and_limitations.md` | AS-37 (public ids); AS-29 updated |
| `validation_checklist.md`, `implementation_roadmap.md` | V-API-2, V-ENG-1; S8 row and increment table |

## 9. Tests run

| Suite | Result |
|---|---|
| `cargo test --release --workspace` | 113 passed, 0 failed, 2 ignored (increment 1: 108); new: 4 firewall tests, 1 permutation test |
| `cargo clippy --release --workspace --all-targets` | no warnings |
| `cargo fmt --check` | clean for the files of this increment (older files from increment 1 and Stage 7 still differ, unchanged here) |
| `pytest python/tests` | 58 passed (increment 1: 53); new: PF-1…PF-5 |
| Mutation checks | §5 |
| Event-log hash vs 66c6d57 | identical (§7) |

## 10. Next

Increment 3: M2 and M3 from Python (`add_flow_background`, `add_background_agents`), warm start from the real book,
twin test against `flow-sim`.
