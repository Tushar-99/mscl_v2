# Matching engine specification

This is the Stage 2 / Stage 6 contract. It covers what the engine guarantees, its data structures, the messages,
the matching algorithm, ordering and determinism, its invariants, and the conformance tests (T-1…T-19) referenced by
`simulator_requirements.md`. Venue rules come from the market profile (`lob_mechanics.md`).

## 1. Guarantees

1. **Exactness.** Matching follows the profile's priority rule exactly. Every fill is the result of an aggressing
   order meeting resting interest. Nothing else creates or removes liquidity (F-10).
2. **Determinism.** Given the same profile, initial book, inbound message sequence and seeds, every output byte is
   identical (F-08).
3. **Completeness.** Every state change emits exactly one public market-data event (or none, for hidden-only
   changes, which are published only when they trade) and the corresponding private execution reports (F-09).
4. **Isolation.** The engine exposes no query interface to participants. State leaves only as messages (DR-06).
5. **Auditability.** The engine-side event log (all events, including hidden-order state) is the ground truth for
   analysis. It is never visible to strategies.

## 2. Data structures

```
Book (one instrument)
 ├─ sides[2]: Side
 │    ├─ ladder: dense array of PriceLevel* over [center - W, center + W] ticks (W = 4096 default),
 │    │          re-centred when the best price drifts beyond W/2 (amortised O(1))
 │    ├─ far: BTreeMap<price, PriceLevel> for levels outside the ladder
 │    ├─ nonempty: bitset over the ladder (displayed > 0 OR hidden > 0) → next-best search by word scan
 │    └─ best_displayed, best_any: cached prices
 ├─ PriceLevel
 │    ├─ classes[K]: ClassQueue (K = number of priority classes in the profile, ≤ 4)
 │    ├─ displayed_qty, hidden_qty, n_orders  (maintained incrementally)
 ├─ ClassQueue: intrusive doubly-linked list (head = highest priority) of order indices
 └─ orders: slab arena of Order; id → index hash map (FxHash); free list
Order { id: u64, owner: u32, side, price: i64, disp_qty: u32, hidden_qty: u32, refresh_qty: u32,
        class: u8, tif, flags, entry_seq: u64, entry_ts: i64, prev, next }
```

| Operation | Complexity |
|---|---|
| Add to an existing level | O(1) |
| Add to a new level | O(1) in the ladder, O(log n) in the far map |
| Cancel / partial cancel | O(1) (unlink; hash lookup) |
| Match | O(k + levels crossed), k = number of resting orders touched |
| Next best after a level empties | O(W / 64) word scan worst case, typically O(1) |
| MBP-N view update | O(1) per event for changes within the top N |

The ladder is chosen because small-tick names have activity spread over many nearby ticks (EV-04). The far map
keeps deep stale orders cheap.

## 3. Messages

### 3.1 Inbound (from participants, via the kernel)

| Message | Fields |
|---|---|
| `NewOrder` | client_order_id, owner, side, type {LIMIT, MARKET}, price?, qty, display_qty?, tif {DAY, IOC, FOK}, flags {POST_ONLY, NON_DISPLAYED, ELO, RESERVE}, stp_group? |
| `Cancel` | order_id \| client_order_id |
| `ModifyQtyDown` | order_id, new_qty (same price; keeps priority if `partial_cancel_keeps_priority`) |
| `CancelReplace` | order_id, new_price, new_qty (loses priority if `replace_keeps_priority = false`) |
| `MassCancel` | owner, side? |
| `SessionCommand` | (kernel only) open, halt, resume, close |

### 3.2 Outbound private (execution reports to the owner)

`Ack`, `Reject{reason}`, `Fill{trade_id, price, qty, leaves_qty, liquidity: ADD|REMOVE|HIDDEN_ADD, fee}`,
`CancelAck{cancelled_qty}`, `CancelReject{UNKNOWN|TOO_LATE|PENDING}`, `ReplaceAck{new_order_id}`, `Expired`.

**Reject reasons:** `TICK`, `LOT`, `PRICE_BAND`, `COLLAR`, `SESSION`, `POST_ONLY_WOULD_TAKE`, `FOK_UNFILLABLE`,
`MAX_SIZE`, `STP`, `UNKNOWN_ORDER`, `DUPLICATE_ID`.

