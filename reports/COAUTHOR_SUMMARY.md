# Order-level limit order book simulator: problem, data, every approach tried, results and open directions

Status on 26 December 2026. This document collects, in one place, everything done in the project from
1 to 25 December 2026: what we set out to show, the data, every model and experiment we tried, what worked, what
failed, why we think it failed, and where to go next.

Nothing in this document is a new result. Every number comes from the project's reports, run logs and paper; the
source files are listed in Section 13. Unless a line says otherwise, numbers come from real Nasdaq data: a model is
estimated on some real days and compared with other real days. Checks on synthetic data (parameter recovery) are
labelled as such.

---

## 0. The short version

| Question | Answer | Status |
|---|---|---|
| Can a simulator fitted to public Nasdaq data reproduce a trading day, stock and book it has never seen? | **Mostly yes.** On 24 sealed stocks the simulated day is about as far from the real day as another real day is: median error 2.49, where another real day scores 2. Seven baselines err 2.3 to 16 times as much. | Sealed test, run once (21 Dec) |
| Is it stable everywhere? | **No.** On books whose spread often exceeds 200 ticks, the simulated spread can run away. This happened on 1 of 48 sealed stock-eras (KLAC 2025–26) and on the stress stock BKNG, so the pre-registered stability criterion failed. | Sealed test |
| Does it rank execution tactics as the real market does? | **No better than the queue-reactive models.** Rank agreement 0.88, against 0.90 (Hawkes queue-reactive) and 0.87 (queue-reactive). Every parametric simulator makes resting orders 1–2.6 bp too cheap. Another real day of the same stock ranks them better than any simulator (0.94). | Two sealed tests (22 and 24 Dec) |
| Does a more realistic book give more realistic decisions? | **No.** This is the main finding. Our simulator has the most realistic book on all 32 fresh stocks, yet it does not rank tactics best, and the transformer, whose book is worse, sizes the cost differences best. | Second ranking test |
| Does a large order move the price correctly? | **No.** The impact exponent is 0.85 instead of about 0.5; an order of 1 % of daily volume moves the price 0.61 daily standard deviations, about six times too much; and none of the move decays afterwards. | Development, real data |
| Are passive fills realistic? | **Partly.** Closer to the replayed market than queue-reactive at every horizon, but they fill too often at 10–60 s. | Sealed fill test on 8 stocks |
| Can a "live twin", re-fitted every half hour, forecast the next half hour? | **No.** It improves on the static model for the statistics it targets, gets the others worse, and loses to simply carrying the last half hour forward. | Sealed test (22 Dec) |
| Can a hybrid (our engine plus a transformer) get both the cost levels and the ranking right? | **Not yet.** It cut the resting-order bias by up to 61 % but ranked the tactics worse. Not adopted; the 16 test stocks set aside for it are still unseen. | Development only (24–25 Dec) |

**The honest headline:** we have a strong, sealed result on book realism and a clear negative result on decision
realism. The negative result is interesting in its own right ("book realism ≠ decision realism"), but it is also the
place where a better approach would make the paper much stronger.

---

## 1. Problem statement

### 1.1 What we want

Execution algorithms (when and how to buy or sell a block of shares) and market-making strategies are designed,
trained and stress-tested in simulated limit order books before they go live. A replay of recorded market data
cannot react to the strategy: in a replay the strategy's orders do not take liquidity away, do not change the queue
and do not move the price. So a simulator is needed. It is only useful if what it says about a strategy is true of
the real market.

The user's stated aim: **a simulator as realistic as possible for designing, training and stress-testing execution
algorithms before they enter the market.**

### 1.2 Two levels of realism

* **Observational realism, P(Y | c).** When nobody intervenes, does the simulated market look like the real one:
  order rates, queue sizes, spread, trade-sign memory, volatility? This can be tested on public data.
* **Interventional realism, P(Y | c, do(a)).** When a strategy acts, does the simulated market respond as the real
  one would: fills of its resting orders, the cost of crossing, the price impact of its trades? Public data contain no
  record of what would have happened otherwise. Two parts can still be tested:
  * small passive orders, by an **exact-queue replay**: the hypothetical order is placed in the recorded queue and the
    real messages are replayed against it (close to exact for 100 shares, since such an order hardly changes anything);
  * the **ranking of tactics** for one small child order, by the same replay.

  Large-order impact cannot be tested on public data: no metaorders are labelled.

### 1.3 The research questions

1. **Realism.** Does a closed-loop simulated day match the real day on stocks and days not used to build the model?
2. **Decisions.** Does the simulator order execution tactics as the real market does?
3. **Reaction.** How does the simulated price respond to a large order and to ordinary order flow?
4. **Live use** (later programme). Can the simulator, re-fitted during the day, forecast the next half hour and
   stress scenarios?

### 1.4 Rules we imposed on ourselves

* Public data only (Nasdaq TotalView-ITCH sample files).
* **No parameter tuned to literature values.** For example, we do not tune impact to the square-root law; literature
  values are used only as diagnostics.
* **No fill-specific parameters.** Nothing in the model is fitted to fills or to tactic costs; everything is fitted to
  order flow. Relaxing this rule is an open decision for the user (Section 10, direction 1).
* **Frozen tests.** Every confirmatory test was written down and hashed (protocol, stock list, code) before its data
  were extracted. It was analysed once, and every change after the freeze was logged with a time.
* Test stocks are chosen by name before any of their data are read. Once a set has been analysed, it becomes
  development data.
* Failures are reported with the same care as successes.

---

## 2. Data

### 2.1 Source

**Nasdaq TotalView-ITCH 5.0, public sample days.** These contain every displayed order, cancellation, replacement and
execution, with nanosecond time stamps.

* **20 raw days ingested** (11.4 billion messages). Each day is replayed from its first message through our own
  matching engine.
* **Engine check.** On 491 symbol-days, the rebuilt book after each of 751.8 million messages equals the book of an
  independent implementation.

**Study days.** We use 19 full study days in two periods ("eras"), plus 3 later days:

| Era | Days |
|---|---|
| 2019–21 (A), 11 days | 30 Jan, 27 Mar, 30 May, 30 Jul, 30 Aug, 18 Oct and 30 Oct 2019; 30 Dec 2019; 30 Jan 2020; 13 Jul and 13 Aug 2021 |
| 2025–26 (C), 8 full days | 8–12 Dec 2025; 15 and 18 May 2026; 12 Jun 2026 (28 Nov 2025 is a half day and is excluded from the screens) |
| Later days | 16, 17 and 18 Dec 2025, used for "later-day" tests; downloaded on 10 Dec 2026 |

**Conventions.**
* All statistics use 09:45–15:45.
* A *stock-era* is one stock in one era. Parameters are never pooled across eras.
* The eras differ strongly. In 2025–26 a large-tick stock such as NVDA carries an order of magnitude more messages
  than in 2019–21. Books range from one-tick books (INTC) to books with a mean spread above 60 ticks (AMZN and GOOG
  before their share splits).
* **Exploratory venues.** BX and PSX days were replayed through the same engine (384 symbol-days, all clean).

### 2.2 Stock sets, in the order they were used

