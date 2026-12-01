# Execution validation

This document answers the brief's question 5: **how can we establish that simulated fills and execution outcomes
are credible?** It is the detailed protocol behind Experiment 5 (and the execution parts of Experiments 6 and 9).

## 1. The evidence ladder

Credibility is built in layers. Each layer covers a claim the previous one cannot:

| Layer | Claim | Evidence | Model-free? | Experiment |
|---|---|---|---|---|
| E-1 Mechanics | Fills happen only by matching under the venue's rules | T-1…T-19; replay conformance RC-1 / RC-2 | Yes | 1 |
| E-2 Small passive orders | Fill probabilities, times-to-fill, partial fills and markouts of small resting orders match reality | Hypothetical-order exact-queue replay (§2) | Yes (FIFO assumed; EV-07 bound) | 5 |
| E-3 Queue mechanics | Queue position advances as in reality (cancels ahead vs behind; depletion) | Queue-advance curves vs replay; cancel position profile | Yes | 5 |
| E-4 Marketable orders | Walk-the-book cost and hidden-liquidity share match real aggressors of the same size | Real aggressor statistics (M-EX-06, M-EX-07) | Yes (observed aggressors) | 5 |
| E-5 Reaction | The market reacts to injected orders as it reacts to observed orders of the same size | Single-child CRN impact vs real response functions; large-sweep event studies | Partly (identifiable components only) | 6 |
| E-6 Strategy level | Strategy outcomes are consistent with E-2…E-5 and differ from replay / naive backtests by the reaction component | M3 vs M2 vs naive | No (model-based) | 9 |
| E-7 Live | Simulated predictive distributions cover the user's own realised fills and costs at the nominal rate | Shadow / paper-trading comparison (§8) | Yes, for that strategy | after 10 |

**The ceiling of each layer:**
* E-2 and E-3 validate execution of orders too small to change behaviour.
* Large-order execution rests on E-5, which is partly identifiable.
* No public-data layer validates a specific strategy's market reaction; only E-7 does.

## 2. Hypothetical-order exact-queue replay (the E-2 / E-3 reference)

The algorithm is in `queue_dynamics_and_execution.md` §6, implemented in `analysis/hypothetical_fill_probe.py`.
EV-06 shows it working on four stock-days.

**Order design:**

| Factor | Levels |
|---|---|
| Side | Buy, sell (results antisymmetrised where appropriate) |
| Size Q | 1 round lot; median ADD size; 5 × median ADD size (upper end of the "no behaviour change" assumption) |
| Placement | Join the best (back of queue); one tick behind the best; inside the spread at the best + 1 tick (small-tick, spread ≥ 3) |
| Entry latency | 0, 50 µs, 1 ms after the entry decision. In replay the order joins at the book state t + L, which is exact for small orders |
| Horizons | 0.1, 1, 10, 60 s (and 300 s for the large-tick deep-queue cells) |
| Entry times | Stratified random sample: ≥ 3,000 per stock-day across 13 time-of-day strata × state cells; **the same times in replay and simulation** |

**Reference outputs per entry.** Times to first and full fill under strict / exact / upper (EV-06 definitions); the
queue-advance path A(t)/A(t₀); markouts at each horizon for filled entries and their non-filled counterparts.

**Simulation counterpart.**
* For each entry, an M4 warm start from the real book at the entry time places the identical hypothetical order and
  runs to the maximum horizon, over 32 seeds × 8 parameter draws.
* Cost: the full design is 3,000 × 256 ≈ 0.8 M short runs per stock-day. At 170–360 events/s (EV-01) a 60-s run is
  10–21 k events, so ≈ 0.8–1.6 × 10¹⁰ events per stock-day.
* Stratified sub-design (default): 300 strata-representative entries per stock-day with the full 256 runs, plus all
  3,000 entries with 8 runs. That is ≈ 1.0 × 10⁵ runs ≈ 1–2 × 10⁹ events, about 1–2 CPU-h per stock-day
  (`computational_requirements.md` §3).

## 3. Acceptance rule for E-2 / E-3

For each cell c (placement × Q × queue-ahead tercile × spread bin × volatility tercile) and horizon h:

1. **Reference interval.** R_c(h) = [p^strict, p^upper]. This is the replay's fill probability under the strict and
   upper rules. Its width expresses the priority and hidden uncertainty.
2. **Day-to-day band.** The R2R band B_c(h) is the q90 of |p^exact(day i) − p^exact(day j)| over day pairs.
3. **Simulated value.** p^sim_c(h), the median over parameter draws.
4. **Pass** if the distance from p^sim_c(h) to the interval R_c(h) is ≤ B_c(h), for ≥ 90 % of days (binomial test,
   day-clustered). The same logic applies to KM curves (integrated distance) and markout distributions (W1).
