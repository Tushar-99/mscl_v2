# LOB mechanics and market profiles

This is the Stage 2 deliverable: the rules the simulated venue follows. Every rule is tagged with its origin, so
that exchange-defined mechanics are never confused with simulator assumptions (brief §4).

| Tag | Meaning |
|---|---|
| **[EX]** | Defined by the exchange's rules or specifications (source given) |
| **[REG]** | Defined by regulation or an NMS plan |
| **[DATA]** | Observed in the market data (EV-xx) |
| **[SIM]** | Assumption introduced by the simulator (also in `assumptions_and_limitations.md`) |
| **[UNV]** | Not verified for the date range used; must be checked before use (`validation_checklist.md` V-MECH) |

---

## 1. Core concepts (venue-independent)

| Concept | Definition used in v2 |
|---|---|
| Book | Two sides; each side a map price → price level; each level a sequence of *priority classes*; each class a FIFO queue of orders |
| Order | (id, owner, side, limit price or none, displayed qty, hidden qty, reserve refresh qty, priority class, time-in-force, flags) |
| Priority key | (price better first, class rank, entry sequence) |
| Best bid / ask | Best price with any **displayed** quantity (hidden-only levels are not published) [EX for Nasdaq] |
| Trade | A match between an aggressor and one resting order; one trade per resting order touched (as ITCH E / C) |
| Event | Anything that changes the book or the session state; each event carries (ts_ns, seq) |

---

## 2. Profile `nasdaq_equity` (first profile)

### 2.1 Price grid

| Rule | Value | Tag |
|---|---|---|
| Minimum price increment, price ≥ $1.00 | $0.01 | [REG] Reg NMS Rule 612 [sec2005regnms] |
| Minimum price increment, price < $1.00 | $0.0001 | [REG] Rule 612 |
| Second increment $0.005 for "tick-constrained" NMS stocks (by time-weighted quoted spread) | Adopted Sept 2024 [sec2024tick]. Compliance deferred to the first business day of Nov 2026 by an Oct 2025 order [sec2025exemptive], then relief granted again in Jun 2026 [sec2026exemptive]. **The current compliance date and stock list are [UNV]** | [REG] [UNV] |
| Internal representation | Integer price in 1e-4 $ (LOBSTER convention), validated against the tick table in force on the simulated date | [SIM] |

The tick table is **date-versioned**: a simulation of 8 Dec 2025 uses the rules in force that day.

### 2.2 Sizes and lots

| Rule | Value | Tag |
|---|---|---|
| Sizes | Integer shares; odd lots (< round lot), round lots and mixed lots accepted and matched normally | [EX] |
| Round-lot definition | Historically 100 shares. Amended definition by price tier (≤ $250: 100; $250.01–$1,000: 40; $1,000.01–$10,000: 10; > $10,000: 1 share) under the Reg NMS market-data / 2024 amendments. **Effective date for the simulated days is [UNV]**. EV-05 (MSFT median add of 40 shares at a ~$490 price on 8 Dec 2025) is consistent with participants using 40-share lots | [REG] [UNV] [DATA] |
| Use in v2 | Lot size affects (i) quote protection and dissemination (not modelled; AS-14) and (ii) the size distribution, which is learned from data. The engine accepts any positive integer size | [SIM] |

### 2.3 Order types supported in v2 (subset of Nasdaq's)

| v2 type | Nasdaq analogue | Behaviour in v2 | Tag |
|---|---|---|---|
| LIMIT (displayed) | Price to Display / Price to Comply | Matches against crossing interest, rests the remainder | [EX] |
| MARKET | Market order (Nasdaq accepts market orders) | Executes against the book up to a **protection collar** (profile parameter); the remainder is cancelled | [EX] (collar value [SIM]) |
| IOC / FOK | Time-in-force IOC; FOK by all-or-none semantics | Never rests | [EX] |
| POST_ONLY | Post-Only | Would-be-marketable: **reject** (v2 default) or re-price one tick away (profile option) | [EX] (variant chosen [SIM]) |
| NON_DISPLAYED | Non-Displayed attribute | Rests in the non-display class behind displayed orders at the same price | [EX] Rule 4757 |
| RESERVE (iceberg) | Reserve size | Display qty visible; on depletion a new displayed tranche is refreshed. In ITCH the refresh appears as a new add (new reference) [UNV] | [EX] [UNV] |
| MIDPOINT_PEG | Midpoint Peg / Midpoint Extended Life | **Deferred**. Hidden executions (EV-02) include midpoint executions; until modelled they are represented by the hidden flow at the touch (AS-09) | [SIM] |

Not supported: routing to other venues, intermarket sweep orders (ISO), discretionary and pegged orders other than
midpoint, opening / closing-only orders (until auctions, DR-19).

### 2.4 Priority (Nasdaq Rule 4757 [nasdaq2025rule4757])