| Set | Stocks | Used for | Status now |
|---|---|---|---|
| Development | 4: AMD, MSFT, INTC, NVDA (two large-tick, two small-tick in 2019–21) | building every model component | development |
| First confirmation (10 Dec) | 20: AAPL, ADBE, AMZN, AVGO, CMCSA, COST, CSCO, EA, FB/META, GOOG, MU, NFLX, PEP, PFE, PYPL, QCOM, SBUX, T, TSLA, VZ | pre-registered confirmation; it revealed the runaway-spread failure, which was then fixed on these stocks | development |
| Sealed (frozen 19 Dec) | 24: CSX, EBAY, EXC, MDLZ, GILD, MNST, FAST, XEL, AMAT, ADI, TXN, AMGN, PAYX, ROST, MAR, MCHP, IDXX, ISRG, REGN, VRTX, INTU, LRCX, KLAC, ORLY; stress stock BKNG, reported apart | the paper's sealed realism test; then the first ranking test | development |
| The eight costly-comparison stocks | CSX, EBAY, MDLZ, GILD, AMAT, TXN, REGN, INTU (subset of the sealed set) | neural and agent-based baselines | development |
| Fresh 32 (frozen 23 Dec) | ADP, ADSK, BIIB, CDNS, CHTR, CPRT, CTAS, CTSH, DLTR, ILMN, LULU, NTES, ODFL, PCAR, SIRI, SNPS, VRSK, WDAY, XRAY, ALGN, ASML, NXPI, MRVL, ON, TTWO, EXPE, INCY, JD, KHC, DXCM, AKAM, CHKP | second ranking test with strong baselines | development (8 of them were used to develop the hybrids) |
| **Fresh 16 (frozen 24 Dec)** | AAL, HBAN, NWSA, FITB, LKQ, NTAP, CHRW, TSCO, STX, TMUS, VRSN, ULTA, POOL, MELI, JBHT, ZBRA | reserved for a test of an adopted hybrid | **extracted but never read: still usable for a confirmatory test** |
| **Stress days (never downloaded)** | BX 28 Dec 2018, BX 2 Mar 2020, PSX 28 Dec 2018 | reserved for a final stress test | **sealed** |

**What is not unseen.** The sealed and fresh stocks are new, but the calendar days are not: the same 19 days were
used, through other stocks, in development. A market-wide effect of a given day is therefore shared. No further full
Nasdaq day is publicly available, so a test on days that are both new and full-depth needs bought data (Databento
XNAS.ITCH or LOBSTER).

### 2.3 Empirical facts found in the data (these shaped the model)

* **Priority.** Strict price–time (FIFO) priority explains 98.2 % of executions on Nasdaq and 99.8–100 % on BX.
  PSX was pro-rata by size until 1 Nov 2019: its FIFO share is 0.86–0.92 on the days before that date and 0.97–0.99
  after.
* **Hidden liquidity.** Hidden executions are 19–35 % of volume (4 stock-days, 8 Dec 2025). Hidden orders at the
  displayed touch cannot be represented from public data.
* **Cancellation at the best.** Orders at the best price are cancelled one to two orders of magnitude faster than
  orders of the same age elsewhere. A one-minute-old order is cancelled at 0.05–0.14 per second at the best and at
  0.0003–0.003 per second elsewhere.
* **Replacements depend on location.** One tick behind the best, 34–43 % of cancellations are replacements, and
  91–97 % of those move onto the best. At the best, fewer than 1 % are.
* **Gaps.** On one-tick books, 74–81 % of gaps are opened by trades, and they are refilled from the aggressor side
  within about 0.1 ms. A new level gets about 12 joiners within 1 ms.
* **Levels are traded away.** Real price levels are emptied by market orders 33–37 % of the time; in our early
  simulator, only 15–16 %.
* **Market orders read the queue.** The share of market orders that clear the best level falls steeply with the
  size of the queue, in every stock-era. Real market orders hit thin queues.
* **Wide spreads.** The wider the spread, the more orders are placed inside it. The improvement grows with the
  spread, but less than proportionally (roughly 0.1–0.3 of the spread from 10 to 200 ticks), and many orders still
  improve by one tick.
* **No long-lived restoring force.** Market orders on both sides speed up by 20–60 % when the price is displaced from
  its recent average. Trading against a 30-second move exceeds trading with it by a median of 13 %, but against a
  10-minute move there is no pull back (median −2 %). Public order flow therefore shows no trace of the latent
  liquidity that would explain concave, decaying impact.
* **Naive fill rules are wrong.** On small-tick names the "touch" fill rule fills about twice too often. On INTC the
  "trade-through" rule fills about three times too rarely.

---

## 3. What was built (software)

Everything is in the repository `mscl_v2/`: a Rust core with Python bindings.

* **Matching engine.**
  * Every order, with price–time priority, partial and full cancellation, replacement with loss of priority, hidden
    orders and immediate-or-cancel orders.
  * Speed per core: 3–4 million messages per second when matching, 5–10 million when replaying.
  * Bitwise deterministic across machines.
* **Event kernel.** Latency model, market-data publisher (full depth or top of book), and a counter-based random
  number generator compatible with NumPy, giving common random numbers across runs.
* **Python bindings, logs and manifests.** Arrow event logs, plus run manifests with configuration hashes.
* **ITCH tools.** Ingestion, replay with integrity checks, and LOBSTER-format export.
* **Flow observer and metrics.** One implementation reads real and simulated event streams alike, which guarantees
  that both are measured the same way.
* **Strategy layer.**
  * Accounts, fees and risk limits.
  * An information firewall, checked by an audit with canary orders. It found and fixed two leaks: a global report
    sequence number and a shared order-id counter.
  * A Gymnasium adapter for reinforcement learning.
* **Fork and warm start.** One warm pass over a real day, then forks from the real book at any entry time. This is
  what makes the ranking test affordable.
* **Exact-queue replay of a hypothetical order.** The model-free reference for fills and tactic costs.
* **External-background interface.** A neural generator (the transformer) can drive the same engine and see the
  strategy's own orders.
* **Tests.** Over 100 Rust and about 100 Python tests at the end of the strategy-layer stage, including mutation
  checks.

---

## 4. The simulator (the paper model)

The order flow is a state-dependent marked point process that generates orders from the state of the order-level
book. A strategy's orders enter the same queues, and nothing in the order flow can tell whose order it reacts to.