5. **Equivalence statement.** A TOST on the pooled cell difference, with margin B_c(h), reported with its CI.

**Failure handling.**
* A failing cell narrows the validated envelope.
* Systematic patterns are diagnosed through the cancel model (DR-05, M-OF-07) and queue-advance curves (E-3) before
  anything else is changed. Over-fill typically means too many cancels ahead; under-fill means too few, or missing
  priority-class arrivals.
* **No fill-specific parameters exist to tune** (`calibration_methodology.md` §7).

## 4. Secondary comparison: real orders' survival

* Real orders' fill and cancel times are estimated as competing risks (KM / Aalen–Johansen) by placement state.
* Because owners' cancellation policies confound them (EV-09), the comparison is made only *conditional on survival
  to horizon h without cancellation*, and only as a consistency check.
* Disagreement here with agreement in §3 indicates differences in who cancels, not in matching mechanics.

## 5. Marketable orders (E-4)

* Real aggressor orders are grouped from same-timestamp execution bursts (pipeline step 3).
* For size buckets relative to the opposite L1 depth, compare:
  * walk-the-book cost ε(P̄ − m_pre);
  * the number of levels consumed;
  * the hidden share and hidden price offset;
  * the post-trade mid path for 0–10 s (overlaps with E-5).
* Simulated background aggressors of the same buckets are evaluated identically. Strategy marketable children are
  then checked against the same curves (they use the same engine).

## 6. Larger orders and reaction (E-5)

For orders too large for replay's no-reaction assumption:

* **Lower bound** (M2 replay + injection): the mechanical cost without reaction.
* **Simulator** (M3 / M4): mechanical plus reactive cost.
* **Identifiable checks:**
  * the single-child CRN impact path equals the real response function for orders of that size (M-LQ-08 vs M-PR-07);
  * after large background sweeps, simulated recovery matches real recovery after real sweeps (M-LQ-03).
* **Not identifiable** (diagnostic only): metaorder build-up and decay (M-LQ-07).

The reported large-order execution cost is the M3 estimate with a **range**: [M2 lower bound, M3 with flow-memory
scale ×2]. Until E-7 data narrow it, this range is the honest uncertainty.

## 7. Naive fill-rule error (context for other backtests)

On the same entries, the replay computes what common shortcuts would report:
* "touch" (filled when the price trades at the limit);
* "trade-through only";
* MBP probabilistic queue models with exponent n ∈ {1, 2, 3} [hftbacktest2025].

Their errors relative to exact replay are tabulated per cell. On 8 Dec 2025 the touch rule doubled 1-s full-fill
probabilities on small-tick names, and trade-through cut them to a third on INTC (EV-06). This quantifies why DR-04
forbids such rules in v2.

## 8. Live and shadow validation (E-7): required before any deployment decision

**Protocol.**
1. **Run.** Run the strategy live or paper-traded with small size for ≥ 20 days, logging every decision (timestamp,
   intended order), every message sent, every exchange response and fill, and gateway timestamps.
2. **Latency.** Build an empirical latency profile from the logs (send → exchange timestamp of the ack, exchange →
   receive of market data).
3. **Replay the decisions.** For each decision, start an M4 warm start from the real book at the decision time and
   apply the logged latency draw. Submit the same order (or, for adaptive strategies, run the strategy code itself
   from that state) for N seeds × K draws.
4. **Compare.**
   * Calibration of predictive distributions: PIT histograms of realised fill times, costs and markouts within the
     simulated predictive distributions.
   * Coverage of 90 % predictive intervals.
   * Bias of the mean IS.
5. **Accept.** Coverage within [0.85, 0.95] and no significant bias (day-block bootstrap). Otherwise the discrepancy is
   attributed by component (fills, markouts, reaction) and recorded as a strategy-specific limitation.
6. **Feed back.** The optional "user-impact adjustment" (`calibration_methodology.md` §6) may be fitted on these data
   in a separate parameter set. The confirmation of that adjustment needs further days.

**Why this is necessary.** No public dataset can show how the market reacts to *this* strategy (AS-06, GAP-1). Every
pre-deployment report states whether E-7 has been done.

## 9. Execution validation outputs

| Output | Content |
|---|---|
| Cell table | p^strict, p^exact, p^upper, p^sim with CI, B_c, pass flag, for every cell × horizon |
| Curves | KM time-to-fill, queue-advance, markouts, with real bands |
| Naive-rule error map | Per cell |
| Large-order range | M2 / M3 / M3×2 costs per size |
| Envelope | Cells passing E-2 / E-3 / E-4 → feeds the strategy reports |
| E-7 status | Not done / done (coverage, bias) |
