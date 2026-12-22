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

## EV-14 Order flow arrives in microsecond bursts (Stage 7 increment 3)

Consecutive feed events of 30 Dec 2019 (whole day): 18–30 % of the gaps are below 10 µs and 50–59 % below 100 µs
(AMD, INTC, AAPL). Among the gaps below 10 µs:

| Pair (same side unless stated) | AMD | INTC | AAPL |
|---|---|---|---|
| ADD → ADD | 27 % (74 % at the same price) | 26 % (86 %) | 11 % (33 %) |
| CANCEL → CANCEL | 21 % | 11 % | 12 % |
| replace pair (cancel leg → add leg, 0 ns) | 10 % | 17 % | 34 % |
| ADD → CANCEL (fleeting) | 8 % | 7 % | 3 % |

**Consequence:** clustering is a 10–100 µs phenomenon of same-side, mostly same-price activity. The excitation grid of
M3 reaches 10 µs (`order_flow_models.md` §5.3); the 0.35 ms fastest decay of `parameter_estimation.md` §4 cannot produce
these gaps.

## EV-15 Cancellation at the best is a different process (Stage 7 increment 3)

Raw cancellation hazard of population orders by age, at the same-side best vs away from it (INTC and AMD bids, 30 Dec
2019; order-seconds from the observer's joint exposure):

| Age | INTC at best | INTC away | AMD at best | AMD away |
|---|---|---|---|---|
| 5.6–56 µs | 3,060 /s | 1,868 /s | 4,085 /s | 817 /s |
| 0.56–5.6 ms | 45.5 /s | 5.3 /s | 54.5 /s | 6.2 /s |
| 0.56–5.6 s | 0.17 /s | 0.14 /s | 0.26 /s | 0.17 /s |
| 56–560 s | 0.049 /s | 0.0033 /s | 0.141 /s | 0.0025 /s |
| ≥ 560 s | 0.04–0.11 /s | ≤ 0.0003 /s | 0.02–0.08 /s | ≤ 0.0001 /s |

Away from the best the hazard decays with age; at the best it levels off. Within the best, per-share cancellation is
U-shaped in the own-side imbalance (INTC bids: 1.03 /s when thin, 0.27–0.30 balanced, 0.48 heavy), so heavy queues
shed volume. **Consequence:** one age curve for all orders lets queues at the best grow without bound in closed loop
(M1, increment 2); M2 stratifies the hazard by location (`order_flow_models.md` §5.2).

## EV-16 Behind the best, cancellation falls steeply with distance (Stage 7 increment 3)

Per-share cancellation rate of the bid levels, INTC 30 Dec 2019, 09:45–15:45 (cancelled shares at the level over its
time-averaged size):

| | L1 | L2 | L3 | L4 | L5 |
|---|---|---|---|---|---|
| real | 0.343 /s | 0.075 /s | 0.027 /s | 0.023 /s | 0.010 /s |
| M3 (stratified at-best hazard, pooled away curve) | 0.209 /s | 0.032 /s | 0.017 /s | 0.018 /s | 0.017 /s |

The away-from-the-best hazard of M2 pools all distances; deep orders (100+ ticks) dominate its exposure, so an order one
tick behind the best gets almost the deep orders' near-zero hazard, ages in place (M3: L2 3,485 shares vs 2,260 real) and
is promoted into the best queue when the best is consumed. With the observer's exposure behind the best by birth class
× age × distance (exact: at-best plus behind-best exposure equals the orders' lifetimes to 10⁻¹²), the Cox factor g(d)
relative to the exposure-weighted mean of the away orders of the same class and age is (one day, in sample):

| d (ticks behind) | 1 | 2 | 3–4 | 5–9 | 10–19 | 20–49 | ≥ 50 |
|---|---|---|---|---|---|---|---|
| INTC bids | 6.9 | 1.5 | 1.1 | 1.6 | 0.7 | 0.8 | 0.5 |
| INTC asks | 10.7 | 3.0 | 2.6 | 1.9 | 1.6 | 1.2 | 0.7 |
| AMD bids | 11.1 | 4.8 | 4.2 | 2.9 | 3.0 | 1.7 | 0.3 |
| AMD asks | 7.1 | 1.5 | 1.3 | 1.1 | 1.2 | 0.4 | 1.0 |

At the best, the per-share rate is U-shaped in the own L1 size as well as in the imbalance (INTC bids: 0.95 /s below 754
shares, 0.26 at 1,760–2,432, 0.32–0.40 at 2,432–8,000), but given age and class the size factor is moderate (0.8 below
250 shares, 1.2–1.3 above 4,000): long real queues shed volume mainly because they are young.

**Consequence:** the distance behind the best is a covariate of the away hazard (M2qd, `order_flow_models.md` §5.2),
and the own L1 size one of the at-best hazard. Classes and ages without at-best exposure in training must not get a zero
hazard (an order there would never cancel at the best): the stratified hazards are shrunk to their class-pooled values.

## EV-17 Orders one tick behind the best are repriced onto it (Stage 7 increment 3)

Share of the population's cancels that are replace legs, by the order's location when cancelled, and the price change
of the new order (ticks, + = more aggressive), 30 Dec 2019, 09:45–15:45:

| | at the best | one tick behind | two or more behind |
|---|---|---|---|
| INTC: replace share (Δ > 0 among replaces) | 0.9 % (4 %) | 42.8 % (91 %) | 6.6 % (54 %) |
| AMD | 0.4 % (45 %) | 33.5 % (97 %) | 3.4 % (63 %) |
| M3q (one replace probability for all) | 9.2 % | 8.9 % | 9.5 % |

A third to two fifths of the orders one tick behind the best leave it by joining the best; at the best replaces are
rare. They are the replace-born orders that make up 10.5 % of INTC's at-best exposure (1.4 % in M3q), and much of the
fast "cancellation" one tick behind (EV-16) is this repricing. **Consequence:** replace probability and Δ law depend on
the location (`Replace::loc_prob`, `loc_dprice_probs`; M2qr, M2qdr); with a distance covariate but location-blind
replaces, orders behind the best vanish instead of moving up, which thins the near book.

## EV-18 After a one-sided quote move, real gaps fill from the side that follows it (Stage 7 increment 4)

Next one-sided best-quote move given the previous one, 30 Jul 2019, 09:45–15:45 (ask↑ = the ask moved away, bid↑ = the
bid improved; rows sum to 1 over the four moves):

| previous move → next | real AMD / INTC | M3qdr | M3qdr, capped prior |
|---|---|---|---|
| ask↑ → bid↑ (follows) / ask↓ (reverts) | 0.69 / 0.31, 0.65 / 0.35 | 0.18–0.19 / 0.76–0.79 | 0.44–0.54 / 0.44–0.51 |
| bid↑ → bid↓ (reverts) / ask↑ (continues) | 0.65 / 0.35, 0.66 / 0.33 | 0.83–0.90 / 0.07–0.11 | 0.83–0.86 / 0.11–0.12 |

On one-tick stocks the real mid continues two times in three; the simulated mid mostly reverts, so its 1-minute
variance ratio VR(1 min / 1 s) is 0.5–0.6 against 0.89 real. A multiplier of the add and market-order baselines by
whether the side follows the last mid move (Mantel–Haenszel within cell × 5-minute strata; `M1Params.follow`) is
small in the data and changes little in closed loop. **Consequence:** the gap mechanism has to be modelled where it
happens (EV-19, EV-20).

## EV-19 A trade that clears a level is refilled from the aggressor's side within 0.1 ms (Stage 7 increment 4)

A market order that clears the opposite best level P* and leaves a spread of ≥ 2 ticks (2,800–2,300 per day on AMD /
INTC 2019, 4,600 NVDA, 16,600 AMD 2025). Kaplan–Meier probability of an inside-spread add within t, censored at the
other kind's refill or any other quote change:

| | 0.1 ms | 1 ms | 5 ms |
|---|---|---|---|
| follow (aggressor's side, at P*): AMD / INTC / NVDA 2019 / AMD 2025 | 0.55 / 0.48 / 0.70 / 0.82 | 0.91 / 0.95 / 0.78 / 0.91 | 0.92 / 0.97 / 0.82 / 0.93 |
| against (the cleared side) | 0.24 / 0.27 / 0.13 / 0.09 | 0.46 / 0.57 / 0.27 / 0.39 | 0.56 / 0.73 / 0.33 / 0.48 |
| M3qdr (capped prior), follow AMD / INTC | 0.25 / 0.46 | 0.44 / 0.71 | 0.47 / 0.75 |

Gaps opened by a cancellation are refilled too, more slowly (follow 0.48–0.65 within 5 ms on AMD / INTC), but they are
rare in the data (665 / 823 per day) and 4–11 times as frequent in the simulation (2,800–7,500), where only 3 % are
refilled within 5 ms. 74–81 % of real gaps on one-tick stocks open by a trade, 16–26 % of simulated ones. The refill
orders rest: 85 % of AMD's follow refills end by cancellation, median life 0.7 s, against 25–80 ms for the simulated
orders that fill a gap. **Consequence:** `M1Params.refill` / `refill_cancel`.

## EV-20 A new best level gathers about a dozen orders within a millisecond (Stage 7 increment 4)

Adds joining a new best level (created by an inside-spread add on a two-tick spread) while it is still the best, per
level, 30 Jul 2019:

| | 1 ms | 10 ms | 100 ms | 1 s | level alive at 1 s |
|---|---|---|---|---|---|
| real AMD / INTC | 11.8 / 12.7 | 13.1 / 15.0 | 14.2 / 16.3 | 18.0 / 19.3 | 0.59 / 0.56 |
| M3qdr + refill | 1.5 / 2.9 | 2.1 / 3.8 | 2.9 / 4.8 | 6.3 / 8.0 | 0.30 / 0.40 |

Real joiners also leave fast (3.1–3.9 cancels at the level within 1 ms), and real levels die mostly by trades (21–24 %
within 1 s, cancellation 10–17 %), simulated ones by cancellation (53–67 %). The excess joining intensity falls from
1.6 × 10⁵ /s in the first 50 µs (AMD) to the stationary rate by 0.1 s; on NVDA it is about one joiner. **Consequence:**
`M1Params.burst` reproduces the count but, added to the baseline, makes levels too sticky in closed loop (rejected for
now; §4 of `reports/stage7_increment4.md`).

## EV-22 Real new best levels are joined before their creator leaves; simulated ones are not (Stage 7 increment 6)

INTC and AMD, 30 Dec 2019, 09:45–15:45, real feed against M3qdr with capped prior and refill (m3qdrc1r) and with the
EV-20 burst (m3qdrc1rb), seed 3 (`runs/stage7_inc6/`):

| | New levels | Median life | Ended by a better price | Joins over the life (median) | Never joined | Creator cancelled alone |
|---|---|---|---|---|---|---|
| INTC real | 3 009 | 1.67 s | 33 % | 28 | 9 % | 5 % of new levels |
| INTC sim | 2 363 | 0.44 s | 15 % | 4 | 33 % | 55 % |
| INTC sim + burst | 767 | 20.9 s | 39 % | 133 | 0 % | |
| AMD real | 8 793 | 0.49 s | 35 % | 14 | 11 % | 10 % |
| AMD sim | 6 738 | 0.09 s | 12 % | 1 | 39 % | 56 % |
| AMD sim + burst | 2 382 | 4.9 s | 27 % | 55 | 2 % | |

* **The cancellation hazard of a lone best order is not the cause.** Observed / expected cancels of orders alone at
  their level under the fitted h_B · r(z): real 1.19–1.33 (INTC) and 0.92–1.00 (AMD), against 1.00 on the
  simulated day (the estimator's check). Relative to the other best orders, the ratio is 1.26–1.48 and 0.85–0.94.
* **The excess comes from how often the creator is alone.** The fleeting hazard of inside-spread births is estimated
  on real creators, which are usually joined when they cancel, so the level survives. In simulation they are not,
  and each fleeting cancel deletes the level: 2 014 creators cancelled alone at a median 5 ms (real 156 at 13 ms).
* **Scaling the burst does not fix it.** β = 0.1 (INTC) or 0.3 (AMD) matches the joins and the never-joined share,
  but then:
  * the upper quartile of life is 18 s against 6.7 s real (INTC), 7.1 s against 2.2 s (AMD);
  * only 40–55 % as many levels form;
  * improvements end 19–24 % of levels against 33–35 %.

**Consequence.** Adds and cancels at the best must depend on the level's age, jointly, not through a separate
joiner burst on top of state-only rates.

## EV-23 Real best levels churn when young and settle when old, but matching that by level age does not fix level life (Stage 7 increment 7)

Real ÷ simulated rates by level age (time since the side's best price last changed), INTC / AMD, 30 Dec 2019, bid
side, M3qdr + capped prior + refill. The ask side is alike.

| Level age | < 1 ms | 1–10 ms | 10–100 ms | 0.1–0.3 s | 0.3–1 s | 1–3 s | 3–10 s | ≥ 10 s |
|---|---|---|---|---|---|---|---|---|
| Joins per second, INTC | 4.67 | 1.74 | 1.44 | 1.25 | 0.75 | 0.65 | 0.59 | 0.50 |
| Cancels per order-second, INTC | 3.69 | 3.51 | 1.35 | 1.09 | 0.68 | 0.54 | 0.43 | 0.29 |
| Joins per second, AMD | 3.94 | 3.55 | 1.55 | 1.07 | 0.78 | 0.72 | 0.59 | 0.44 |
| Cancels per order-second, AMD | 4.57 | 3.45 | 1.78 | 1.29 | 0.93 | 0.78 | 0.58 | 0.42 |

* **Young levels.** The cancel excess below 10 ms is mostly composition: real young levels hold many fleeting joiners.
  A per-order multiplier also hits the level's creator, whose hazard by its own age already holds that. Applied to
  all best orders (M4, multipliers iterated to the real rates), levels die in milliseconds: median life 5 ms
  (INTC) and 1 ms (AMD), against 1.67 s and 0.49 s real.
* **Restricted to ages ≥ 10 ms, on top of the β-scaled burst.** After five damped steps the rates match by level age
  (cancel ratios 0.9–1.1, joins 0.7–1.0). Level life is still wrong, and further from real than the burst alone:
  * INTC: 442 levels against 3 009 real, median life 7.7 s against 1.7 s;
  * AMD: 3 018 against 8 793, 0.68 s against 0.49 s, upper quartile 4.8 s against 2.2 s.

**Consequence.** The add and cancel rates at the best, conditioned on level age, do not determine level formation and
death. The missing piece is in how queues are depleted (executions against thin queues, cancellation sizes), not in
level age.

## EV-24 Real excitation is state-dependent and locally supercritical in some states (Stage 7 increment 8)

Fitting the excitation with a state profile ρ_c(x) (M5) on INTC, 30 Dec 2019, raises the log-likelihood by 9 928 over
the state-blind fit (in-sample, 300 extra parameters). Market-order children are concentrated where the opposite queue
is thin: ρ up to 2.4 (buys, thin ask with thick bid) and 4.3 (sells, thin bid with thick ask). These states are locally
supercritical: the branching radius is 1.26 on INTC and 1.47 on AMD, against 0.57 overall. In real markets they end
within milliseconds; a simulation with the unconstrained ρ explodes on AMD. With ρ on market orders only and the
radius capped at 0.9, simulated market orders hit thin queues as real ones do on INTC: median opposite queue 700
against 660 real, 1 400 without ρ. The cancellation-driven excess of level deaths is unchanged
(`reports/stage7_increment8.md`).

## EV-25 Real market orders target thin queues; thin levels die by trades (Stage 7 increment 9)

On INTC and AMD, 30 Dec 2019, the real market-order rate depends strongly on the displayed size of the queue it hits:
about 3/s against queues under 100 shares, 1.4–1.5/s at 100–200, 0.6–0.8/s at 200–500 and 0.07–0.15/s at 1–2k
shares. The M3qdr closed loop is nearly flat (0.3–0.5/s), because its state cells resolve the queue only above
~750 shares and its excitation ignores the state. Real best levels thinner than 500 shares therefore end by a trade
more often than by a cancel (INTC 1 697 vs 782; AMD 4 396 vs 2 908); simulated ones the other way (614 vs 1 953;
841 vs 3 490). The cancel hazard of thin levels per second is about right. A market-order intensity multiplier by
the queue hit (M6) raises the in-sample likelihood by 1 467 and 2 795 nats and moves these statistics halfway to real,
but it weakens the lag-1 trade-sign autocorrelation in closed loop: J 0.89 → 0.96 (INTC), 1.02 → 1.29 (AMD). It is
not adopted (`reports/stage7_increment9.md`).

## EV-26 Real market orders take what is left: their size scales with the queue they hit (Stage 8 increment 8)

On all 80 development stock-days (4 stocks × 20 days, 09:45–15:45; `runs/stage8_inc8/mq_real.md`), the share of the
displayed best queue that a market order takes, and the chance that it clears the level, fall steadily with the size
of that queue in every stock-era. Clear share by queue hit < 100 / 100–200 / 200–500 / 500–1k / 1–2k / 2–5k shares:
INTC A 0.83 / 0.70 / 0.45 / 0.29 / 0.17 / 0.06; AMD A 0.84 / 0.70 / 0.45 / 0.32 / 0.24 / 0.15; NVDA C 0.61 / 0.48 /
0.36 / 0.31 / 0.26 / 0.17. The median take is the whole queue below 200 shares on the large-tick stocks and falls to
5–15 % above 2k. The hit *rate* by queue (EV-25) falls with the queue only on the large-tick stocks of era A; on the
small-tick AMD C and MSFT C, and on NVDA, it rises (a thick best queue is rare there and is hit). The Stage 7
background draws market-order sizes regardless of the queue, so it clears levels of 500–2k shares 2–4 × less often
than real (INTC 30 Dec 2019: 0.12 / 0.04 vs 0.25 / 0.11) and its queues are not traded down to their end
(`reports/stage8_increment7.md` §8). M7 (`M1Params.mkt_take`) draws each market order from the real groups that hit a
queue of the same size bin, scaled to the current queue (`reports/stage8_increment8.md`).