1. **Arrivals: limit, market and hidden orders on each side.**
   * Intensity: λ_e(t) = s_e(t) · μ_e(x_t) + Σ over past events of Σ_{k=1..6} α_{ee'k} · ω_k · e^{−ω_k (t − t_j)}.
     * μ_e(x) is the queue-reactive baseline over 175 book states: six spread classes by five quintile classes of
       each best queue, plus one-sided books.
     * s_e(t) is the seasonality, in five-minute bins.
     * The six excitation scales ω_k run from 1 to 10⁵ per second, so delays from 10 µs to 1 s.
   * Baseline and excitation are estimated jointly by EM, accelerated by squared extrapolation (SQUAREM).
2. **Cancellations: each order has its own hazard.**
   * Behind the best: h_P(age | birth class) · g(distance).
   * At the best: h_B(age | class) · r_p(queue position × imbalance) · r_s(queue size).
   * Plus a reactive part that depends on the move of the best price since the order's birth.
   * Ages fall into 44 log classes from 1 µs to 10^4.5 s.
   * Planned and reactive hazards are separated by EM on exact exposures.
   * Hazards are shrunk to class-pooled values by a Gamma prior of **capped** weight (Section 6.2).
3. **Replacements.** Location-dependent probabilities of being a replacement and of where it lands.
4. **Queue-sized market orders.** Each market order's size is drawn from the training days' distribution of the
   *fraction of the queue taken*, by queue class.
5. **Refill.** On stocks whose training mean spread is below 1.5 ticks, a gap is refilled with the measured
   probability, side and delay.
6. **Wide-spread law.**
   * The excitation window slides with the spread.
   * Above s₀ = 50 ticks, the odds of placing inside the spread are multiplied by (s/s₀)^β.
   * With probability w, the inside distance is stretched by s/s₀.
   * w and β are maximum-likelihood estimates per side. The variant was chosen on the held-out likelihood of real
     orders.
7. **Simulation.** Exact, with no time step; excitation by its branching representation.

**Fitting.** Each test day is fitted on the other days of the same stock-era (leave one day out), or on one half of
the days (two-fold "half fits", used whenever a baseline is costly to train).

**Optional layers, not in the paper model:**
* *Agents.* Metaorder executors and inventory-averse (GLFT) market makers, calibrated by CMA-ES on 13 book moments.
* *Price memory.* The latent-liquidity probe of Section 6.6.

**The "ours" of the second ranking test** adds join-rate multipliers by level age: eight bins from 1 ms to 10 s,
fitted by two damped steps of indirect inference on joins per second of exposure.

---

## 5. How we measure

* **Book error J.**
  * For each test day d and statistic m, z_dm = (mean of 2 simulated seeds − real) / σ_m, where σ_m is the
    standard deviation of the statistic across real days. Then J = mean over d and m of z².
  * Thirteen statistics: limit-order, cancellation and market-order rates on each side; median size of each best
    queue; mean spread; trade-sign autocorrelation at lags 1 and 10; number of mid-price changes; and one-minute
    realised variance.
  * **Scale:** another real day scores 2 in expectation. A perfect simulator with 2 seeds would score 1.5, and the
    unattainable "true mean" forecast scores 1.
* **Distribution checks.** Fourteen whole distributions (for example waiting times, order sizes, book shape and
  survival). For each, we report the share of test days whose distance to the real day lies inside the 90 % band of
  real-to-real distances.
* **Fill test.**
  * At 3,000 random times per day we place a hypothetical limit order: buy or sell; one lot, the median size or five
    times it; at the best, one tick behind it, or inside a wide spread.
  * The reference is the exact-queue replay. The simulator starts from the real book at that time and runs 8 times.
  * Measure: the share of orders filled within 1, 10 and 60 s.
* **Large-scale fill test (development).** Five fill metrics over a grid of fine cells (placement × size × queue
  ahead × horizon). A cell passes if the simulator is inside the real day-to-day band.
* **Impact probe.**
  * A probe buys or sells φV shares over 30 minutes from 10:30 (V = the day's volume).
  * It is paired with a "dry twin" on the same random numbers in which the probe does nothing; the difference of
    the two mid prices is the impact.
  * We fit log(mean I/σ) = log Y + δ log φ.
* **Flow response.** Regression of the mid change on signed market-order volume in 1-, 5- and 30-minute windows, on
  real and on simulated days.
* **Ranking test** (Section 6.9).
  * Ten tactics for one 100-share child order, 104 entry times per stock-day, the real arm = exact-queue replay.
  * Metrics:
    * Spearman ρ between simulated and real mean tactic costs;
    * PDE, the RMS error over the 45 tactic pairs of the error in the cost *difference*, in bp (a common shift does
      not count);
    * regret of the simulator's chosen tactic (0 = the real best, 1 = a random pick).
  * Claim rule:
    * P1: mean ρ has a 95 % interval above 0;
    * P2 and P3: ρ and PDE are better than every baseline, with Holm p < 0.05 and an interval excluding 0;
    * P4: mean regret has an interval below 0.5.

**Statistics.** The unit is the stock (log J averaged over its two eras). Tests are one-sided Wilcoxon signed-rank
tests with Holm's correction. Intervals are bootstrap intervals of the median ratio of J.

---

## 6. Every approach, in the order it was tried

Each entry gives what we tried, why, what happened and whether it was kept.

### 6.1 Foundation and engine (1–2 Dec)

* 34 design documents: requirements, literature survey, mechanics, models, protocol and validation checklist.
* Rust engine, kernel, bindings, logs and ITCH replay (Section 3), all verified.
  * The Rust engine equals the Python reference engine on 1.9 million messages.
  * 0 mismatches on the full replay check.
  * 10⁸-message fuzz test.
* **Kept.** This infrastructure is solid and reusable.

### 6.2 The order-flow model ladder (2–9 Dec, development stocks)

Each step was screened on held-out days, both by likelihood and by closed-loop book statistics.

| # | Approach | Why | Result | Kept? |
|---|---|---|---|---|
| 1 | **Poisson** (constant rates) | simplest baseline | Fails inter-arrival times and order lifetimes everywhere, and sweeps and cancel position in most cells. Parameter recovery on synthetic data passes. | baseline only |
| 2 | **Queue-reactive (QR)**: rates by book state, seasonality, age-based cancels, replace marks | state dependence (Huang–Lehalle–Rosenbaum) | Held-out log-likelihood +0.70 to +2.65 nats per event over Poisson in all 8 stock-eras. Fixes lifetimes and most sweeps. **But** best queues are too long in closed loop, and cancel position fails everywhere (cancels too far back). | baseline |
| 3 | **Stratified cancel hazards** (separate hazard at the best, with queue-position, imbalance and size covariates; distance behind the best) | real cancels depend on location | The distance term improves held-out likelihood in every cell (small gains); the at-best covariates add about nothing in likelihood. Alone, without excitation, it is unstable on one-tick stocks (the bid moves 120–170 times per minute, against 8.8 real). | **kept** |
| 4 | **+ Hawkes excitation** (6 scales, joint EM) | clustering, sign memory | +2.8 to +4.1 nats per event over step 3 in all cells. Fixes cancel position. Closed-loop activity is still off, by cell, 0.84–1.9× real for adds and 0.88–2.6× for market orders. | **kept** |
| 5 | **Location-dependent replacements** | real replacements depend on location (Section 2.3) | Best screen pass rate (0.771). | **kept** |
| 6 | **Capped Gamma prior on hazards** | the uncapped prior added about 10⁴ pseudo-cancels at sub-ms ages: on synthetic data the top behind-best cells were recovered at 0.34–0.78 of truth | The capped prior recovers within ±5 %. It wins held-out cancel likelihood in 6 of 8 stock-eras; the cap weight is chosen per stock-era by cross-validation. | **kept** |
| 7 | **Refill** of trade-opened gaps (latent race, own hazard class) | real gaps close within 0.1 ms; simulated ones took 150–300 ms, which made the price too mean-reverting | Closed-loop J on INTC 2019–21: 4.77 → 2.48. | **kept, one-tick books only** |
| 8 | **Joiner burst** at new levels | new real levels get about 12 joiners in 1 ms | Levels became too sticky (INTC 2.48 → 3.23). | rejected |
| 9 | **Hit burst** at new levels | about 0.45 opposing market orders in 10 ms at real new levels | Levels too sticky; mid changes far too few. | rejected |
| 10 | **Agent layer**: metaorder executors plus GLFT market makers, CMA-ES on 13 moments; market-maker anchors estimated from data | the residual volatility deficit (−3 to −7 sd) was unchanged by every background variant | Held-out J lower in 6 of 8 stock-eras in the first round (for example INTC 2019–21 20.86 → 3.35). After the background was improved, 5 of 8 (mean 3.24 → 3.04). **But** most fits sit at their bounds, and on synthetic data **no parameter strictly inside its bounds is recovered** (misses of 1.7–12×). | development only (see 6.4) |
| 11 | **Impact probe** of the best configuration | RQ3 | **The square-root law fails.** With agents, δ 0.78 and Y 15, with 81 % of the peak still present after 60 min. Background alone, δ 0.92, Y 13, no decay. Correct up to about 1 % participation. (An earlier estimator, fitted only on positive impacts, was biased and was fixed.) | negative result |
| 12 | **Level-age multipliers** on joins and on cancels at the best | the simulator created levels that were cancelled before anyone joined (55 % of new levels, against 5–10 % real) | It either killed levels or produced too few. | rejected |
| 13 | **State-modulated excitation** (excitation strength depends on book state) | 65 % of events are excitation children, and they are state-blind | Unconstrained, it explodes (local branching radius 1.47 on AMD). With a cap, it is partly right on INTC, but cancel-driven level deaths are unchanged. | not adopted |
| 14 | **Market-order rate depends on the queue** | real market orders hit about 3 per second at queues under 100 shares, against 0.1 at 1–2k; the simulator was flat | Better in-sample likelihood, **worse** closed-loop J (INTC 0.89 → 0.96, AMD 1.02 → 1.29). The same-side self-excitation was absorbed. | not adopted |

**Stage close (9 Dec).**
* On synthetic data, the background's point estimates are within about 1 % of the truth, but its intervals are too
  narrow.
* The agents are not identified.
* Selected configuration: mean held-out J 2.84 against 4.43 for the background alone (optimistic by selection).
* 0 runaway windows.
* The user closed the stage as "passed with documented failures".

### 6.3 Strategy layer and the large fill test (9–10 Dec, development)

* **Large fill test.** 76 development stock-days, 7.48 million plus 1.82 million runs, 1,212 CPU-hours.
  * **31 % of cells pass** (3,024 of 9,630).
  * Failures are mostly under-fill (1,049 cells under against 490 over).
  * On the main fill metric, the background alone beat the configuration with agents.
  * How far the queue ahead advances matches the real value (0.37 against 0.37).
* **Diagnosis** of the under-fill.
  * Simulated queues are not traded down to their end: the real queue ahead ends by a trade twice as often (0.093
    against 0.044; 2019–21, 1 s).
  * Without our order, the simulated price is symmetric. With it, moves toward the order halve: a resting order that
    never cancels blocks the "cancel ending" of the queue.
  * Not a replay artefact, not the starting queue, not the agents.
* **Fix: queue-sized market orders** (Section 4, item 4), fitted on order flow only.
  * Background held-out J falls in all 8 stock-eras (4.43 → 3.27); with agents, it wins in 6 of 8.
  * Fill-test passes rise to **36 %** (3,449 of 9,630). Under-fill disappears (771 under, 721 over), and about 40 % of
    the 2019–21 first-second fill gap closes (0.049 → 0.073, against 0.110 real).
  * AMD and MSFT in 2025–26 now over-fill.
  * **Kept.**

### 6.4 First pre-registered confirmation (10 Dec; 20 new stocks and 3 later days)

* **New stocks (40 stock-eras): 5 of 6 tests confirmed.**
  * State dependence and excitation each beat the model before them in 40 of 40.
  * Our order flow beats Poisson in 34 of 40 and queue-reactive in 36 of 40.
  * Queue-sized market orders help in 35 of 40.
  * Median J: Poisson 11.15, queue-reactive 13.77, ours 2.51.
* **Agents not confirmed** on new stocks: 23 of 40, Holm p = 0.14. They were confirmed on the later days (17 of 24,
  p = 0.006). **The agents were dropped from the model.**
* **Later days: 6 of 6 confirmed** (median J: Poisson 21.62, queue-reactive 22.71, ours 3.22).
* **A failure the tests did not show: runaway spreads.** 7 of 40 new stock-eras ran away (J > 100). All are
  wide-spread books without refill (7 of the 27 such books, against 0 of 13 narrow ones).
* **Fill test on the later days:** 26 % of cells pass, matching the 27 % of the development 2025–26 days.

### 6.5 Runaway-spread repair (19 Dec; on the first-confirmation stocks, which became development data)

* **Two causes.**
  1. Excitation was counted only within 200 ticks of the opposite best. Beyond that, activity collapsed: on AMZN
     2019–21, about 200,000 adds fell to 27,000.
  2. Placement did not depend on the spread above 50 ticks, so a wide spread had no restoring force and diffused.
* **Fix.** A sliding window plus the wide-spread law (Section 4, item 6). The variant was chosen on the held-out
  likelihood of real orders: the mixture beat the fixed law on every stock-era with more than 50 held-out
  wide-spread adds.
* **Result.** J > 100 in 4 → 0 of 40 stock-eras; the maximum J fell from 4×10⁷ to 11.7. **Kept.**

### 6.6 Latent liquidity: can it be learned from public order flow? (19 Dec)

* **Test.** Arrival rates as a function of the price's distance from its own 30-second and 10-minute averages,
  beyond what book state and excitation explain, scored on held-out days.
* **Result.** The effect is real (held-out likelihood up in 47 of 48 stock-eras), but both sides speed up together,
  and at 10 minutes there is no pull back (Section 2.3).
* **In the simulator.** It leaves impact unchanged and raises J on all 24 development stocks (1.3×). **Not adopted.**
* **Conclusion.** Latent orders are not in the book. A simulator that adds them must take their size from impact
  data, and can then no longer be tested on impact.

### 6.7 Paper: sealed realism test (frozen 19 Dec 16:49 IST, analysed once 21 Dec 06:28 IST)

* **Baselines.**
  * Poisson.
  * Queue-reactive. Order-level cancellation by age makes it stronger than the published model.
  * A recurrent (GRU) event generator, 4.2 M parameters, trained per stock-era and fold.
  * ABIDES RMSC04, both as published and after a search over 128 configurations of nine agent parameters.
* **Results.** All five primary tests favour our model after Holm's correction (Section 7.1).
* **The stability criterion fails** on KLAC 2025–26: the simulated spread reaches millions of ticks in every run.
  The real KLAC spread exceeds 200 ticks a quarter of the time, beyond the estimators' window. Queue-reactive runs
  away there too.
* **The repair generalises below that range.** The recipe before the repair has J > 100 in 13 of 48 sealed
  stock-eras; the repaired model in 1.

### 6.8 Stronger baselines (21 Dec; post hoc, each frozen before its own sealed runs)

* **Hawkes queue-reactive.** Our excitation and age hazards, but without our further cancellation covariates,
  queue-sized market orders, refill or the wide-spread law. All 24 stocks.
* **Pretrained transformer.**
  * Decoder-only, 87.2 M parameters (ALiBi, RMSNorm, SwiGLU).
  * Pretrained on 119.5 M events of the 24 development stocks; held-out loss 5.08 nats per event, against 5.20 for
    a 26 M model.
  * Fine-tuned per stock-era and half. Eight stocks.
* **ABIDES tuned by CMA-ES.**
  * Up to 100,000 noise and 2,000 value agents, 12 free parameters, twice the random search's budget.
  * A latency model rebuilt so that large markets fit in memory.
  * Eight stocks.
* Results are in Section 7.2. All three are still beaten, but the margin falls from 4–16× to 2.3–2.4× for the
  Hawkes model and the transformer.

### 6.9 First ranking test (22 Dec; the 24 sealed stocks)

* **Design pivot during development.** We first tried to rank whole-order schedules (TWAP, Almgren–Chriss, POV,
  passive, hybrid) at 1 % of 30 minutes' volume.
  * At that size, the market's true reaction (0.5–1.8 bp by the square-root law) is as large as the differences
    between schedules.
  * The replay has no reaction at all.
  * Our model over-reacts, charging 3–5 bp extra on sliced market orders. Queue-reactive and Poisson matched the
    replay only because they barely move the price (their 30-minute moves are about one fifth of real).
  * **No ranking claim is possible for schedules with public data.** We switched to single child orders.
* **Tactics** (one 100-share child order, both sides; at the deadline, whatever is left is cancelled and crossed):
  * cross the spread at once;
  * join the best and reprice, crossing after 10, 30 or 120 s;
  * rest at the entry best without repricing, 30 or 120 s;
  * rest one tick behind the best, 30 or 120 s;
  * rest one tick inside the spread, 30 s;
  * rest at the best but cross when the top-of-book imbalance turns against the order, 30 s.
* **Development pilot** (76 stock-days). All simulators rank alike (ρ 0.55–0.62); another real day does better (0.76).
* **Sealed result.** The claim is not supported (Section 7.4).
* **The passive bias is found.** All simulators make resting orders 1–2 bp too cheap relative to crossing.
  Entry by entry, simulated and real costs correlate at 0.94 for crossing but only 0.05–0.35 for resting tactics.

### 6.10 Passive-bias fix (22 Dec; protocol frozen 19:49 IST; confirmed on the 20 first-confirmation stocks)

* **Diagnosis** (development stocks). The simulated short-term price is too calm and too mean-reverting: the 1-s
  variance ratio is 0.60, against 0.99 real. Resting orders are filled by a price that comes back.
* **Candidates.** Only existing components, fitted on order flow (development stocks, 66 stock-days):

| Candidate | J (paper model 3.125) | Variance ratio 1 s (real 0.99) | ρ | PDE (bp) | Cross-minus-rest gap error (bp) |
|---|---|---|---|---|---|
| paper model | 3.125 | 0.60 | 0.60 | 0.52 | +0.75 |
| follow covariate (rates depend on the last mid move) | 3.087 | 0.61 | not run (price paths unchanged) | – | – |
| refill on every stock | 2.968 | 0.64 | 0.59 | 0.41 | +0.57 |
| level burst with hits | 3.946 | 0.75 | 0.58 | 0.48 | +0.70 |
| follow + refill + burst | 3.904 | 0.80 | 0.53 | 0.39 | +0.52 |
| slow memory (Hawkes decays extended to 100 s) | 3.127 | 0.53 | 0.65 | 0.46 | +0.62 |
| **slow memory + refill (selected)** | **2.945** | 0.61 | 0.61 | **0.37** | **+0.50** |

* **Confirmation** (20 stocks, analysed once).
  * Confirmed by its pre-set rule: the gap error falls 0.61 → 0.34 bp (44 % removed, 19 of 21 tickers); PDE falls
    0.49 → 0.36 (21 of 21).
  * **But** the bias is not removed, the ranking gets worse (ρ 0.75 → 0.68, lower on 19 of 21) and the book gets
    worse (J 3.13 → 3.90).
* **Not adopted.** The price paths were never improved: the fix treats the symptom.

### 6.11 Second ranking test (frozen 23 Dec 11:01 IST, analysed once 24 Dec ~06:20 IST; the 32 fresh stocks)

* **One model change allowed**, by a rule written before any candidate result: lower PDE on most development units,
  ρ no more than 0.02 lower, J no more than 5 % higher.
  * Adopted: **join rates by level age.** PDE 0.519 → 0.494, ρ 0.579 → 0.591, J +1 %; the resting bias shrinks
    by about 7 %.
* **Arms.** All are trained on the same two-fold halves:
  * ours;
  * the pretrained transformer driving our engine, which sees the strategy's own orders as tokens;
  * Hawkes queue-reactive;
  * queue-reactive;
  * Poisson.

  Another real day is the practitioner's reference.
* **A second hypothesis (H2) was pre-registered:** the transformer ranks better than each parametric arm.
* **Result.** The claim is not supported, and H2 holds only for PDE (Section 7.4). 608 stock-days, 63,232 entries,
  no crash.

### 6.12 Hybrid engines (24–25 Dec; development only, on 8 of the 32 fresh stocks)

* **Idea.** On those stocks, ours fills resting orders far too often (join for 30 s: 0.56 against 0.36 real; one tick
  behind for 120 s: 0.67 against 0.33). The transformer's fill shares are close to real. So: one engine that takes
  each part from the model that gets it right.
* **Adoption rule, written before any result:**
  * PDE below ours on at least 6 of 8 stocks;
  * mean ρ no more than 0.02 below ours;
  * at most 1 % of runs crashing.

  Only an adopted design would be tested, on the 16 reserved stocks.

| Design | What it does | Result (152 development stock-days) | Adopted? |
|---|---|---|---|
| **1** | Our engine places and cancels limit orders; its market orders are off; the transformer supplies market orders. Each drawn market order is kept with one global probability a = 0.5 (chosen on order flow only) to break the feedback loop between the two generators. | PDE 1.37 → 0.87 bp (8/8 stocks); resting bias −61 %; **ρ 0.82 against 0.885**; regret 0.16 against 0.09 | no |
| **2** | Design 1, and the transformer also supplies cancellations at the same-side best (ours off there); thinning (0.5, 1.0) | PDE 1.04 (7/8); bias −35 %; **ρ 0.81** | no |
| **1, 8 runs per entry** | The two-run ranking was noisy (the tactic orders from two seeds agree at 0.81, ours at 0.97), so a third rule was written: same design and thresholds, 8 runs. 632,320 hybrid runs, 0 crashes. | ρ 0.852 against 0.883 (−0.031, CI −0.070 to +0.007; hybrid better on 2/8); PDE 0.72 against 1.28 (7/8); bias −58 %. Half of the gap was noise; the rest remains. | no |

* **Reading.** Moving resting costs toward the transformer's also moved the ranking toward the transformer's (which
  is worse). Who cancels at the best is not what costs the ranking.
* By the rule, no further candidate may be tried on these development days.

### 6.13 Live intraday twin (21–22 Dec; separate programme on top of the frozen paper model)

* **Goal.** Re-fit to the session every half hour, simulate the next 30–60 minutes under scenarios, and score the
  forecast against what the market then did. Strategies: market making and large-order execution.
* **Headroom (real data).** Half-hour deviations persist strongly (lag-1 correlation about 0.8 for rates, spread and
  best sizes). A plain persistence forecast already beats the simulator run forward (median J 0.31 against 1.8).
* **Approaches tried.**
  1. *Scaling each event class separately to the session.* Failed: the response was only 0.3–0.5 and the spread blew
     up.
  2. *Business time* (all time-based parameters × m). It works: the response is about 1, the book is stable, and
     J against the static twin falls by 0.26 [0.10, 0.41].
  3. *Impact overlay*, three rounds, each judged by a rule fixed before its results.
     * Round 1, an overlay alone: Y 7–9.
     * Rounds 2 and 3, with refill and no-excitation options: the sign of the reaction is set by an unidentified
       latent refill.
     * All three fail their rules. We therefore ship an **imposed** square-root propagator on the dry book, labelled
       as calibrated, not tested.
  4. *Assimilating twin*: four knobs (clock, market orders, inside placement, order size), damped least squares on
     the last half hour's error. Four designs were judged by a rule fixed before the fourth result. Mean J
     difference against the static twin:

     | Design | J | Jb (targeted) | Jn (not targeted) | Outcome |
     |---|---|---|---|---|
     | First | −0.24 | −0.35 | +0.28 | eligible, selected |
     | Second (market-order knob scales all children; volatility targets) | +0.04 | +0.86* | −0.03 | spread runaway |
     | Third (time-of-day error profile) | +0.09 | +1.06* | +2.34* | killed sign memory and volatility |
     | Fourth (knob scales only the immigrants of market-order cascades) | −0.31 | +0.23 | +1.01* | worse on sign memory and volatility |

     \* significantly worse. **Every design loses to persistence** (first design J +1.60).
* **Sealed test on the 24 paper stocks** (all endpoints run once).
  * Forecast, the primary endpoint: **fails.** The targeted statistics improve (Jb −3.33), the untargeted ones get
    worse (Jn +0.62), and the twin loses to persistence (J +1.12).
  * Passive fills: **fail** (+0.023).
  * Scenarios: **none realistic.** "Quiet", the only one that passed on development, did not replicate.
  * Execution: the drift bands are **calibrated**: real half hours fall inside the 50 % and 90 % bands 49 % and 87 % of
    the time, within the rule's ranges. The cost forecast is worse than persistence.
  * Market making: margins are below the simulated adverse-selection gap (1.6–1.8 bp) in every arm.
  * BKNG is worse in the twin.
* **Lesson.** The knobs that fix the rates and the book move the price-change rate, the sign memory and the
  volatility away from real. The model cannot match market-order rate, volatility and sign memory of a half hour at
  the same time.

### 6.14 Paper rewrite (25 Dec)

* Framing only; no new results.
* The paper is now built around two sealed tests (realism and decisions) and the finding "book realism ≠ decision
  realism".
* Abstract cut from about 520 to about 230 words; new introduction with a headline figure; expanded related work;
  hybrids moved to Appendix F; new conclusion.
* 29 pages.

---

## 7. Consolidated results tables

### 7.1 Sealed realism test (24 sealed stocks, 48 stock-eras; leave-one-day-out fits)

| Model | Median J | Worst J | J > 100 | Error ratio vs ours [95 %] | Ours better | p |
|---|---|---|---|---|---|---|
| **Ours** | **2.49** | 3×10⁸ (KLAC 2025–26) | 1/48 | | | |
| Ours before the spread repair | 3.79 | 3×10⁹ | 13/48 | 1.1 [1.0, 20.1] | 17/24 | <0.001 (not pre-registered) |
| Queue-reactive | 12.6 | 1×10⁷ | 3/48 | 5.2 [4.2, 6.4] | 23/24 | <0.001 (Holm) |
| Poisson | 9.80 | 119.9 | 3/48 | 4.0 [3.3, 5.9] | 23/24 | <0.001 (Holm) |
| Later days, 16–18 Dec 2025: ours / queue-reactive | 4.10 / 23.7 | | 1/24, 2/24 | 6.7 [4.2, 11.0] | 22/24 | <0.001 (Holm) |

* By era: median J 1.74 in 2019–21 and 5.19 in 2025–26. In 2025–26 the model produces too few limit orders and
  cancellations, by about 2 day-to-day deviations.
* 17 of 48 stock-eras are at J ≤ 2, and 34 at J ≤ 4.

### 7.2 Costly and stronger baselines (sealed stocks)

| Baseline | Stocks | Median J (ours) | Ratio vs ours [95 %] | Ours better | Holm p |
|---|---|---|---|---|---|
| Recurrent generator, half fits | 8 | 37.7 (2.48) | 10.6 [9.3, 25.5] | 8/8 | 0.008 |
| ABIDES, best of 128 random configurations | 8 | 38.6 (2.48) | 16.1 [11.6, 21.9] | 8/8 | 0.008 |
| ABIDES as published (not pre-registered) | 8 | 39.5 | 15.2 [12.1, 20.8] | 8/8 | 0.004 (uncorrected) |
| *Added after the sealed run (post hoc):* | | | | | |
| Hawkes queue-reactive | 24 | 6.58 (2.49) | 2.3 [1.9, 3.1] | 23/24 | <0.001 |
| Pretrained transformer, 87 M | 8 | 6.24 (2.48) | 2.4 [1.7, 3.4] | 8/8 | 0.008 |
| ABIDES tuned by CMA-ES | 8 | 29.7 (2.48) | 12.6 [4.0, 20.1] | 8/8 | 0.008 |

**How each baseline fails.**
* *Recurrent generator.* Queues far too long, so the price moves too rarely; no runs of same-sign trades.
* *ABIDES.* Order rates are set by the numbers of agents: far too few limit orders and cancellations, no sign memory.
* *Hawkes queue-reactive.* Runs away on 9 of 48 wide-spread stock-eras; otherwise queues are too long and
  volatility too low.
* *Transformer.* Rates as good as ours, but its book is worse (queues too long, too little sign memory).

### 7.3 Where our error is, ablations, fills, impact

* **By statistic** (sealed stocks).
  * Within the distance of another real day on 10 of 13 statistics.
  * Volatility too low (median z −0.9 in 2019–21, −1.3 in 2025–26).
  * Lag-1 sign memory is off.
  * In 2025–26, too few limit orders and cancellations.
* **Sensitivity** (exploratory). Against Poisson, much of the margin comes from sign memory. Without it, ours is
  better on 17 of 24 stocks by only 1.2×; on the six rate statistics alone, Poisson is better on 23 of 24.
* **Distributions** (share of days inside the real band): ours 71 %, queue-reactive 60 %, Poisson 54 %; a real day
  is at 90 % by construction.
  * Weak spots: waiting times (4 %; nobody reproduces microsecond bursts), placement by spread (44 %), levels
    consumed by a market order (51 %) and order sizes (52 %).
* **Ablations** (development stocks; J of the changed model divided by J of the full model):

  | Change | Ratio | Full model better on |
  |---|---|---|
  | No excitation | 3.9× | every stock |
  | No refill on one-tick books | 3.3× (worst case J 171) | |
  | Market-order sizes that ignore the queue | 1.6× | every stock |
  | One cancellation age curve instead of two | 1.0× | 13/24 (p 0.13) |
  | Uncapped prior | 1.0× | 17/24 (p 0.006) |
  | No wide-spread law | no change below 50 ticks | (it prevents the runaways) |
  | *Added:* price memory | 1.3× worse | |

* **Fills** (sealed, 8 stocks; error at 1 / 10 / 60 s):

  | Model or rule | Error | Bias |
  |---|---|---|
  | Another real day | 0.019 / 0.067 / 0.086 | |
  | **Ours** | 0.022 / 0.092 / 0.127 | +0.006 / +0.043 / +0.086 (fills too often) |
  | Queue-reactive | 0.034 / 0.138 / 0.180 | |
  | "Trade-through" rule | 0.016 / 0.084 / 0.125 | opposite sign |
  | "Touch" rule | 0.009 / 0.030 / 0.026 (best) | it reads the future of the same day, which a simulator cannot |

* **Impact** (development, 1,872 pairs per size).
  * Correct up to about 0.03 % of daily volume.
  * Beyond that: exponent 0.85, 0.61 daily sd at 1 % of volume (about 6× the square-root scale), and no decay after
    60 minutes. Empirical studies find that a third to a half decays.
* **Flow response.** The real slope falls with the window (12.8 → 8.5 → 3.2 at 1 / 5 / 30 min). Ours stays flat
  (12.3 → 12.8 → 14.0): right at 1 minute, four times too large at 30.

### 7.4 Ranking tests

**First test** (24 sealed stocks, 456 stock-days, 47,424 entries):

| | Ours | Hawkes QR | QR | Poisson |
|---|---|---|---|---|
| ρ | 0.81 [0.74, 0.86] | 0.85 [0.81, 0.88] | 0.84 [0.81, 0.87] | 0.66 [0.60, 0.71] |
| PDE (bp) | 0.93 [0.70, 1.18] | 0.78 [0.64, 0.94] | 0.99 [0.81, 1.20] | 2.64 [1.95, 3.32] |
| Regret | 0.32 [0.24, 0.41] | 0.41 [0.34, 0.47] | 0.19 [0.12, 0.28] | 0.40 [0.33, 0.47] |

* Another real day: ρ 0.88, PDE 0.21 bp.
* The loss is concentrated on 13 large-tick stock-periods. There ours sizes the differences best (PDE 0.23 against
  0.43 and 0.48 bp) but orders the near-ties worst (ρ 0.62 against 0.72 and 0.79).

**Second test** (32 fresh stocks, 608 stock-days, 63,232 entries; same half fits for every arm):

| | Ours | Transformer | Hawkes QR | QR | Poisson |
|---|---|---|---|---|---|
| ρ | 0.88 [0.85, 0.91] | 0.76 [0.70, 0.82] | 0.90 [0.87, 0.92] | 0.87 [0.85, 0.89] | 0.67 [0.59, 0.73] |
| PDE (bp) | 1.24 [1.01, 1.47] | **0.74** [0.61, 0.87] | 1.07 [0.93, 1.23] | 1.41 [1.21, 1.62] | 5.73 [4.39, 7.10] |
| Regret | 0.24 [0.16, 0.32] | 0.19 [0.10, 0.29] | 0.37 [0.31, 0.44] | 0.09 [0.03, 0.17] | 0.51 [0.42, 0.61] |
| Book error J (median) | **2.43** | not run (2.4× ours on development) | 6.30 | 11.14 | 10.92 |

* **Rule outcome.** P1 and P4 pass. P2 fails (ties both queue-reactive models). P3 fails (worse than the Hawkes QR
  model and the transformer).
* **Resting bias.** Ours 1.0–2.6 bp too cheap; Hawkes QR 0.9–2.4; QR 1.0–3.0; Poisson 0.6–2.9. The transformer is
  within −0.05 to +0.56 bp on every tactic.
* **The transformer orders near-ties badly.** At a one-tick spread its ρ is 0.17, against 0.56–0.57 for the others.
  1.1 % of its runs hit the event cap; without the affected entries its ρ is 0.84.
* **Another real day:** ρ 0.94, PDE 0.26 bp, regret 0.03.

---

## 8. What worked

1. **An exact, fast, deterministic order-level engine** with exact-queue replay, a strategy firewall, forks and a
   Gymnasium adapter.
2. **Book realism on unseen stocks**, sealed and pre-registered: median J 2.49 against 2 for another real day,
   beating seven baselines by 2.3–16×, including a pretrained transformer and CMA-ES-tuned ABIDES.
3. **Mechanisms whose value was confirmed out of sample:**
   * state dependence;
   * multi-scale excitation (the largest single effect);
   * stratified cancellation hazards with a capped prior;
   * location-dependent replacements;
   * queue-sized market orders (confirmed on 35 of 40 new stock-eras);
   * refill on one-tick books.
4. **The runaway-spread diagnosis and repair**, which carried over to unseen stocks (13 → 1 runaway stock-eras).
5. **Passive fills closer to the replay than queue-reactive** at every horizon. The structural under-fill of the
   first fill test was found and fixed.
6. **A decision-level test design** (one child order, ten tactics, exact-queue replay, a frozen P1–P4 rule) that
   other simulators can be held to.
7. **Clear negative findings**, each useful in itself:
   * "book realism ≠ decision realism";
   * the passive-fill bias is shared by every parametric model and absent from a learned one;
   * public order flow shows no long-lived restoring force;
   * no simulator beats another real day for ranking tactics.
8. **Protocol discipline:**
   * four frozen, run-once confirmatory analyses (10 Dec, 21 Dec, 22 Dec, 24 Dec), plus the live-twin and fix
     protocols;
   * every post-freeze change logged.

## 9. What failed, and why we think it failed

| Failure | Evidence | Most likely cause |
|---|---|---|
| **Resting orders too cheap (1–2.6 bp)** | both ranking tests, all parametric models | The short-term simulated price is too calm and too mean-reverting (1-s variance ratio 0.60 against 0.99), so resting orders are filled by a price that comes back. Simulated queues also end by cancellation more often than by trades. No order-flow component we tried changes the price paths. |
| **Ranking no better than queue-reactive** | ρ 0.81 and 0.88, ties with QR | The ranking is dominated by near-ties on large-tick books. Thirteen book statistics do not constrain what happens to one resting order in its queue. |
| **Hybrids rank worse** | ρ 0.81–0.85 against 0.88 | The transformer's errors are not a common shift, so they reorder near-tied tactics. Mixing in its market orders moves the ranking toward its own (worse) ranking. Part of the gap was seed noise. |
| **Impact too large, too linear, permanent** | δ 0.85; 6× at 1 %; no decay; flat flow-response slope | Excitation plus sign memory make the price effect of flow permanent. There is no latent liquidity, and public data cannot identify it. |
| **Runaway on very wide spreads** | KLAC 2025–26, BKNG | The estimators see orders within 200 ticks of the opposite best only. |
| **Too few limit orders and cancellations in 2025–26** | z ≈ −2.2 | Not diagnosed. Candidates: the excitation share or the closed-loop activity level in the much busier 2025–26 books. |
| **Volatility too low** | median z −0.9 / −1.3 | Linked to the calm short-term price and to queues that are not traded through. |
| **Microsecond burst structure** | waiting-time distribution in band on only 4 % of days, for every model | Real messages arrive in bursts that no model reproduces. |
| **Agents not identified, not confirmed on new stocks** | synthetic recovery fails; 23 of 40 | 13 moments do not pin down 8+ agent parameters; fits sit at their bounds. |
| **Live twin loses to persistence** | sealed test | The knobs that fix rates break the second-order statistics, and a persistence forecast is a very strong baseline over half an hour. |
| **Schedules cannot be ranked** | development | No ground truth for the market's reaction at 1 % participation in public data. |

---

## 10. Directions for the next round (suggestions, not results)

Ordered by expected gain for the paper. Each suggestion says what it would take to test it without leaking.

1. **Train on fill outcomes.** This needs the user's approval, because it breaks the "no fill-specific
   parameters" rule.
   * The exact-queue replay gives the real outcome of a hypothetical small order on any day: a training signal that
     public data do provide.
   * For example: fit the depletion of the queue ahead of a resting order (trade-versus-cancel endings, conditional
     on queue position and the opposite queue) to replay outcomes on development stocks, inside the engine.
   * Test on the 16 reserved stocks with the frozen ranking rule.
   * Likely the largest gain in PDE. The risk is fitting to 100-share orders only. The rule change must be declared
     in the paper.
2. **Model the short-term persistence of the price directly.** The root cause in Section 9.
   * Options: excitation driven by mid-price changes (price-change-marked Hawkes) rather than by events alone;
     depletion races of the best queues (a Cont–de Larrard-type race calibrated to real data, not to the literature);
     or market-order intensity conditioned on the recent mid move, with the follow covariate extended beyond what
     was tried.
   * Target: 1-s variance ratio near 0.99 and a smaller cross-minus-rest gap, without raising J.
   * Development on the 80 used stocks; test on the 16 reserved ones.
3. **A better coupling of the learned model and the engine.** Rather than letting the transformer generate events
   (which needs thinning and makes its errors reorder near-ties), use it in one of these ways:
   * (a) predict only the fate of the strategy's own order (fill hazard given the history), and correct that alone;
   * (b) distil its fill hazards into the engine's rates at the best, conditional on queue position;
   * (c) use the engine for the ranking and the transformer for the sizes of the cost differences, reported
     separately.

   Any of these needs a new adoption rule written before results. Note that the rule forbids another candidate on
   the current 8 hybrid development stocks: use other development stocks.
4. **Fight the noise in the ranking metric.** Eight runs per entry removed half of the hybrid's gap. Use 8 or more
   runs per entry (and more entries) for every arm in any future test, with common random numbers. Consider
   reporting the seed-to-seed agreement of the tactic order as a ceiling.
5. **A stronger learned model.**
   * Bigger corpus: more stocks (the 80 development stocks now; other venues).
   * Queue-position features.
   * Fixes for the event-cap runs.
   * Diffusion or flow-matching event generators as further baselines.

   The transformer gets resting costs right; if it also ranked near-ties correctly it would win outright.
6. **Wide-spread estimators with a moving window**, to remove the last runaway (KLAC 2025–26, BKNG).
7. **The 2025–26 rate deficit.** Find why limit orders and cancellations are about 2 sd too few in closed loop.
   Possibly calibrate the closed-loop activity level by indirect inference on rates, which is order-flow-only.
8. **Impact.**
   * With public data, impact can only be imposed (a square-root propagator, as in the live twin) and labelled as
     calibrated.
   * A real test needs metaorder data (proprietary execution records) or a venue that labels them. If a co-author
     can obtain such data, this is the single most valuable addition.
9. **New data.**
   * Bought full-depth days (Databento XNAS.ITCH or LOBSTER) would give days that are truly unseen; at present only
     the stocks are.
   * The three sealed stress days (BX 28 Dec 2018, BX 2 Mar 2020, PSX 28 Dec 2018) are still unread, for a final
     stress test.
   * Real execution records would allow validation against live fills.
10. **Decision tests beyond one child order.**
    * Learned policies: train a policy in the simulator and evaluate it by replay, small orders only.
    * Larger orders and schedules need ground truth for the reaction (point 8).
11. **The live twin.** Use persistence for levels and the simulator only for counterfactual *differences*
    (strategy versus no strategy on the same random numbers). That is the part persistence cannot provide.

**Open decisions for the user:**
* whether fill outcomes may be used to train the model (direction 1);
* commit and push of the uncommitted work (Section 12);
* whether to buy data.

---

## 11. Rules worth keeping in any next round

* Name the test stocks before reading any of their data. Freeze the protocol, the stock list and the code hashes
  before extraction. Analyse once. Log every change after the freeze with its time.
* Write an adoption rule for each model change **before** its first result, and judge candidates on development data
  only. Once a test set has been analysed, it is development data.
* Report candidates that fail. Count how many looks a development set has had.
* Keep "another real day" as the reference in every table; it is the natural ceiling.
* Every baseline is our own implementation, with stated budgets. Say so.

---

## 12. Practical state

* **Repository:** `/home/s24124/mscl_v2`, git branch `master`, last commit `f3af895` (live twin).
  * Uncommitted: the ranking studies, the passive-bias fix, the hybrids, the 8-run look and the paper rewrite.
  * No remote yet. A push needs an empty private repository and the deploy key added with write access.
* **Disk deadline:** /home is over its soft quota. The grace period ends **Mon 28 Dec 2026, 10:37 IST**, after which
  writes to /home fail. Large outputs are in `/var/tmp/s24124/store` on the login node.
* **Compute.**
  * CPU: Slurm cluster n65 (at most 300 CPUs and 50 running jobs per user). Its working trees are under
    `/wd/users/s24124/`:
    * `mscl_v2_seal` (sealed test; read-only from now on);
    * `mscl_v2_ranktest` (first ranking test);
    * `mscl_v2_fix` and `mscl_v2_fixseal` (fix);
    * `mscl_v2_fresh` (second ranking test);
    * `mscl_v2_fresh3` (the 16 reserved stocks: extracted, unread).
  * GPU: DGX B200 MIG slices (one job per user per QOS), used for the transformer.
* **Paper:** `paper/main.tex` → `paper/main.pdf` (29 pages). Build in `paper/` with TinyTeX's `latexmk -pdf`.
  Previous version backed up in `/var/tmp/s24124/paper_before_rewrite_dec25/`.
* **Talks:** `presentation/` (full deck and a 21-slide minimal deck, from 10–12 Dec; they predate the paper results
  of 21–25 Dec).

## 13. Where to find each result

| Topic | File (in `mscl_v2/`) |
|---|---|
| Design documents (Stages 1–5) | top-level `*.md` (for example `simulator_architecture.md`, `experimental_protocol.md`, `implementation_roadmap.md`) |
| Empirical evidence | `analysis/empirical_evidence.md` |
| Engine and infrastructure (Stage 6) | `reports/stage6_increment1.md` … `5.md` |
| Order-flow ladder (Stage 7) | `reports/stage7_increment1.md` … `10.md` |
| Strategy layer and fill tests (Stage 8) | `reports/stage8_increment1.md` … `8.md` |
| First confirmation (10 Dec) | `reports/confirmation_study.md`, `runs/confirm/` |
| Paper programme log, sealed test | `reports/paper_programme.md`, `runs/paper/PREREGISTRATION.md`, `runs/paper/NOTES_AFTER_FREEZE.md`, `runs/paper/ADDENDUM_BASELINES.md` |
| Live twin | `reports/live_twin.md`, `reports/live_twin_protocol.md` |
| First ranking test | `reports/ranking_protocol.md`, `reports/ranking_study.md` (.pdf) |
| Passive-bias fix | `reports/ranking_fix_protocol.md`, `reports/ranking_fix.md` (.pdf) |
| Second ranking test | `reports/ranking2_protocol.md`, `reports/ranking2_study.md` (.pdf), `runs/rank2/FRESH_STOCKS.md` |
| Hybrids and the 8-run look | `reports/ranking3_protocol.md`, `reports/ranking3_hybrid.md` (.pdf), `runs/rank2/FRESH3_STOCKS.md` |
| Timestamped decision log of the ranking programme | `runs/rank2/NOTES.md` |
| Paper | `paper/` (`sections/*.tex`, `tables/`, `figures/`, `data/`) |
| Code | `crates/` (Rust), `python/mscl_v2/` (calibration, experiments, ranking, twin), `scripts/` (cluster and analysis) |

## 14. Glossary

**Terms.**
* **Stock-era:** one stock in one period (2019–21 or 2025–26).
* **J:** the book error of Section 5. 2 = another real day.
* **PDE:** pairwise difference error, the error in tactic cost *differences*, in bp.
* **ρ:** Spearman rank agreement of the ten tactic costs, simulated against real.
* **Regret:** cost of the tactic the simulator picks, scaled so that 0 is the real best and 1 a random pick.
* **Exact-queue replay:** a hypothetical order placed in the recorded queue, with real messages replayed against it.
* **Half fit / leave-one-day-out fit:** a model estimated on one half of the days, or on all days but the test day.
* **Resting (passive) bias:** simulated minus real cost of resting tactics; negative means "too cheap".

**Code names**, for finding files:

| Code name | Meaning |
|---|---|
| `m0` | Poisson |
| `m1` | queue-reactive |
| `m3` | Hawkes queue-reactive |
| `m3qdrktv` | the paper model |
| `m3qdrktv_ja_hf` | "ours" in the second ranking test (plus join timing, half fits) |
| `m3qdrktv_s_r` | the passive-bias fix |
| `labc` | the agent layer |
| `tfx` | the transformer arm |
| `hyb` / `hyb2` | hybrid designs 1 and 2 (`HYB_MODE=mo` / `mocb`) |
| M7 | queue-sized market orders |

## 15. Predecessor project (for context only; not compared in the paper)

Before this project, a first study (November 2026, repository `mscl_lob`, kept unchanged) tried a different design.
Learned "mechanism-space" controllers drove an aggregate executor, on Nasdaq ITCH and IEX data, and were judged by
pre-registered realism criteria for impact.

* After several repairs, the impact exponent was about 0.62–0.65 and stable across seeds, but the square-root
  amplitude was far too large (Y about 8–18).
* With an imposed square-root layer and a lasting-impact term, a model driven by the real labels passed all five
  criteria on fresh days. The learned model still failed by the pre-registered rule, mainly on the price slope late
  in the execution.
* The Nasdaq findings did not replicate on IEX, and closing the loop showed no consistent effect.

The order-level redesign described here was started because of those outcomes.
