# Empirical evidence used by the MSCL v2 design (EV-01 … EV-10)

**What this is.** Measurements made on 1 Dec 2026 from the order-level Nasdaq TotalView-ITCH rebuilds (LOBSTER format,
BRACE converter) to test design assumptions before committing to them.
* **Inputs:** four stock-days of 8 Dec 2025: AMD and MSFT (small-tick), INTC and NVDA (large-tick), read from
  `mscl_lob/data/lobster_src/`, which was not modified.
* **Scripts:** `empirical_probe.py` and `hypothetical_fill_probe.py`, both in this folder.
* **Outputs:** `empirical_probe_2025-12-08.json` and `hypothetical_fill_2025-12-08.json`.

**Limits.** One day and four stocks. These numbers **motivate** design choices; they are not calibration targets.
Stage 9 re-measures every quantity on the full calibration set with day-clustered intervals.

Reproduce:
```bash
PY=/home/s24124/mscl_lob/.venv/bin/python; SRC=/home/s24124/mscl_lob/data/lobster_src
$PY empirical_probe.py $SRC empirical_probe_2025-12-08.json AMD:2025-12-08 INTC:2025-12-08 NVDA:2025-12-08 MSFT:2025-12-08
$PY hypothetical_fill_probe.py $SRC hypothetical_fill_2025-12-08.json 100 1500 AMD:2025-12-08 INTC:2025-12-08 NVDA:2025-12-08 MSFT:2025-12-08
```
Window: 10:00–15:30 (probe 1); entries 10:00–15:00 with horizons up to 60 s (probe 2).

## Summary table (8 Dec 2025, 10:00–15:30)

| Quantity | AMD | MSFT | INTC | NVDA |
|---|---|---|---|---|
| Median mid ($) | 220.15 | 490.41 | 40.16 | 184.29 |
| Median spread (ticks); share of time at 1 tick | 7; 0.6 % | 5; 2.0 % | 1; 82 % | 1; 79 % |
| Messages in window | 2.68 M | 1.41 M | 1.50 M | 8.42 M |
| Order-to-trade ratio (adds / executions) | 25.4 | 10.0 | 11.8 | 11.8 |
| Share of submitted orders with any fill | 1.9 % | 5.0 % | 5.2 % | 6.1 % |
| Hidden (type 5) share of executed volume | 33.7 % | 35.4 % | 19.4 % | 20.0 % |
| Messages sharing the previous message's ns timestamp | 35.8 % | 30.6 % | 17.7 % | 20.6 % |
| Adds that are odd lots (< 100 shares) | 16.4 % | 70.6 % | 13.0 % | 51.7 % |
| Median add size (shares) | 100 | 40 | 100 | 65 |
| Visible executions hitting the oldest known order at that price (FIFO-consistent) | 99.85 % | 99.25 % | 91.99 % | 96.25 % |
| Cancelled-without-fill orders: median lifetime | 2.4 ms | 78 ms | 48 ms | 13 ms |
| … cancelled within 1 ms / 1 s | 46 % / 83 % | 27 % / 75 % | 29 % / 72 % | 33 % / 90 % |

## EV-01 Order flow is dominated by adds and cancels; very few orders execute

Order-to-trade ratios are 10–25, and only 2–6 % of submitted orders receive any fill.

**Consequence.** The order-flow model must generate the add and cancel processes at order level, with realistic
lifetimes. A model calibrated on trades and quotes alone cannot reproduce queue dynamics. → DR-07, DR-05.

## EV-02 Hidden liquidity is a fifth to a third of executed volume

LOBSTER type 5 (ITCH `P`, executions against non-displayed orders) is 19–35 % of executed volume.

**Consequence.** A marketable strategy order will often execute against hidden interest, sometimes at better prices
(e.g. midpoint). Ignoring it biases execution costs upward, while modelling it as displayed biases queue positions.
Resting hidden volume is **not observable** in ITCH; only its executions are. → DR-18, assumption AS-09.

## EV-03 Timestamp collisions are common

18–36 % of messages share the exact nanosecond timestamp of the previous message (sweeps, replace pairs, matching
cascades).

**Consequence.** Event order must be defined by a sequence number, not by time alone. Merging executions with the
same timestamp (as `mscl_lob/lobster.py:78` did) changes the size distribution. → DR-11.

## EV-04 Small-tick and large-tick stocks need different treatment, on the real tick grid