### 3.3 Outbound public (market data)

* **MBO:** `Add{order_id, side, price, display_qty}`, `Execute{order_id, qty, trade_id, price}`,
  `Cancel{order_id, qty}`, `Delete{order_id}`, `Replace{old_id, new_id, price, qty}`,
  `HiddenTrade{side, price, qty, trade_id}`, `SessionState`.
  * These mirror ITCH `A`/`E`/`C`/`X`/`D`/`U`/`P`/`H`, so real and simulated data share one schema.
  * Background and strategy orders are indistinguishable in the feed.
* **Derived:** `MBP-N` level updates, `L1` (BBO) updates, `Trade` prints.
* **Envelope:** every public message carries (engine_ts_ns, seq).

## 4. Matching algorithm

```
on NewOrder o at arrival (ts, seq):
  r = validate(o, profile, session, luld)            # tick, lot, band, collar, size, session, duplicate id
  if r: emit Reject(r); return
  if o.type == MARKET: o.price = collar_limit(o.side, best_opposite, profile.collar)
  if o.POST_ONLY and crosses(o): (reject | slide one tick away)   # per profile
  if o.tif == FOK and executable_qty(o) < o.qty: emit Reject(FOK_UNFILLABLE); return
  emit Ack
  while o.qty > 0 and crosses(o, best_any_opposite):
      L = level at best_any_opposite
      for class in L.classes in rank order:          # e.g. ELO-displayed, displayed, non-displayed
          for r in class (FIFO):
              if stp_conflict(o, r): apply STP policy (cancel newest / oldest / both); continue or stop
              q = min(o.qty, r.disp_qty if class displayed else r.hidden_qty)
              trade(o, r, price = r.price, qty = q)  # emit Fill to both owners; public Execute or HiddenTrade
              decrement; if r exhausted: remove r (with reserve refresh: new displayed tranche at the tail,
                                                     new order id if profile.reserve_refresh_new_id)
              if o.qty == 0: break
      update best prices; L may be removed
  if o.qty > 0:
      if o.tif in (IOC, FOK) or o.type == MARKET: emit Expired(leaves)   # never rests
      else: rest o at the tail of (o.price, o.class); emit public Add (unless NON_DISPLAYED)
  update LULD reference from new trades; check limit state
```

* **Trade price.** Always the resting order's price; no price improvement except future peg types.
* **Hidden interest** is reached only after all displayed classes at the same price, per Rule 4757 for Nasdaq.
* **Hidden-only levels.** Interest at a price better than the best displayed price (possible only for non-displayed
  orders) is matched in price order. It is never shown in BBO or MBP.

**Cancel and replace.**
* A cancel of an unknown or already fully executed order returns `CancelReject{TOO_LATE}` if the id existed and was
  filled, else `UNKNOWN`.
* A partial cancel keeps priority.
* A replace is an atomic delete + new order. The new id has a new `entry_seq` (tail), and the event log links them.
* A replace that would cross is processed as an aggressive new order.

## 5. Ordering, time and determinism

* **Clock.** Integer nanoseconds since the session date's midnight in exchange time (ET for Nasdaq).
* **Arrival order.** The kernel delivers inbound messages to the engine in (arrival_ts, tie_key, source_seq) order.
  * `tie_key` is drawn from a dedicated RNG stream for each message. Same-nanosecond arrivals from different
    participants are therefore ordered randomly but reproducibly.
  * Neither strategies nor the background flow get a systematic edge in exact-time ties. Queue order of
    near-simultaneous orders is genuinely uncertain [zhou2026queuing].
  * **As implemented** (Stage 6 increment 2, `crates/mscl-kernel`):
    * the key is (time, tie, source, n);
    * the tie key of a source's n-th message is block n of the tie stream for that source, so adding a source
      changes no other source's keys;
    * consecutive same-nanosecond messages of one source reuse its tie key, so they keep their send order (FIFO
      session);
    * deliveries to strategies, timers and snapshot ticks use tie 0 and precede arrivals at equal time. They are
      causally independent of the engine at that instant, and the rule only fixes a deterministic order;
    * scripted sources (session schedule, test streams) keep their given order. Kernel test K-4 shows that a script
      passed through the kernel reproduces the direct engine output exactly.