1. **Price.** Better-priced orders first [EX].
2. **Display, then time.** At the same price, displayed orders rank by time, then non-displayed orders (including
   the hidden part of reserve orders) by time [EX].
3. **Extended Life Priority (ELO).** Qualifying displayed retail orders with ELO rank above same-price orders without
   it [EX].
4. **Supplemental orders** are matched after the above for routable orders [EX]. Not modelled [SIM].

In v2, priority classes within a level are ordered: ELO-displayed, displayed, non-displayed. Membership in the ELO
class for background orders is assigned by a calibrated probability, because ITCH does not flag ELO [SIM]. EV-07's
non-FIFO executions (8 % for INTC) are the calibration target, once Stage 2 has confirmed that ELO explains them
rather than reserve refreshes or reconstruction artefacts.

### 2.5 Order actions and their priority effects

| Action | Nasdaq / ITCH semantics | v2 | Tag |
|---|---|---|---|
| Cancel (full) | ITCH `D` | Remove order | [EX] |
| Partial cancel (size down) | ITCH `X`; priority **kept** | Reduce qty, keep position | [EX] |
| Replace | ITCH `U`: new order reference, **priority lost**, may change price and size | New order at the tail; the old id is linked in the event log (`replace_of`) | [EX] |
| Execution | ITCH `E` (at the order's price) or `C` (at an execution price that may differ, e.g. in crosses) | One trade per resting order | [EX] |
| Hidden execution | ITCH `P` (non-cross trade against non-displayed interest) | Trade against a non-displayed order | [EX] |

### 2.6 Sessions [EX]

| Session | Time (ET) | v2 phase 1 |
|---|---|---|
| Pre-market | 04:00–09:30 | Not simulated |
| Opening cross | 09:30 | Initial book taken from data at 09:30 after the cross (M4) or synthetic (M3) |
| Regular | 09:30–16:00 | Simulated |
| Closing cross | 16:00 | Not simulated (DR-19) |
| Post-market | 16:00–20:00 | Not simulated |

Default evaluation window: 09:45–15:45. This excludes the most auction-affected minutes, which v2 cannot yet
reproduce, and the choice is logged [SIM]. `mscl_lob` used 10:00–15:30.

### 2.7 Price bands, halts and circuit breakers [REG]

| Mechanism | Rule | v2 implementation |
|---|---|---|
| LULD price bands [luld2012plan] | Reference price = mean of the last 5 minutes of eligible trades. Band ±5 % (Tier 1) or ±10 % (Tier 2) for prices > $3.00; 20 % for $0.75–$3.00; doubled in the opening and closing periods (sources differ on the exact windows: [UNV]) | Engine maintains the reference price from simulated trades. Orders outside the band are rejected (buy above the upper band) or re-priced per profile [SIM] |
| Limit state | NBB = upper band or NBO = lower band. If not resolved in 15 s → 5-minute trading pause | Single-venue: the venue BBO stands in for the NBBO [SIM] (AS-13) |
| Reopening | Auction at the primary listing exchange | DR-19: until auctions exist, a pause ends with the book reopened as it was (labelled) [SIM] |
| Market-wide circuit breakers | S&P 500 declines of 7 % / 13 % (15-min halt if before 15:25) and 20 % (rest of day) | Session-state input for stress scenarios only (`stress_testing.md`) |

### 2.8 Fees [EX] [UNV]

* **Model.** Nasdaq runs maker–taker pricing with volume tiers.
* **Cap.** The SEC access-fee cap (Rule 610(c)) was $0.0030/share. The 2024 amendments lower it (to $0.0010 for
  stocks priced ≥ $1), with compliance deferred together with the tick change [sec2024tick; sec2025exemptive].
* **In v2.** The profile carries a tiered schedule `{take_fee, make_rebate, hidden_make_rebate, tier}` per date.
  **No default numbers are shipped as facts.** Values must be entered from the published fee schedule for the
  simulated date, and every report prints the schedule used.

### 2.9 Market data (ITCH 5.0 [nasdaq2020itch])

* **Order-level messages.** Add (`A`, `F` with MPID), execute (`E`, `C`), cancel (`X`), delete (`D`), replace (`U`),
  non-cross trade (`P`), cross trade (`Q`), trading action (`H`), NOII (`I`), LULD auction collar (`J`), MWCB
  (`V`, `W`).
* **Timestamps.** Nanoseconds since midnight, assigned by the matching engine [EX]. 18–36 % of messages share a
  timestamp with the previous one [DATA EV-03], so the **message order is part of the data**.
* **What is not disseminated.** Resting hidden quantity, order owners (except optional MPID attribution), ELO flags,
  routing [EX].
* **v2 feed.** The simulated feed publishes the same information set: MBO messages with anonymous order IDs, trades
  including hidden executions, and session-state messages. Hidden resting orders are never published (DR-06).

### 2.10 Self-trade prevention, risk controls [EX] / [SIM]

* **Self-trade prevention (STP).** Nasdaq offers optional STP by MPID, with cancel-oldest / cancel-newest / cancel-both
  variants [EX] [UNV for exact variants]. v2 implements cancel-newest, cancel-oldest and cancel-both, applied per
  owner ID.
* **Pre-trade checks** (max order size, price collar, message rate) are strategy-side risk checks (I-06) [SIM].

### 2.11 Single-venue simplifications for US equities [SIM]

US equities trade on 16+ exchanges plus off-exchange venues. A single Nasdaq book therefore omits:
* away-market quotes and trade-throughs (Reg NMS Rule 611 order protection);
* routing;
* the NBBO;
* off-exchange (TRF) volume.

These are AS-12…AS-15. Their effect is measured in EXP-4 (price fidelity) and, if material, addressed by DR-22 or by
a closed-book profile (DR-03).

---

## 3. Future profile `cme_futures` (closed-book validation venue)

* **Why.** A futures contract traded almost entirely on one central limit order book is the cleanest test of a
  single-venue simulator. QR models were developed and validated on such books [bodor2024novel].
* **Rules** [EX] [cme2025matching], to be filled from CME documentation when the profile is built:
  * matching algorithm per product (FIFO, Pro-Rata, Allocation, Threshold Pro-Rata, LMM variants, Configurable), with
    pro-rata minimum allocations and rounding followed by FIFO;
  * tick per product;
  * sessions and maintenance windows;
  * price banding and velocity logic;
  * implied orders (spreads; out of scope).
* **Data.** CME MDP 3.0 MBO (licensed, e.g. via Databento GLBX.MDP3) — `dataset_comparison.md`.

## 4. Optional profile `crypto_spot` (MBP-only data)

* **Market.** 24/7 trading, price-time priority, maker / taker fees, post-only and IOC, and iceberg orders on some
  venues [EX per venue] [UNV].
* **Data.** Data on hand are MBP (L2 incremental), so order-level calibration is not possible. Queue models would
  need the probabilistic approach that v2 rejects for equities.
* **Role.** Useful only for engine and throughput tests (EXP-13), not for execution-fidelity claims.

---

## 5. Profile configuration (schema sketch)

```yaml
profile: nasdaq_equity
version: 2025-12-08            # rules in force on the simulated date
price_unit: 1.0e-4             # $ per integer price unit
tick_table:                    # [REG] Rule 612; second increment pending [UNV]
  - {min_price: 0.0,  max_price: 1.0,  tick: 1}      # $0.0001
  - {min_price: 1.0,  max_price: .inf, tick: 100}    # $0.01
lot:
  accept_any_positive_size: true
  round_lot_by_price: [[250.0, 100], [1000.0, 40], [10000.0, 10], [.inf, 1]]   # [UNV] effective date
priority:
  rule: price_class_time
  classes: [elo_displayed, displayed, non_displayed]
order_types: [limit, market, ioc, fok, post_only, non_displayed, reserve]
post_only_marketable: reject   # or slide
market_order_collar_bps: 500   # [SIM] protection collar
replace_keeps_priority: false  # [EX] ITCH U
partial_cancel_keeps_priority: true
self_trade_prevention: [cancel_newest, cancel_oldest, cancel_both]
session:
  continuous: ["09:30:00", "16:00:00"]
  evaluation_window: ["09:45:00", "15:45:00"]   # [SIM]
luld: {tier: 1, band_pct: 5.0, limit_state_s: 15, pause_s: 300, reference_window_s: 300}
fees: {schedule_file: fees/nasdaq_2025-12.yaml}   # must be filled from the published schedule
latency_defaults: {entry: lat/colo_entry.yaml, ack: lat/colo_ack.yaml, feed: lat/itch_feed.yaml}  # [SIM]
```

## 6. Exchange-defined versus simulator-assumed: summary

| Mechanism | Exchange / regulation | Simulator assumption |
|---|---|---|
| Price grid, priority by price | Rule 612, Rule 4757 | — |
| Display-before-hidden, ELO | Rule 4757 | ELO membership of background orders (probabilistic) |
| Replace loses priority; partial cancel keeps it | ITCH semantics | — |
| Market-order collar | Nasdaq has protections | Collar value |
| LULD | NMS plan | Venue BBO stands in for the NBBO; reopening without an auction |
| Hidden resting volume | Not disseminated | Size and placement model (AS-09) |
| Away markets, routing, NBBO | Reg NMS | Not modelled (AS-12…15) |
| Fees | Published schedules | Values per date must be entered |
| Latencies | Not specified by the exchange | Distributions (`queue_dynamics_and_execution.md` §5) |