AMD and MSFT have median spreads of 7 and 5 ticks and sit at one tick less than 2 % of the time. INTC and NVDA sit at
one tick about 80 % of the time.

**Consequence.** `mscl_lob`'s coarse tick (≈ one median spread) merged 5–7 price levels for small-tick names. v2 uses
the real tick grid (DR-01). Its order-flow model must place orders inside the spread and at many levels for
small-tick names, where queue-reactive models designed for large-tick assets do not apply directly
(`order_flow_models.md` §6).

## EV-05 Lot structure matters

Odd lots (< 100 shares) are 13–71 % of adds. The modal sizes are 100 (AMD, INTC) and 40 (MSFT, whose median add size
is 40 shares).

**Consequence.** Sizes are integers with mass points, and the size distribution must be modelled as discrete
(DR-02). The 40-share mode for MSFT is consistent with participants quoting a reduced round-lot size for stocks
priced $250.01–$1,000. Whether the SEC's amended round-lot definition was in force on that date is **unverified**
and is checked before it is used in a profile (`lob_mechanics.md` §2.3).

## EV-06 Naive fill rules mis-state fills; exact-queue replay is feasible

The setup:
* A hypothetical 100-share order joins the back of the best queue at a random time, never cancels, and is replayed
  against the real MBO stream.
* It is filled by:
  * executions at its price against orders that arrived after it;
  * trades through its price on its side;
  * opposite-side orders that rest at a crossing price.
* The **strict** variant credits the first kind only after the displayed queue ahead has been depleted.

| P(filled within horizon) | AMD 1 s | MSFT 1 s | INTC 1 s | NVDA 1 s | AMD 10 s | INTC 10 s |
|---|---|---|---|---|---|---|
| exact-queue, full fill (strict FIFO) | 0.111 | 0.100 | 0.266 | 0.624 | 0.500 | 0.646 |
| exact-queue, any fill | 0.155 | 0.170 | 0.313 | 0.658 | 0.576 | 0.700 |
| naive "touch" (trade at my price ⇒ full fill) | 0.223 | 0.226 | 0.314 | 0.609 | 0.602 | 0.703 |
| naive "trade-through" (only trades through my price) | 0.123 | 0.117 | 0.087 | 0.370 | 0.503 | 0.402 |

* On small-tick names the touch rule **doubles** the 1-s full-fill probability (0.22 vs 0.10–0.11).
* On the large-tick INTC, the trade-through rule cuts it by a factor of **three** (0.09 vs 0.27). Its deepest-queue
  tercile has a touch-rule full-fill probability of 0.261 against 0.175 under strict FIFO.
* The direction and size of the error depend on the tick regime and the queue size, so no single correction factor
  exists.