* **Engine sequence.** The engine assigns `seq` at processing. All outbound messages caused by one inbound message
  share its `ts` and get consecutive `seq` values. This mirrors the same-timestamp bursts in ITCH (EV-03).
* **RNG.** Counter-based streams keyed by (master seed, run id, stream id) (DR-16):
  * one stream per background component;
  * one for tie keys;
  * one per latency model;
  * one per strategy.
  Adding a strategy does not change the background's random draws, which keeps common random numbers valid for
  impact pairs.
* **No floating point** in matching. Prices and quantities are integers. Floating point appears only in intensity
  computations outside the engine.

## 6. Session and band state machine

```
CLOSED ──open──► CONTINUOUS ──limit state 15 s unresolved──► PAUSED ──resume (5 min)──► CONTINUOUS
                     │  ▲                                                   (reopening auction: DR-19)
                     │  └── band moves with the 5-min reference price
                     └──close──► CLOSED            halts (H message in replay) ──► HALTED ──► CONTINUOUS
```

* In PAUSED and HALTED, new orders are accepted or rejected per profile (Nasdaq accepts orders during halts for the
  reopening cross; v2 rejects them until auctions exist [SIM]). Cancels are always accepted.

## 7. Market-data publication

* Public MBO messages are produced in engine order and handed to the market-data publisher. The publisher maintains
  MBP-N and L1 and delivers each subscriber's view after that subscriber's feed latency.
* The engine-side log records hidden-order state as well, for analysis only.

## 8. Invariants (checked after every event in debug builds; sampled in release builds)

| Id | Invariant |
|---|---|
| INV-1 | After processing an event in CONTINUOUS, best displayed bid < best displayed ask (no crossed or locked published book); hidden interest does not cross displayed interest |
| INV-2 | For every level: displayed_qty = Σ disp_qty of its orders; hidden_qty = Σ hidden_qty |
| INV-3 | Within a class queue, entry_seq is strictly increasing from head to tail |
| INV-4 | All quantities > 0 for resting orders; no zero-size orders rest |
| INV-5 | Every resting order's price is on the tick grid in force |
| INV-6 | Σ over trades of the aggressor's filled qty = Σ of the passive fills (per trade id) |
| INV-7 | Conservation: (Σ adds − Σ cancels − Σ executed) per side = resting qty per side |
| INV-8 | No event changes the book without an inbound message (F-10) |
| INV-9 | The MBP-N view equals aggregation of the MBO book (checked against a recomputation) |
| INV-10 | id → index map and the arena agree; no dangling links |

## 9. Conformance and unit tests

| Test | Content | Pass rule |
|---|---|---|
| T-1 | Add / rest / publish on both sides, empty-book cases | Exact expected message sequences |
| T-2 | FIFO within a class at one price, 1,000 random orders | Executions in entry_seq order |
| T-3 | Partial fills of aggressor and resting orders; leaves_qty correct | Exact |
| T-4 | Multi-level sweep with mixed classes; best-price updates | Exact |
| T-5 | Full and partial cancels; priority kept on partial cancel | Exact |
| T-6 | Duplicate ids rejected; id reuse after delete per profile | Exact |
| T-7 | Tick and lot validation for each band of the tick table, date-versioned | Exact |
| T-8 | Priority classes: ELO > displayed > non-displayed at the same price; hidden-only better price | Exact |
| T-9 | IOC, FOK (incl. hidden in executable_qty), post-only (reject and slide), market collar, reserve refresh | Exact |
| T-10 | Replace: new id, loses priority, crossing replace aggresses; link recorded | Exact |
| T-11 | Rejections: band, collar, size, session, STP variants; reason codes | Exact |
| T-12 | Session machine: LULD limit state → pause → resume; halt messages in replay | Exact |
| T-13 | Determinism: same seed → bitwise-identical logs across runs and machines; tie-key stream independence | SHA-256 of logs equal |
| T-14 | Message completeness: every book change → exactly one public MBO message; every fill → two private reports | Exact counts |
| T-15 | Property-based fuzzing (10⁸ random events): invariants INV-1…INV-10 never violated; no liquidity creation | Zero violations |
| T-16 | Equivalence: a strategy order and an identical background order in the same position get identical outcomes | Exact |
| T-17 | Races: cancel after fill → TOO_LATE; fill after cancel ack impossible; replace racing a fill | Exact |
| T-18 | Accounting identity: cash + inventory × price + fees conserved per trade; fee schedule applied by liquidity flag | Exact |
| T-19 | Information leaks: a strategy's view equals reconstruction from its delivered messages; hidden orders and owner ids never appear; no future messages | Exact |