**Consequence.** Fills must come from matching against an order-level queue. Requirement 4 ("strategies must not
receive fills merely because the market touched the price") is quantitatively important. Exact-queue replay gives a
model-free reference for small orders. It is used as the execution ground truth in Experiment 5. → DR-04, DR-10.

## EV-07 Strict price-time priority does not explain every execution

Among executions of orders whose whole life is observed:
* 99.25–99.85 % hit the oldest known order at that price for the small-tick names;
* 92.0 % (INTC) and 96.3 % (NVDA) do so for the large-tick names.

In the hypothetical-order replay, the strict-FIFO fill probability is lower than the exact one:
* **INTC:** by 0.02 (full fill, 1 s) to 0.04 (any fill, 10 s) overall, and by up to 0.054 in its deepest-queue
  tercile (any fill, 1 s);
* **NVDA:** by ≤ 0.015;
* **AMD and MSFT:** by 0.

**Candidate explanations, to be tested in Stage 2:**
* priority classes, e.g. Nasdaq Extended Life Priority, which ranks ELO orders above same-price non-ELO orders
  (Nasdaq Rule 4757);
* reserve-order replenishment;
* reconstruction artefacts.

**Extension (Stage 6, 1 Dec 2026).** The Rust engine's replay check recomputes this statistic exactly on all four
8 Dec 2025 stock-days. It then extends it to every ITCH rebuild on hand: 530 stock-days, 23 days from 2019 to 2026,
25 symbols, executions 10:00–15:30.
* **Overall:** strict FIFO explains **98.2 %** of visible executions (16.09 M of 16.39 M).
* **By symbol:** from 94.1 % (PFE), 94.5 % (VZ), 95.4 % (NFLX), 95.9 % (T) and 96.7 % (INTC), up to 99.6 % (TSLA)
  and 99.85 % (ADBE).
* **Pattern:** the low-priced, large-tick, retail-heavy names are lowest. This supports the ELO explanation, which
  task T-M2 still has to confirm. Details: `reports/stage6_increment1.md` §3, `runs/stage6/rc1_summary_n65.json`.

**With complete data (Stage 6 increment 5, 2 Dec 2026).**
* **Data.** The T-D1 pipeline replays each day from the start of the feed, so every order's whole history is known:
  20 raw days, 491 symbol-days, 0 unknown references.
* **Result.** Strict FIFO still explains only **98.17 %** of visible executions at 10:00–15:30 (13.49 M of 13.74 M),
  essentially the figure measured with partial data.
* **By symbol:** PFE 94.1 %, VZ 94.7 %, NFLX 95.4 %, T 95.9 %, CMCSA 96.2 %, INTC 97.0 % … TSLA 99.65 %,
  ADBE 99.77 %.
* **What this rules out.** The gap is not an artefact of orders resting before 09:30 being unknown, which narrows
  T-M2 to priority classes (ELO) or reserve-refresh semantics.
* **Source:** `runs/stage6_inc5/itch_summary.json`.

**Consequence.** The matching engine must support priority classes configured per market profile (DR-21). The size
of the gap bounds the error of an exact-queue replay that assumes pure FIFO.

## EV-08 Most cancellations are fleeting

27–46 % of cancelled-without-fill orders live under 1 ms, and 72–90 % under 1 s.

**Consequence.**
* A strategy with millisecond latency faces a book that has partly changed before its order arrives. Latency must be
  modelled explicitly (DR-12).
* The order-flow model needs an order-lifetime (cancellation hazard) component that depends on the order's age, not
  only on the queue size.

## EV-09 Real orders' fill rates are confounded by their owners' cancellation behaviour

For real orders joining the best quote, the share filled **rises** with the queue ahead for small-tick names (AMD
7 % → 12 %, MSFT 14 % → 18 % across quintiles) and **falls** for large-tick names (INTC 14 % → 3.5 %). For the
non-cancelling hypothetical order (EV-06), the 10-s full-fill probability falls with the queue ahead for AMD
(0.53 → 0.46), INTC (0.76 → 0.55) and NVDA (0.92 → 0.82). For MSFT it is not monotone (0.52 / 0.45 / 0.49), and its
terciles cover a narrow range (1–40, 40–76, > 76 shares).

**Consequence.** Fill statistics of real orders mix market mechanics with submitter policy (fleeting orders cancel
before they could fill). Execution validation must use hypothetical-order replay or conditioning on survival, never
raw real-order fill rates (`execution_validation.md` §2).

## EV-10 Data inventory (n65, read-only listing, 1 Dec 2026)

| Source | Granularity | Coverage on hand |
|---|---|---|
| Nasdaq TotalView-ITCH 5.0 (public sample files) | MBO, ns | 23 days (2019–2026), rebuilt for 20 symbols |
| Nasdaq BX and PSX ITCH 5.0 | MBO, ns | 9 days each (Dec 2018 – Jan 2020), same dates as Nasdaq samples |
| IEX DEEP+ | MBO, ns | 474 trading days (Dec 2024 – Nov 2026), 35 symbols rebuilt |
| Cboe/Nasdaq CHI-X Canada (CHIXMD) | MBO with broker IDs, ms | 26 days (Aug–Sep 2020), 22 symbols rebuilt |
| LOBSTER public samples | MBO-derived messages + 10 levels | 1 day (21 Jun 2012), 5 symbols |
| Crypto (Tardis, OKX, Bybit, Binance) | MBP (L2 incremental / snapshots) | various, 2019–2026 |
| HF datasets (TRADES-LOB, LOBench A-share, crypto L2) | processed | various |

Details and suitability are in `../dataset_comparison.md`.

## EV-11 Replaces and midpoint hidden executions changed between eras (Stage 7 increment 1)

From the flow tables of all 491 symbol-days (20 raw ITCH days, whole feed; `runs/stage7_inc1/flow_extract_summary.json`):

| Year | Replace legs per add | Hidden-only aggressor groups at the exact midpoint (side unidentifiable, AS-30) |
|---|---|---|
| 2019 | 0.131 | 6.8 % |
| 2020 | 0.141 | 6.5 % |
| 2021 | 0.157 | 7.7 % |
| 2025 | 0.476 | 13.7 % |
| 2026 | 0.518 | 8.9 % |

**Consequences:**
* Calibration within era (`calibration_methodology.md` §9) is necessary for the replace mark: about half of all
  adds in 2025–26 are the second leg of a replace, against about one in seven in 2019–21.
* Side-based flow statistics (sign memory, sweeps by aggressor side) lose 7–14 % of aggressor groups; this is a
  property of public Nasdaq data, not of the simulator.

## EV-12 Deep quotes about 7.5 % from the market (Stage 7 increment 2)

On the four local stock-days of 30 Dec 2019, the add leg of a replace is often placed far from the book. Its offset
from the same-side best is 2,160 ticks at the median on AAPL and 1,026 on PEP, 337 at the upper quartile on AMD
(median 0) and 448 at the 95th percentile on INTC (median 0): about 7.3–7.5 % of the price each time. That is just inside the 8 % "designated
percentage" band within which Nasdaq market makers must keep two-sided quotes (Rule 4613), so these are most
likely obligation quotes re-pegged as the price moves [UNV: inferred from the distance, not from MPIDs].

| Stock (30 Dec 2019) | Rows of adds and cancels more than 200 ticks from the opposite best | Share of those adds that are replace legs |
|---|---|---|
| AAPL | 12.5 % | 0.82 |
| AMD | 15.3 % | 0.10 |
| INTC | 1.4 % | 0.91 |
| PEP | 9.3 % | 0.84 |

On the development stocks (all screen days, `reports/stage7_increment2.md`), adds outside the cancellation models'
population (placed > 200 ticks from the opposite best, or with the opposite side empty) are 1.3–5.1 % of the
non-replace adds.

**Consequences:** they barely change the median inter-arrival time near the book (AAPL −4.01 vs −3.83 log10 s with
and without them; AMD and INTC within 0.03), so the clustering failure of M0 is not theirs. M1 does not generate
them (AS-33); message-rate metrics that count them (M-OF-01, M-OF-03) carry this as a known shortfall. A deep-quote
component belongs with the market-maker layer L-C.

## EV-13 Hidden-only executions at the displayed touch price (Stage 7 increment 2)

On one-tick stocks, almost every hidden-only aggressor group whose side is known executes **at the displayed touch
price without touching the displayed volume there**: 97.3 % on AMD and 99.6 % on INTC (30 Dec 2019; e.g. 400 shares
hidden at the 44.94 ask while the 134 displayed shares at 44.94 stay). Under Nasdaq priority (displayed before
non-displayed at the same price, Rule 4757) a resting hidden order at the ask cannot trade before the displayed ask.

| Development stock, era | Hidden volume / aggressor volume | Mixed groups | Hidden-only at the displayed touch | Hidden-only inside the spread | At the exact midpoint (side unknown) |
|---|---|---|---|---|---|
| AMD 2019–21 | 12.5 % | 33 % | 27 % | 0.8 % | 38 % |
| AMD 2025–26 | 30.9 % | 26 % | 0.3 % | 59 % | 8 % |
| MSFT 2019–21 | 13.4 % | 33 % | 15 % | 4 % | 44 % |
| MSFT 2025–26 | 37.6 % | 27 % | 0.7 % | 50 % | 17 % |
| INTC 2019–21 | 12.3 % | 33 % | 23 % | 0.3 % | 44 % |
| INTC 2025–26 | 21.7 % | 27 % | 5 % | 19 % | 44 % |
| NVDA 2019–21 | 19.1 % | 32 % | 1.4 % | 54 % | 10 % |
| NVDA 2025–26 | 19.7 % | 31 % | 10 % | 10 % | 45 % |

(Shares of hidden volume; rows do not add to 100 % because hidden-only groups strictly inside the spread at an off-grid
average price are not listed.)

**Candidate explanations [UNV]:** non-displayed orders resting at a price that locks the displayed quote (possible
when the order may not be displayed at that price, e.g. Price to Comply orders locking an away market), with the
aggressor side then mislabelled by AS-30; or cross-venue routing artefacts. Task T-M3 classifies them on raw ITCH.

**Consequences:** the engine enforces displayed-before-hidden priority and has no locking hidden interest, so M1's
hidden adds (AS-32) can produce mixed groups and hidden-only groups strictly inside the spread, not these. The
level-0 share of M-OF-11 on one-tick stocks in 2019–21 is therefore partly out of reach of the model class.