**Replay conformance (EXP-1):**
* **RC-1.** Replaying each ITCH-derived LOBSTER stream through the engine (replay mode, no validation rejections)
  reproduces the published 10-level book after every message: 0 mismatches, apart from logged converter artefacts
  (the converter's counters `unknown_ref`, `negative_size`).
* **RC-2.** The FIFO-consistency statistic recomputed by the engine equals EV-07.

**Differential testing.** The Rust engine and the Python reference engine (ported from
`mscl_lob/baselines/common/lobbook.py`, extended to classes and order types) process the same random message
streams (10⁷ events per profile). Their outputs must be identical.

## 10. Performance design notes

* There is one engine per instrument and no locking. Parallelism comes from many independent simulations
  (`computational_requirements.md`).
* Hot paths have no allocation: slab arena, pre-sized hash map, ring buffers for outbound messages.
* Targets (P-01): ≥ 1 M messages/s/core in replay; the engine should take ≤ 20 % of the time of a full M3
  simulation. The order-flow sampler is expected to dominate.

## 11. Implementation status and deviations (Stage 6, increment 1, 1 Dec 2026)

**Status.** Implemented in `crates/mscl-{core,profile,book,engine}`. Results are in
`reports/stage6_increment1.md`:
* T-1…T-17 pass;
* 10⁸ fuzzed messages pass;
* the Python reference engine is identical on 1.9 M messages;
* RC-1 shows 0 mismatches over 530 real stock-days (915.6 M messages);
* RC-2 reproduces EV-07 exactly;
* the event log is bitwise identical across machines.

T-18 and T-19 need the Stage 8 accounting and strategy layer.

| Spec item | Implementation | Reason |
|---|---|---|
| §2 dense price ladder + bitset | `BTreeMap<Price, Level>` per side | Measured 2.8–10.5 M msg/s per core, already 3–10× above P-01. The ladder stays an optional optimisation if Stage 7 deep-book benchmarks need it |
| §3.3 public `Replace{old_id, new_id, price, qty}` | `MdDelete(old)` followed by the new order's public events (`MdExecute`… / `MdAdd(new)`) | Same information, LOBSTER / ITCH-compatible (a `U` becomes delete + add in LOBSTER) |
| §4 reserve refresh with a new id (profile flag) | Refresh keeps the order id. The refreshed tranche goes to the tail of its displayed class with a new entry; the hidden remainder is reachable only through refreshes; public `MdAdd` with the same id | Nasdaq refresh semantics unverified (AS-17, T-M1); one consistent rule until verified |
| §3.1 `NewOrder` with a client order id | The engine takes the order id from the message and checks it is unique. The kernel (increment 2) assigns these exchange ids from one global counter at arrival and maps them to and from strategies' client order ids | Public ids must not reveal owners (firewall); Nasdaq also assigns order reference numbers itself |
| §6 engine starts CLOSED | Starts in continuous trading unless `start_open: false` | Convenience for replay and tests; the kernel sends `Open` explicitly |
| §6 orders during a halt | Rejected (`Session`); cancels and modify-downs accepted | As specified ([SIM] until auctions exist) |
| Replace inheritance | The new order inherits class, STP group and display tranche; post-only is not inherited | Simplest consistent rule; documented in the event contract |
| Profiles in YAML | JSON (`configs/profiles/*.json`), same fields | `serde_yaml` is deprecated |
