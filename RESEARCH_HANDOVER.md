# Research handover: an order-level limit order book simulator for execution-strategy design

**Project:** MSCL v2. Repository `mscl_v2/`; this file is `mscl_v2/RESEARCH_HANDOVER.md`.
**Period covered:** 1–25 December 2026. **Written:** 26 December 2026.
**Purpose:** let a researcher who has not worked on the project continue it independently.

**How to read this document**

* **Sources.** Every number comes from a report, run log, result file or the paper in the repository (Section 10
  lists them). Where information was never recorded, the text says **not recorded**. Nothing has been re-estimated
  for this document.
* **Data.** Unless a line says otherwise, numbers are from **real Nasdaq data**: a model is estimated on some real
  days and compared with other real days. Checks on synthetic data (parameter recovery) are labelled
  **[synthetic]**.
* **Status tags** are used throughout:

| Tag | Meaning |
|---|---|
| **[CONFIRMED]** | Pre-registered test, frozen with hashes before its data were read, analysed once |
| **[POST HOC]** | Analysed on sealed data, but the protocol was written after the main sealed analysis (each part frozen before its own runs) |
| **[DEV]** | Done, on development data only; selection on the same data, so optimistic |
| **[PARTIAL]** | Started, not finished, or finished but never analysed |
| **[PROPOSED]** | Not run |
| **[HYPOTHESIS]** | A suspected cause that has not been verified by an experiment |
| **[VERIFIED CAUSE]** | A cause shown by a diagnostic experiment |

---

## Contents

0. Executive summary
1. Problem statement
2. Data
3. Approaches attempted (chronological, including abandoned ones)
4. Implementation details
5. Experimental results
6. Failures, limitations and technical issues
7. Successful findings and their robustness
8. Alternative approaches for the co-author
9. Future research roadmap
10. Reproducibility
11. Appendices: stock lists, glossary, code names, predecessor project

---

## 0. Executive summary

| Question | Answer | Status |
|---|---|---|
| Can a simulator fitted to public Nasdaq data reproduce a day of a stock it has never seen? | **Mostly yes.** On 24 sealed stocks the median book error is J = 2.49, where another real day of the same stock scores 2. Seven baselines err 2.3–16× as much. | [CONFIRMED] 21 Dec; strongest baselines [POST HOC] |
| Is it stable on every book? | **No.** The pre-registered stability criterion fails: the simulated spread runs away on KLAC 2025–26 (and on the stress stock BKNG), books whose real spread often exceeds 200 ticks. | [CONFIRMED] |
| Does it rank execution tactics like the real market? | **Not better than queue-reactive models.** Spearman ρ 0.81 (first test) and 0.88 (second test), against 0.84–0.85 and 0.87–0.90 for the queue-reactive models. Every parametric simulator makes resting orders 1–3 bp too cheap. | [CONFIRMED] 22 and 24 Dec |
| Does the most realistic book give the most realistic decisions? | **No.** Ours has the best book on 32 of 32 fresh stocks but does not rank tactics best, while a transformer with a worse book sizes the cost differences best. | [CONFIRMED] |
| Does a large order move the price correctly? | **No.** Exponent 0.85 (empirical studies: about 0.5); 1 % of daily volume moves the price 0.61 daily standard deviations (about 6× the square-root scale); no decay after the order ends. | [DEV] real data |
| Are passive fills right? | **Partly.** Closer to the replayed market than queue-reactive at 1, 10 and 60 s, but too many fills at 10–60 s. | [CONFIRMED] secondary endpoint, 8 stocks |
| Can a live twin, re-fitted every half hour, forecast the next half hour? | **No.** It beats the static model on the statistics it targets, gets the others worse, and loses to simply carrying the last half hour forward. | [CONFIRMED] negative, 22 Dec |
| Can a hybrid (our engine plus the transformer's market orders) get both cost levels and ranking right? | **Not so far.** It cut the resting bias by up to 61 % but ranked worse. No design was adopted, and the 16 test stocks set aside for it are unread. | [DEV] 24–25 Dec |

**The current paper** is `mscl_v2/paper/main.pdf`, 29 pages: "Shock the Market, Not the Statistics: Sealed Tests
of an Order-Level Limit Order Book Simulator, from Book Realism to Execution Decisions". It is built around two
contributions: the sealed realism result, and the decision-level test with its finding that book realism does not
imply decision realism.

**Where the paper is weakest:** the decision test, which carries the user's aim (execution-strategy design). The
largest gains for a next round are there (Sections 8 and 9).

**A correction made while writing this handover (26 Dec).** The paper's ranking-design paragraph
(`paper/sections/ranking.tex`, "Runs") said every simulated arm ran with **two seeds**. That is true of the second
test, but the first test's output files show **seeds 1–4**, as its protocol specifies
(`reports/ranking_protocol.md` §4). The sentence now says four seeds in the first test and two in the second, and
Appendix F says "as in the second test". The results are not affected.

---

## 1. Problem statement

### 1.1 Objective

Build a limit order book simulator realistic enough to design, train and stress-test execution algorithms (and,
secondarily, market-making strategies) before they enter the market. Then test that realism in a way a sceptical
reader would accept.

### 1.2 Motivation

* **A replay cannot react.** In a replay of recorded messages, a strategy's orders take no liquidity, change no
  queue and move no price. Fill and cost estimates from a replay are therefore biased for any strategy that
  interacts with the book.
* **Simulators are rarely tested properly.** Published simulators (statistical, agent-based, neural) are usually
  checked on stylised facts or on data their builders have seen, and almost never on the decisions they are used
  for.
* **Practical stakes.** A strategy tuned in a simulator that makes resting orders too cheap will be too passive
  live.

### 1.3 The specific problem

Let c be the market state and a a strategy's action.

* **Observational fidelity, P_sim(Y | c) ≈ P_real(Y | c).** This is testable on public data by comparing a
  simulated day with the real day.
* **Interventional fidelity, P_sim(Y | c, do(a)) ≈ P_real(Y | c, do(a)).** This is what a strategy designer needs.
  Public data contain no counterfactuals. Two pieces can still be tested without bought data:
  * the fills of a **small** hypothetical order, by an **exact-queue replay** (the order is placed in the recorded
    queue and the real messages are replayed against it); this is exact if 100 shares change nothing;
  * the **ranking of tactics** for one small child order, by the same replay.

  The price impact of large orders cannot be tested on public data, because no metaorders are labelled.

### 1.4 Research questions

| | Question | Where answered |
|---|---|---|
| RQ1 | Does a closed-loop simulated day match the real day on stocks and days not used to build the model? | Sections 3.4, 3.7, 3.8 and 5.1 |
| RQ2 | Does the simulator order execution tactics as the real market does, better than simpler or learned simulators? | Sections 3.9–3.12 and 5.4 |
| RQ3 | How does the simulated price respond to a large order and to ordinary flow? | Sections 3.2, 3.6 and 5.3 |
| RQ4 | Can the simulator, re-fitted during the session, forecast the next half hour and stress scenarios? | Sections 3.13 and 5.5 |

### 1.5 Hypotheses (all pre-registered unless marked) and their outcomes

| Date | Hypothesis / test | Outcome |
|---|---|---|
| 10 Dec | **First confirmation.** On 20 new stocks (40 stock-eras) and 3 later days, six tests per part: (1) queue state beats Poisson in held-out likelihood; (2) excitation beats the model before it; (3) our order flow has lower J than Poisson and (4) than queue-reactive; (5) queue-sized market orders lower J; (6) agents lower J | New stocks: 5 of 6 confirmed; **agents not confirmed** (23 of 40, Holm p = 0.14). Later days: 6 of 6. A failure the tests did not cover: runaway spreads on 7 of 40 stock-eras |
| 19 Dec (frozen 16:49 IST) | **Sealed test.** Ours has lower J than (1) queue-reactive and (2) Poisson on 24 stocks, (3) a recurrent neural generator and (4) a searched agent-based market on 8 stocks, and (5) queue-reactive on 16–18 Dec 2025. Stability criterion: no stock-era with J > 100 | **5 of 5 favour ours (Holm). The stability criterion fails** (KLAC 2025–26) |
| 21 Dec [POST HOC] | Ours has lower J than Hawkes queue-reactive (24 stocks), a pretrained transformer (8) and CMA-ES-tuned ABIDES (8) | All 3 favour ours (Holm) |
| 21–22 Dec | **Live twin**, five endpoints: (1) half-hour forecast better than the static model, and untargeted statistics not worse; (2) passive fills better; (3) scenarios realistic; (4) execution cost and drift bands; (5) market making (descriptive) | (1) fails; (2) fails; (3) none realistic; (4) drift bands calibrated, cost worse than persistence; (5) margins below the adverse-selection gap |
| 22 Dec | **First ranking test.** Ours orders 10 tactics like the market: P1 ρ > 0; P2 ρ better than every baseline; P3 PDE better than every baseline; P4 regret < 0.5 | **Not supported** (P1 pass, P2 fail, P3 fail, P4 pass) |
| 22 Dec | **Passive-bias fix.** F1: the fix reduces the cross-minus-rest gap error; F2: it reduces PDE | Both confirmed. **Not adopted**: ranking and book worse (secondary) |
| 23 Dec (frozen 11:01 IST) | **Second ranking test**, the same P1–P4 on 32 fresh stocks against strong baselines; plus **H2**: the transformer ranks better than each parametric arm | **Not supported** (P1, P4 pass; P2, P3 fail). H2 holds for PDE only |
| 24–25 Dec | **Hybrid adoption rule** (development): PDE below ours on ≥ 6 of 8 stocks, ρ ≥ ours − 0.02, ≤ 1 % crashes | Not adopted (three looks) |
| — | **Third ranking test** of an adopted hybrid on 16 reserved stocks (protocol `reports/ranking3_protocol.md`) | **Never run**; no design was adopted [PARTIAL] |

### 1.6 Rules the project imposed on itself

These matter for any continuation; changing them must be declared.

1. **Public data only** (Nasdaq TotalView-ITCH sample files).
2. **No parameter tuned to literature values.** For example, impact is never tuned to the square-root law;
   literature values are used as diagnostics only. (The live twin's imposed impact is the labelled exception.)
3. **No fill-specific parameters.** Every parameter is fitted to order flow; nothing to fills or tactic costs.
   Relaxing this is an **open user decision** (Section 8.1).
4. **Frozen tests.** Protocol, stock list, code and binary hashes are recorded before extraction. The analysis is
   run once, and every change after the freeze is logged with its time.
5. **Test stocks are named before any of their data are read.** After analysis, a test set becomes development data.
6. **Adoption rules** for model changes are written before the first result. Failed candidates are reported.
7. **Failures are reported with the same care as successes.**
8. **Agent layer:** value and momentum agents were excluded from our own agent layer (the external ABIDES baseline
   keeps its own agent types).

---

## 2. Data

### 2.1 Source and accessibility

* **Nasdaq TotalView-ITCH 5.0 public sample files.** These are full-depth, message-level data: every displayed
  add, cancel (partial and full), replace and execution, plus hidden-order executions, with nanosecond time stamps.
  * The exact download URLs are **not recorded** in the repository. `scripts/data/fetch_ranges.py` takes them as
    arguments.
  * The raw file names per day are in `scripts/cluster/itch_days.txt` (for example `12302019.NASDAQ_ITCH50.gz`,
    `S121025-v50.txt.gz`, `itch50_05_15.gz`).
* **Raw files on the cluster:** `/wd/users/s24124/BRACE/data/itch/raw/` on n65. These belong to another project and
  are **read-only**.
* **Later days.** 16–18 Dec 2025 (`S121625-v50.txt.gz` … `S121825-v50.txt.gz`) were downloaded on 10 Dec 2026
  (`scripts/cluster/oot_days.txt`).
* **Other venues.** BX and PSX sample files for the 2019–2020 days (`scripts/cluster/venue_days.txt`).
* **No further full Nasdaq day is public.** Truly unseen days need bought data: Databento XNAS.ITCH or LOBSTER.
  This is **not done**: the data purchase was an open user decision.

### 2.2 Characteristics

* **Scale.** 20 raw Nasdaq days ingested (11.4 billion messages); 491 clean symbol-days in the first ingest.
* **Study days** (`python/mscl_v2/exp/common.py`, `ERAS`):

| Era | Days |
|---|---|
| **A, 2019–21** (11 days) | 2019-01-30, 2019-03-27, 2019-05-30, 2019-07-30, 2019-08-30, 2019-10-18, 2019-10-30, 2019-12-30, 2020-01-30, 2021-07-13, 2021-08-13 |
| **C, 2025–26** (8 full days + 1 half day) | 2025-12-08 … 2025-12-12, 2026-05-15, 2026-05-18, 2026-06-12; 2025-11-28 (early close) is excluded from the screens |
| **Later days** | 2025-12-16, 2025-12-17, 2025-12-18 |

* **Heterogeneity.**
  * Tick regimes range from one-tick books (INTC) to books with a mean spread above 60 ticks (AMZN and GOOG before
    their share splits).
  * The two eras differ strongly: in 2025–26 a large-tick stock such as NVDA carries about 10× the messages of
    2019–21.
  * A stock can change regime between eras (AMD is large-tick in 2019–21 and small-tick in 2025–26).

### 2.3 Preprocessing pipeline

| Step | Tool | Output |
|---|---|---|
| 1. Ingest raw ITCH per symbol, from the first message of the day | `itch-ingest` (crate `mscl-data`) | per-symbol Arrow event tables |
| 2. Replay through our engine, with integrity checks; LOBSTER-format export; book identical to an independent implementation on 491 symbol-days (751.8 M messages) | `itch-replay`, `replay-check` | books, trades, LOBSTER rows |
| 3. Flow extraction: the same observer for real and simulated streams; rows ADD / CANCEL / PCANCEL / MKT with the book state before each event; exact exposures (time spent in each state, order ages); 100 ms grid | `flow-extract` (crate `mscl-flow`) | `data/flow/real/<date>/` flow tables |
| 4. Estimation per stock-era and fold | `python/mscl_v2/calib/` (`m1.py`, `hawkes.py`, …), `scripts/paper/foldfit.py`, `wide_law.py` | parameter JSON files (`data/flow/params/`) |
| 5. Closed-loop simulation from the real 09:45 book to 15:45 | `flow-sim` | simulated event streams |
| 6. Statistics on real and simulated streams | `python/mscl_v2/bench/` | 13 J statistics, 14 distributions |

**Rules applied in preprocessing.**
* Replacement = delete + add on the same side at the same nanosecond.
* An ITCH "P" message (hidden execution) always reports side B, so the side of a hidden-only execution group is
  inferred from its VWAP against the quotes; 10.4 % of groups at the midpoint cannot be identified.
* Statistics use 09:45–15:45 only.

### 2.4 Features and state variables

* **Book state x_t (175 cells):** six spread classes (1, 2, 3, 4–5, 6–9, ≥ 10 ticks) × five quantile classes of
  each best queue (time-weighted quintiles of the stock-era), plus one-sided books. Cells with less than 60 s or 50
  events are merged with their neighbours.
* **Per-order features:** age (44 log classes from 1 µs to 10^4.5 s), birth class (distance at birth, 6 classes ×
  born from a replacement), distance from the best (1, 2, 3–4, 5–9, 10–19, 20–49, 50+ ticks), queue position,
  queue size (8 bins, 125·2^k shares), imbalance, and the move of the best since birth.
* **Market-order sizes:** expressed as the fraction of the best queue taken, by queue class.
* **The 13 J statistics:**
  * limit-order, cancellation and market-order rates on each side;
  * median size of each best queue;
  * mean spread;
  * trade-sign autocorrelation at lags 1 and 10;
  * number of mid-price changes;
  * one-minute realised variance.

### 2.5 Stock sets and splits

| Set (date frozen) | Stocks | Role | Within-set split |
|---|---|---|---|
| Development (from 1 Dec) | AMD, MSFT, INTC, NVDA | build every component | leave one day out (LOO) within each stock-era; agents: 2 folds of alternate days |
| First confirmation (10 Dec 13:06) | 20 instruments, 21 tickers (FB in era A, META in era C) | confirm the development claims; later the development set for the spread repair | LOO; later days fitted on the 8 era-C days |
| Sealed (19 Dec 16:49) | 24 stocks + stress stock BKNG | the paper's realism test, then the first ranking test | LOO for the main comparison; two fixed halves ("half fits") for the costly baselines and for ours beside them |
| Costly-comparison subset | CSX, EBAY, MDLZ, GILD, AMAT, TXN, REGN, INTU | neural and agent-based baselines | half fits |
| Fresh 32 (23 Dec) | see Appendix A | second ranking test | two fixed folds for every arm; LOO arms secondary |
| Hybrid development | ADP, ADSK, BIIB, CTSH, DLTR, NXPI, PCAR, VRSK (8 of the fresh 32) | hybrid development | as the second test |
| **Fresh 16 (24 Dec)** | AAL, HBAN, NWSA, FITB, LKQ, NTAP, CHRW, TSCO, STX, TMUS, VRSN, ULTA, POOL, MELI, JBHT, ZBRA | reserved for a test of an adopted hybrid | **extracted on n65, never read** |
| **Stress days** | BX 2018-12-28, BX 2020-03-02, PSX 2018-12-28 | reserved final stress test | **never downloaded** |
| Transformer pretraining corpus | the 24 development stocks (4 + 20; FB and META as one company), all days: 64 evenly spaced blocks of 4,096 events per day, 119.5 M events, 2 blocks in 64 held out | pretraining | no sealed or fresh stock read |

**What is unseen and what is not.** The sealed, fresh-32 and fresh-16 stocks are unseen at their test. The
**calendar days are never unseen**: the same 19 days were used, through other stocks, in development. A market-wide
effect of a given day is therefore shared with development data.

**Development data now:** the 4 development stocks, the 20 first-confirmation stocks, the 24 sealed stocks and the 32
fresh stocks, 80 stocks in all.

### 2.6 Empirical facts found in the data, which shaped the model [real data]

| Fact | Number |
|---|---|
| Strict FIFO priority explains executions | Nasdaq 98.2 % (per stock 94.1–99.85 %); BX 0.998–1.000; PSX 0.86–0.92 before 1 Nov 2019 (pro-rata by size), 0.97–0.99 after |
| Hidden executions | 19–35 % of volume (4 stock-days, 8 Dec 2025) |
| Cancellation hazard of a 1-minute-old order | 0.05–0.14 /s at the best; 0.0003–0.003 /s elsewhere |
| Replacements | 1 tick behind the best, 34–43 % of cancels are replacements and 91–97 % of those land on the best; fewer than 1 % at the best |
| Replace legs per add | 0.13–0.16 in 2019–21, 0.48–0.52 in 2025–26 |
| Gaps on one-tick books | 74–81 % opened by trades; refilled from the aggressor side within about 0.1 ms; a new level gets about 12 joiners in 1 ms |
| Levels emptied by market orders | real 33–37 %; early simulator 15–16 % |
| Market orders read the queue | the share that clears the best level falls steeply with queue size in every stock-era; hit rate about 3 /s at queues < 100 shares against 0.1 /s at 1–2k |
| Wide spreads | more orders placed inside the spread as it widens; improvement roughly 0.1–0.3 of the spread from 10 to 200 ticks; many still improve by one tick |
| Restoring force | market orders on both sides speed up 20–60 % when the price is displaced; trades against a 30-s move exceed trades with it by a median of 13 % (−5 to +34 %); against a 10-min move, −2 % (−18 to +15 %): no long-lived pull back |
| Naive fill rules | "touch" fills about 2× too often on small-tick names; "trade-through" fills about 3× too rarely on INTC |
| Half-hour persistence | lag-1 correlation of half-hour deviations about 0.8 (rates, spread, best sizes) |

### 2.7 Limitations of the data

* Sample days only: 19 + 3 days, non-contiguous, so there is no long history per stock.
* One exchange family (Nasdaq; BX and PSX exploratory). There are no cross-venue orders, no news, and auctions,
  halts and the first and last 15 minutes are excluded.
* No hidden orders resting in the book, only their executions.
* **No labelled metaorders and no real execution records**, so impact and live fills cannot be validated.
* Calendar days are shared between all sets.

---

## 3. Approaches attempted (chronological)

Each entry gives the reasoning, what was done, the result and the decision.

### 3.1 Foundation and engine (1–2 Dec) [DEV, verified]

* **Reasoning.** An order-level engine on the real tick grid is the only way to put a strategy's own orders into
  real queues, and the only way to check the engine is exact replay. The design register (decisions DR-01…22 in
  `simulator_architecture.md`) chose:
  * an order-level engine;
  * a background order flow from a state-dependent marked point process (queue-reactive + Hawkes + signed-flow
    memory), so that impact emerges rather than being imposed;
  * exact-queue replay as the fill reference;
  * acceptance by real-to-real bands;
  * a Rust core with Python bindings.
* **Done.** 34 design documents (top-level `*.md`); engine, kernel, bindings, logs and ITCH replay (Section 4.1).
* **Verified.**
  * Rust engine = Python reference engine on 1.9 M messages (3 of 3 planted mutations caught).
  * 10⁸-message fuzz test.
  * Bitwise determinism across nodes.
  * Replay identical to an independent implementation.
* **Not done** from that stage: IEX and CHI-X converters, JSON conformance vectors.

### 3.2 The order-flow model ladder (2–9 Dec) [DEV]

Every step was judged by held-out likelihood and by a closed-loop screen on held-out days (13 book moments plus a
microstructure test battery).

| # | Approach | Reasoning | Result | Decision |
|---|---|---|---|---|
| 1 | Poisson, constant rates | simplest baseline | Fails inter-arrival times and order lifetimes everywhere, and sweeps and cancel position in most cells. [synthetic] recovery passes (coverage 0.85–0.95, bias ≤ 0.1 %). | baseline |
| 2 | Queue-reactive: rates by book state, 5-min seasonality, age-based cancels, replace marks, hidden adds; IPF fitting **without** day effects | state dependence (Huang–Lehalle–Rosenbaum); day effects were removed because they were confounded with cells (held-out log-likelihood of market orders −2 to −9.5 with them) | Held-out log-likelihood +0.70 to +2.65 nats per event over Poisson in all 8 stock-eras; fixes lifetimes and most sweeps. Best queues far too long in closed loop; cancel position fails everywhere. | baseline |
| 3 | Stratified cancel hazards: a separate hazard at the best (queue position × imbalance, queue size) and distance behind the best; Gamma shrinkage | real cancels depend on location | The distance term improves held-out likelihood in every cell (small gains); the at-best covariates add little likelihood. **Alone, it is unstable on one-tick stocks** (bid moves 120–170 per minute against 8.8 real). | kept |
| 4 | + multi-scale Hawkes excitation (6 scales, joint EM with SQUAREM) | clustering, sign memory | +2.8 to +4.1 nats per event over step 3 in all cells; fixes cancel position. | **kept** |
| 5 | Location-dependent replacements | real replacements depend on location (Section 2.6) | Best screen pass rate (0.771). | **kept** |
| 6 | Capped Gamma prior: weight min(κ, a₀/h₀) instead of κ = 1 order | [synthetic] the uncapped prior added about 10⁴ pseudo-cancels at sub-ms ages, so the top behind-best cells were recovered at only 0.34–0.78 of truth | Capped: ±5 %. Wins held-out cancel likelihood in 6 of 8 stock-eras (a₀ grid 0.3–30, chosen by cross-validation during development; **fixed at a₀ = 3** in the recipe frozen on 10 Dec). | **kept** |
| 7 | Refill of trade-opened gaps (latent race with its own hazard class) | real gaps close within 0.1 ms, simulated ones took 150–300 ms, so the price was too mean-reverting (variance ratio 0.5 against 0.9) | INTC 2019–21 closed-loop J 4.77 → 2.48. | **kept, books with mean spread < 1.5 ticks** |
| 8 | Joiner burst at new levels | real new levels get about 12 joiners in 1 ms | Levels too sticky (INTC 2.48 → 3.23). | **rejected** |
| 9 | Hit burst at new levels | about 0.45 opposing market orders within 10 ms at real new levels | Levels too sticky; mid changes far too few. | **rejected** |
| 10 | Follow covariate (rates depend on whether they follow the last mid move) | persistence of one-sided flow | Small effect. | not adopted |
| 11 | Agent layer: 2 GLFT market makers + metaorder executors on a rescaled background, CMA-ES simulated moments (13 moments, 2 folds); variants la (background scales only), lab (+ executors), labc (+ market makers), labcd (market-maker σ, A, κ, withdrawal and adverse premium anchored to data) | the volatility deficit (z −3 to −7) was unchanged by any background variant | Held-out J lower in 6 of 8 stock-eras (INTC 2019–21 20.86 → 3.35, NVDA 2025–26 6.22 → 2.68, MSFT 2019–21 2.59 → 1.31). On a later background with wider bounds, 5 of 8 (mean 3.24 → 3.04). In 10 of 13 fits the parameters sit at their bounds. [synthetic] **No parameter strictly inside its bounds is recovered** (misses of 1.7–12×). | development layer only (dropped after 3.4) |
| 12 | Impact probe of the best configuration (probe agent plus a dry twin on the same seed) | RQ3 | **The square-root law fails.** With agents δ 0.78, Y 15, 81 % of the peak still present after 60 min; background alone δ 0.92, Y 13, no decay (0.99). An earlier estimator, fitted only on metaorders with I > 0, was biased and was replaced by conditional means per log-φ bin. | negative result |
| 13 | Diagnostic: lone-order cancels | cancels of the only order at a level looked too frequent | The lone-order hazard is fine (observed/expected 0.85–1.48). The excess: the simulator creates levels that are cancelled before anyone joins (55 % of new levels against 5–10 % real). | diagnostic |
| 14 | Level-age multipliers on joins and on cancels at the best | fix the level life above | Killed levels, or too few levels. | **rejected** |
| 15 | State-modulated excitation (excitation strength by book cell) | 65 % of events are excitation children, and they ignore the state | Unconstrained it explodes (local branching radius 1.47, AMD); with a cap of 0.9 it is partly right on INTC; cancel-driven level deaths unchanged. | **not adopted** |
| 16 | Queue-dependent market-order **rate** | real hit rate falls with queue size, simulated was flat | In-sample likelihood +1,467 / +2,795; **closed-loop J worse** (INTC 0.89 → 0.96, AMD 1.02 → 1.29; same-side self-excitation absorbed). | **not adopted** |

**Close of this stage (9 Dec).**
* Selected configuration: mean held-out J 2.84, against 4.43 for the background alone. This is optimistic, because
  the selection was made on the same held-out days.
* 0 runaway windows.
* [synthetic] Background point estimates are within about 1.3 % of the truth (refill delay −9.5 %), but the 90 %
  intervals undercover (coverage below 0.8 in 4 of 7 interval groups on INTC 2019–21 and 4 of 5 on AMD 2025–26).
* Agents not identified.
* The user closed the stage as "passed with documented failures".

### 3.3 Strategy layer and the large fill test (9–10 Dec) [DEV]

* **Built:**
  * accounts, fees and risk limits;
  * an information firewall with a canary audit, which found and fixed two leaks (a global report sequence number,
    and a shared order-id counter, replaced by a keyed Feistel permutation);
  * reference strategies;
  * a Gymnasium adapter.
* **Large fill test.**
  * Design: 76 development stock-days, 3,000 entries × 8 seeds plus 300 × 256; the background-alone arm with 8
    seeds; 7,478,400 + 1,824,000 runs; **1,212 CPU-hours**.
  * Metrics: (01) any and full fill by 0.1, 1, 10, 60 s; (02) survival of the time to first fill; (03) fill ratio;
    (04) queue advance; (05) markouts. A cell passes if the simulation is inside the real day-to-day band on ≥ 90 %
    of days.
* **Result: 31 % of cells pass** (3,024 of 9,630).
  * Mostly under-fill: 1,049 failing cells under, against 490 over.
  * Markouts fail most (11 of 643 pass at 0.1 s).
  * On the main fill metric the background alone beats the configuration with agents (1,280 against 1,129 of
    2,680).
  * Queue advance matches (0.37 against 0.37).
  * 405 of the failing cells have a zero real band, so they cannot be passed.
* **Diagnosis [VERIFIED CAUSE].** Simulated queues are not traded down to their end.
  * The real queue ahead ends by a trade twice as often (0.093 against 0.044; era A, 1 s), and real ending trades
    are small.
  * Without our order the simulated price is symmetric (0.065 toward, 0.065 away). With it, moves toward the order
    halve (0.035): a resting order that never cancels blocks the queue's cancel ending.
  * Ruled out: a replay artefact (crossing fills 0.014 of 0.110), the starting queue (identical at zero latency) and
    the agents. The queue-dependent rate (item 16) does not close the gap.
* **Fix: queue-sized market orders** (each size drawn from the fraction-of-queue-taken law; order flow only).
  * Background held-out J falls in all 8 stock-eras (4.43 → 3.27); with agents it wins in 6 of 8 (2.84 → 2.41).
  * Fill test **31 → 36 %** (3,449 of 9,630); under/over 771 / 721.
  * About 40 % of the era-A 1-s fill gap closes (0.049 → 0.073, against 0.110 real).
  * AMD and MSFT in 2025–26 now over-fill.
  * **Kept.**

### 3.4 First pre-registered confirmation (10 Dec; frozen 13:06 IST, analysed 20:59 IST) [CONFIRMED]

* **Frozen recipe:** capped prior a₀ = 3, refill if the training mean spread is below 1.5 ticks, queue-sized market
  orders; "FULL" adds the agents. No choice per stock.
* **Results.**
  * New stocks: 5 of 6 tests confirmed. Median J: Poisson 11.15, queue-reactive 13.77, ours 2.51 (82 % below
    queue-reactive), with agents 2.87.
  * Later days: 6 of 6 (median J 21.62 / 22.71 / 3.22 / 3.23).
* **Agents dropped** from the model: not confirmed on new stocks (23 of 40), although that test carried a small
  leak in their favour.
* **Runaway spreads** (threshold J > 100 chosen after reading; descriptive): 7 of 40 new stock-eras, all wide-spread
  books without refill (7 of 27 such books, against 0 of 13 narrow ones).
* **Fill test on the later days:** 26 % of cells pass in both folds, matching the development 2025–26 figure of
  27 %.
* **Exploratory venues:** all 384 BX/PSX symbol-days replay cleanly; PSX's pro-rata period was detected from the
  data (Section 2.6).
* **Exploratory sensitivity:** the gain from queue-sized market orders on later days is fragile (robust in 14 of 24).

### 3.5 Runaway-spread repair (19 Dec) [DEV on the first-confirmation stocks]

* **Causes [VERIFIED CAUSE].**
  1. An add excited further orders only within 200 ticks of the opposite best. Past 200 ticks activity collapsed:
     on AMZN 2019–21, about 200,000 adds fell to 27,000.
  2. Placement did not depend on the spread above 50 ticks, so a wide spread had no restoring force and diffused.
* **Fix.**
  * The excitation window slides with the spread.
  * Above s₀ = 50 ticks, the odds of an inside add are multiplied by (s/s₀)^β, and with probability w the inside
    offset is stretched by s/s₀.
  * w and β are estimated by maximum likelihood per side (`scripts/paper/wide_law.py`).
* **Choice of variant by held-out likelihood of real orders**, not by simulation.
  * Pure stretching (w = 1) loses to the fixed law on GOOG 2019–21.
  * The mixture with inside odds beats the fixed law on every stock-era with more than 50 held-out wide-spread adds
    (for example AMZN 2019–21 +0.084 and TSLA 2019–21 +0.109 nats per add).
* **Result.**
  * J > 100 in 4 → 0 of 40; maximum J 4×10⁷ → 11.7; median 2.51 → 2.37.
  * Spreads ≤ 50 ticks are unchanged bit for bit.
* **Kept.**

### 3.6 Latent liquidity: can it be learned from public order flow? (19 Dec) [DEV]

* **Reasoning.** Latent-liquidity models explain concave, decaying impact by slow traders who wait at past prices.
  If they leave a trace in public data, trades against a price displacement should outnumber trades with it, and
  stay so.
* **Done.** Arrival rates by the mid's distance from its own 30-second and 10-minute exponential averages, beyond
  book state and excitation (`scripts/paper/anchor2.py`), scored on held-out days.
* **Result.**
  * A real dependence: held-out likelihood up in 47 of 48 stock-eras.
  * But it is symmetric: no long-lived restoring force (Section 2.6).
  * In simulation it leaves impact unchanged and raises J (1.3× on all 24 development stocks).
* **Not adopted.**
* **Consequence for the project.** Public data cannot identify latent liquidity. Adding it means taking its size
  from impact data, after which impact can no longer be tested.

### 3.7 The paper's sealed realism test (frozen 19 Dec 16:49 IST; analysed once 21 Dec 06:28 IST) [CONFIRMED]

* **Models.**
  * Ours (`m3qdrktv`).
  * Ours without the wide-spread law.
  * Queue-reactive, with order-level age cancellation, which makes it stronger than the published model.
  * Poisson.
  * On 8 stocks, with half fits for every model:
    * a 2-layer GRU event generator (4.2 M parameters);
    * ABIDES RMSC04, as published and as the best of 128 random configurations.
* **Conduct:**
  * seeds 1 and 2 for every model;
  * a crashed task is rerun with identical settings;
  * one analysis (`scripts/paper/paper_tables.py seal`; **never rerun it**).
* **Changes after the freeze** (`runs/paper/NOTES_AFTER_FREEZE.md`):
  1. fits were allowed to start before the later-day extraction finished;
  2. ABIDES named its log directory after the current second, so runs ending in the same second crashed; 42 of 608
     agent-based test runs were repeated with identical settings and seeds;
  3. two repeats on memory-starved nodes were stopped and only their test step was run.

  All three were decided before the analysis. Our model was not changed.
* **Results:** Section 5.1. All 5 primary tests favour ours; the stability criterion fails (KLAC 2025–26).

### 3.8 Stronger baselines (21 Dec; protocol `runs/paper/ADDENDUM_BASELINES.md`, frozen in parts at 06:48, 07:50 and 09:20 IST) [POST HOC]

* **Reasoning.** The pre-registered baselines left a margin of 4–16×, which invites the question of whether they
  were weak.
* **Hawkes queue-reactive:** our excitation and age hazards with a separate best-price curve, without our further
  cancellation covariates, queue-sized market orders, refill or wide-spread law.
* **Pretrained transformer** (details in Section 4.3). It was pretrained in two sizes, 26 M and 87.2 M parameters;
  the larger reached the lower held-out loss and is the baseline.
* **ABIDES tuned by CMA-ES** (Section 4.3).
* **Results:** Section 5.2. All three are beaten, but the margin falls to 2.3× (Hawkes queue-reactive) and 2.4×
  (transformer).

### 3.9 First ranking test (22 Dec; frozen 13:12 IST; analysed once ~16:00 IST) [CONFIRMED]

* **Design pivot during development [DEV].** We first tried to rank whole-order schedules (TWAP, Almgren–Chriss,
  POV, passive, hybrid) at 1 % of 30 minutes' volume. This was abandoned:
  * at that size, the market's true reaction (0.5–1.8 bp by the square-root law) is as large as the differences
    between schedules;
  * the replay has no reaction at all;
  * our model over-reacts (3–5 bp extra on sliced market orders);
  * queue-reactive and Poisson matched the replay only because they barely move the price (30-minute moves about
    one fifth of real).

  No valid reference exists, so we switched to single child orders (`runs/rank/dev_partB_*`).
* **Tactics:** one 100-share child order, both sides:
  * `cross`;
  * `join_10`, `join_30`, `join_120` (rest at the best and reprice; cross at the deadline);
  * `static_30`, `static_120` (rest at the entry best, no repricing);
  * `behind_30`, `behind_120` (one tick behind the best);
  * `improve_30` (one tick inside, if the spread is ≥ 2 ticks);
  * `imb_30` (as `join_30`, crossing at once when the top-of-book imbalance exceeds 0.5 against the order).

  At the deadline, what is left is cancelled and crossed. Cost = implementation shortfall in bp of the arrival mid.
* **Runs.**
  * 104 entries per stock-day (8 in each of 13 time strata, 09:45–15:43, seeded by stock and day; the same in
    every arm).
  * The real arm is a replay with injection.
  * Simulated arms fork from the real book at the entry, with **seeds 1–4** and common random numbers across
    tactics and sides.
  * Latency profile `colo_typical`, top-of-book data, no fees. The strategy's own market orders draw no
    market-order children (`agent_mkt_no_mkt_kids`).
  * 456 stock-days (47,424 entries) + BKNG (19 stock-days).
* **Development pilot** (76 stock-days, 52 entries, seeds 1–4): all simulators rank alike (ρ 0.55–0.62); another
  real day scores 0.76.
* **Result:** not supported (Section 5.4). This is where the **passive bias** was found.

### 3.10 Passive-bias fix (22 Dec; protocol `reports/ranking_fix_protocol.md`, frozen 19:49 IST; analysed ~21:55) [CONFIRMED + secondary]

* **Diagnosis [VERIFIED on development data].**
  * The simulated short-term price is too calm and too mean-reverting: variance ratio at 1 s 0.60, against 0.99
    real; first moves revert (1.25 → 1.02 bp after 30 s, against 1.56 → 1.63 real).
  * A resting order is filled by a price that comes back.
* **Candidates** (existing components only, fitted to order flow; 66 development stock-days, 3,432 entries):

| Candidate | J (paper model 3.125) | Variance ratio 1 s (real 0.99) | ρ | PDE (bp) | Gap error (bp; 0 = right) |
|---|---|---|---|---|---|
| paper model | 3.125 | 0.60 | 0.60 | 0.52 | +0.75 |
| `f` follow covariate | 3.087 | 0.61 | not run (price paths unchanged) | – | – |
| `r` refill on every stock | 2.968 | 0.64 | 0.59 | 0.41 | +0.57 |
| `bh` level burst with hits | 3.946 | 0.75 | 0.58 | 0.48 | +0.70 |
| `frbh` all three | 3.904 | 0.80 | 0.53 | 0.39 | +0.52 |
| `s` slow memory (Hawkes decays extended to 0.1 and 0.01 /s; held-out log-likelihood +0.0023 per event, better on 67 of 75 days) | 3.127 | 0.53 | 0.65 | 0.46 | +0.62 |
| **`s_r` slow memory + refill** | **2.945** | 0.61 | 0.61 | **0.37** | **+0.50** |

* **Selection rule** (set during the development runs): J not above the paper model's, then the lowest PDE, and a
  gap error below the paper model's. Selected: `s_r`.
* **Confirmation on the 20 first-confirmation stocks** (380 stock-days; arms real, ours, ours with the fix, Hawkes
  QR, QR, Poisson; seeds 1–4):
  * F1: gap error 0.61 → 0.34 bp, 44 % removed, 19 of 21 tickers, but the bias is not removed (CI 0.23–0.46).
  * F2: PDE 0.49 → 0.36 bp, 21 of 21.
  * Both confirmed.
  * **Secondary:** ρ 0.75 → 0.68 (lower on 19 of 21), regret 0.40 → 0.44, **book J 3.13 → 3.90** (better on only
    16 of 40 stock-eras; too many market orders and a spread too narrow).
  * Before/after on the earlier test stocks: gap 1.14 → 0.69, PDE 0.93 → 0.67, ρ 0.81 → 0.65.
* **Bookkeeping found at analysis and not changed:** the protocol says 39 stock-eras where there are 40, and the code
  grouped FB/META as two tickers. Regrouped as one, the verdict is the same (F1 18/20, F2 20/20).
* **Decision: not adopted.** The price paths were never improved: the fix treats the symptom.

### 3.11 Second ranking test (frozen 23 Dec 11:01 IST; analysed once 24 Dec ~06:20 IST) [CONFIRMED]

* **One model change allowed**, by a rule written at 08:13 IST before any candidate result: PDE lower on average and
  on ≥ 2/3 of development stock-eras; ρ not lower by more than 0.02; J not higher by more than 5 %.
* **Join timing adopted.** Join-rate multipliers by level age (8 bins, 1 ms–10 s), fitted by two damped steps of
  indirect inference on joins per exposure-second (`scripts/rank/ja_fit.py`).
  * PDE 0.519 → 0.494 (6 of 7 units), ρ 0.579 → 0.591, J 3.125 → 3.155 (+1 %); resting bias −7 %.
  * The real/simulated join rate at levels younger than 1 ms went from 3.3 to 2.5: the gap was not closed.
* **Arms**, every arm fitted on the same two fixed folds:
  * ours (`m3qdrktv_ja_hf`);
  * the unchanged paper model;
  * the transformer arm (the 87 M model, fine-tuned per stock-era and fold, driving our engine through the
    external-background interface and seeing the strategy's orders as tokens);
  * Hawkes QR, QR and Poisson;
  * LOO QR and Poisson as secondary arms.

  Seeds 1 and 2. A run stops drawing background flow and is flagged `capped` beyond max(2000, 4 × the day's event
  rate × horizon) events.
* **H2 added before the freeze:** the transformer ranks better than each parametric arm.
* **32 stocks** chosen by name, none used anywhere before, all with clean data on 19 days. 608 stock-days, 63,232
  entries, no crash; no stock-period with median spread above 200 ticks.
* **Result:** Section 5.4. **Not supported; H2 holds only for PDE.**

### 3.12 Hybrid engines (24–25 Dec) [DEV]

* **Reasoning.** On the development stocks, ours fills resting orders fully far more often than the market (join for
  30 s: 0.56 against 0.36 real; one tick behind for 120 s: 0.67 against 0.33), at about the right cost given a
  fill. The transformer's fill shares are close to real. So: one engine that takes each part from the model that
  gets it right.
* **Adoption rule** (`runs/rank2/NOTES.md`, 13:06 IST): PDE below ours on ≥ 6 of 8 development stocks; mean ρ ≥
  ours − 0.02; crashes ≤ 1 %. Only an adopted design goes to the 16 reserved stocks (`reports/ranking3_protocol.md`).
* **Design 1** (`HYB_MODE=mo`).
  * Our engine places and cancels limit orders, with its market orders off. The transformer supplies market orders
    from their cause-specific hazard given the event history, the strategy's orders included.
  * **A feedback loop appeared:** given the hybrid's history the transformer put the market-order probability at
    0.10, against a real share of 0.02, and each market order excites our flow.
  * Fix: keep each drawn market order with one global probability a, chosen on order flow only (two-minute runs
    without a strategy, matching the real market-order rate). The written grid {0.1, 0.15, 0.2, 0.3} reached only
    42 % of the real rate at 0.3, so it was extended to {0.5, 0.7, 1} before any ranking result. **a = 0.5** gives
    88 % of the real rate (IQR 71–118 %).
* **Design 2** (`HYB_MODE=mocb`). Design 1, plus the transformer supplies cancellations at the same-side best (ours
  zeroed there). Thinning (0.5, 1.0) gives market orders 1.07 of the real rate and cancels at the best 0.78 of real,
  even keeping all.
* **Design 1 with 8 runs per entry.** Rule written at 10:56 IST on 25 Dec after a noise diagnostic: with one run
  per entry the hybrid's ρ was 0.78 or 0.72 depending on the seed (ours 0.88 or 0.87), and the tactic orders from
  two seeds agreed at Spearman 0.81 (ours 0.97).
* **Results:** Section 5.4. None adopted. By the rule, **no further candidate may be tried on these 8 development
  stocks**, and the 16 reserved stocks remain unseen.

### 3.13 Live intraday twin (21–22 Dec; protocol `reports/live_twin_protocol.md`) [DEV + CONFIRMED]

* **Goal.** At each half hour, re-fit to the session so far, simulate the next 30–60 minutes under scenarios, and
  score against what then happened. Market-making and execution strategies included. The base is the frozen paper
  model, so this programme does not alter any paper artefact.
* **Novelty check (web search, 21 Dec).** MarS, DiffLOB, FlowLOB and M3 do controllable or regime-conditioned
  generation. None was found to re-fit intraday and score the next half hour against reality, to test scenario
  realism on held-out episodes with frozen tests, or to put a strategy's own queue position and impact inside the
  scenarios.
* **Approaches** (development data unless noted):
  1. *Headroom.* Persistence is strong (lag-1 about 0.8). The persistence forecast ("usual + β × last deviation")
     beats the model run forward (median J 0.31 against 1.8).
  2. *Scaling event classes separately* to the session (re-fit, anchored arms): **failed**; response 0.3–0.5 and the
     spread blew up.
  3. *Business time* (all time-based parameters × m, with m from the persistence forecast): **works**; response
     about 1, book stable, and J lower than the static twin's by 0.26 [0.10, 0.41].
  4. *Impact overlay* (`ImpactOverlay` + `Refill` agent; agent trades draw no market-order children), three rounds,
     each with a rule fixed beforehand:
     * round 1, overlay alone: Y 7–9;
     * rounds 2–3, with refill / no-excitation options: the own reaction becomes −0.07 to −0.14, its sign set by an
       unidentified latent refill.

     **All three fail.** We therefore ship an **imposed** square-root propagator on the dry (counterfactual) book,
     labelled as calibrated, not tested. TWAP cost = half-spread + drift + imposed impact (1.76 / 5.57 bp at
     0.1 % / 1 % of the day's volume).
  5. *Assimilating twin,* four designs. Knobs: business time, market orders relative to limit orders, inside
     placement, limit-order size. Damped least squares on the last half hour's error (gain 0.8, ridge 0.1, step
     cap 1, |θ| ≤ 2), with a response matrix measured on 60 development windows. The selection rule was fixed before
     the fourth result: eligible if neither Jb nor Jn is significantly worse than static; then the lowest J wins.

     | Design | Mean J vs static | Jb (targeted) | Jn (untargeted) | Outcome |
     |---|---|---|---|---|
     | First (market-order knob scales the baseline only) | −0.24 [−0.53, +0.06] | −0.35 [−0.66, −0.06] | +0.28 [−0.02, +0.64] | **eligible, selected** |
     | Second (knob scales all market-order children, branching cap 0.9, one-sided slopes, volatility targets) | +0.04 | +0.86* | −0.03 | spread runaway (volatility target thins the book) |
     | Third (+ time-of-day error profile) | +0.09 | +1.06* | +2.34* | scaling market→market children kills sign memory and volatility |
     | Fourth (knob scales only the immigrants of market-order cascades) | −0.31 | +0.23 | +1.01* | sign memory and volatility worse |

     \* significantly worse. **Every design loses to persistence** (first design J +1.60 [+1.17, +2.07]).
  6. *Scenario library* (fixed before the oracle runs). Classes: volatile, thin, wide, busy, quiet. Shift = median
     oracle-minus-assimilated knobs. Pass = J lower on its own class (CI), with the Jn CI upper end < +0.25. On
     development only "quiet" passed.
  7. *Market-maker demo* (GLFT, anchors from other days) and an execution demo.
* **Sealed test** on the 24 paper stocks: Section 5.5. Primary endpoint fails; fills fail; no scenario realistic;
  drift bands calibrated; market-making margins below the adverse-selection gap.

### 3.14 Paper rewrite (25 Dec) [done]

* Framing only, no new results.
* The paper is built around the two sealed tests and "book realism ≠ decision realism".
* Abstract cut from about 520 to about 230 words; new introduction and headline figure
  (`scripts/paper/teaser_fig.py`); related work expanded to about 750 words (existing, checked references only);
  hybrids moved to Appendix F; new conclusion.
* 29 pages. Previous version: `/var/tmp/s24124/paper_before_rewrite_dec25/`.

### 3.15 Abandoned or never-run items (one list)

* Whole-order schedule ranking: abandoned, no valid reference (3.9).
* Burst mechanisms (joiners, hits), level-age multipliers, state-modulated excitation, queue-dependent market-order
  rate: rejected (3.2).
* Price memory as latent liquidity: not adopted (3.6).
* Agent layer: dropped after the first confirmation (3.4).
* Passive-bias fix `s_r`: not adopted (3.10).
* Hybrid designs 1 and 2: not adopted (3.12).
* Live-twin designs 2–4 and every impact round: rejected (3.13).
* **Never run:**
  * the third ranking test on the 16 reserved stocks;
  * the stress test on the BX and PSX stress days;
  * a validation on bought fresh days;
  * the identification of latent liquidity (user decision; not built);
  * IEX and CHI-X converters.

---

## 4. Implementation details

### 4.1 Architecture

| Rust crate (`crates/`) | Responsibility |
|---|---|
| `mscl-core`, `mscl-profile` | types, venue profiles (tick, lot, priority rules) |
| `mscl-book`, `mscl-engine` | order book and matching (price–time priority, partial / full cancel, replace with loss of priority, hidden, IOC); 3–4 M msg/s matching and 5–10 M msg/s replay per core |
| `mscl-md` | market-data publisher (full depth or top of book), public order ids (keyed 8-round Feistel permutation) |
| `mscl-kernel` | event kernel: latency (one draw per packet), FIFO channels, accounts, fees, risk limits; Philox4x64-10 RNG, NumPy-compatible; warm start / fork / reseed |
| `mscl-io` | Arrow event logs (LZ4), `manifest.json` with the configuration SHA-256 |
| `mscl-data` | ITCH 5.0 decoder, ingest, replay, LOBSTER export, replay source |
| `mscl-flow` | flow observer (real = simulated measurement), order-flow models M0 (Poisson) … M7, generator (exact, branching representation of excitation) |
| `mscl-agents` | GLFT market maker, metaorder executor, probe agent, impact overlay, refill agent |
| `mscl-py` | PyO3 bindings (`mscl_v2._core`), external-background interface (`ext.rs`) for the transformer |
| `mscl-tools` | binaries: `mscl-sim`, `itch-ingest`, `itch-replay`, `replay-check`, `flow-extract`, `flow-sim`, `exp5`, `mscl-log`, `rng-dump` |

| Python package (`python/mscl_v2/`) | Responsibility |
|---|---|
| `calib/` | estimators: queue-reactive fits (IPF), cancellation hazards (EM on exact exposures), Hawkes EM (SQUAREM), agent calibration (CMA-ES simulated moments) |
| `bench/` | flow tables, the 13 J statistics, real-to-real bands, distributions |
| `exp/` | experiments: screens, recovery, fill test (`exp5.py`, `exp5_analysis.py`), queue-sized market orders (`m7.py`), confirmation (`confirm.py`), venues |
| `rank/` | ranking test: tactics and fork driver (`place`), analysis (`analyze.py`), transformer arm (`neural_arm.py`), hybrid arm (`hybrid_arm.py`), diagnostics |
| `twin/` | live twin: clock, knobs, assimilation |
| `baselines/` | neural and agent-based baseline drivers |
| `ref_engine/` | Python reference engine (for conformance) |
| `rl.py`, `strategies.py`, `execution.py` | Gymnasium adapter, reference strategies, execution helpers |

### 4.2 Libraries and versions

* **Rust:** 1.100.1 (pinned in `rust-toolchain.toml`), edition 2021. Release profile: `opt-level 3`, `lto thin`,
  `codegen-units 1`. Generic x86-64 target, because cluster nodes include pre-AVX2 CPUs; static musl builds for the
  cluster (its glibc is 2.28). Main crates: serde 1.0.229, libm 0.2.16, rustc-hash 2.1.3, sha2 0.11.3, proptest
  1.12.0; PyO3 0.30.1.
* **Python (project venv `.venv`, Python 3.12.3; lock `python/requirements-dev.lock`, frozen 2 Dec):** maturin
  1.16.0, numpy 2.5.5, numba 0.68.1, pyarrow 26.0.1, pytest 9.2.0; gymnasium 1.4.0 (RL adapter).
* **scipy is not in the project venv.** Analyses needing it run with `/home/s24124/venv/bin/python`. On n65,
  scipy 1.18.1 was installed with `--no-deps`.
* **Cluster Python bindings** for glibc 2.28 / Python 3.13 were built with zig (build env
  `/var/tmp/s24124/buildenv`).
* **Neural baselines:** PyTorch on DGX B200 MIG slices. The exact torch version is **not recorded** in this
  repository.
* **ABIDES:** RMSC04 reference configuration; the version or commit is **not recorded** here.
* **Paper and report builds:** TinyTeX at `/home/s24124/fin_cer/.tools/.TinyTeX/bin/x86_64-linux` (latexmk); report
  PDFs via `scripts/rank/report_pdf.py` with the `fin_cer` venv; page images with pypdfium2.

### 4.3 Configurations and hyperparameters

**Our model (paper model `m3qdrktv`).**

| Part | Setting |
|---|---|
| State | 175 cells (Section 2.4); cells with < 60 s or < 50 events merged |
| Seasonality | 5-min bins |
| Excitation | 6 exponential kernels, ω ∈ {1, 10, …, 10⁵} s⁻¹. Children: limit and market orders of each side. Parents: limit orders, cancellations (including the first leg of a replacement) and market orders of each side |
| EM | squared extrapolation (SQUAREM); 800 steps on all days of the stock-era, then 200 per held-out day from that start (the start has seen the held-out day; half fits from scratch reach the same error, 2.48 against 2.50) |
| Cancellation | 44 log age classes; birth class = distance at birth (6) × from-replacement; planned and reactive hazards separated by EM on exact exposures; Gamma shrinkage to class-pooled values with capped weight, a₀ = 3 |
| Market-order sizes | fraction-of-queue-taken law by queue bin, from the training days |
| Refill | on stocks with a training mean spread < 1.5 ticks: measured probability, side and delay |
| Wide-spread law | s₀ = 50 ticks; w and β per side by maximum likelihood; sliding excitation window |
| Hidden adds | first pass (hidden orders at the displayed touch are not representable) |
| Simulation | exact, no time step; warm start from the real book at 09:45; to 15:45; seeds 1 and 2 |
| Fits | leave one day out, or two fixed halves (`scripts/paper/foldfit.py`; `scripts/rank/foldfit2.py` for the second ranking test) |
| Ranking-test addition | join multipliers by level age, 8 bins from 1 ms to 10 s, 2 damped indirect-inference steps (`ja_fit.py`) |

**Agent layer (development only).**
* 2 GLFT market makers with withdrawal; metaorder executors (Pareto sizes, POV).
* CMA-ES simulated method of moments on 13 moments, 2 folds of alternate days.
* Default bounds: background add scale ≥ 0.3, participation ≤ 0.3.
* Wide bounds: add scale ≥ 0.1, market-order scale ≤ 2.5, participation ≤ 0.6, lb_rate ≤ 1/20, size_min ≤ 2×10⁵,
  κ ≥ 0.05.
* The CMA-ES population and generation counts of this layer are in `python/mscl_v2/exp/abm_calib.py`; they are not
  restated in the reports.

**Recurrent neural generator (sealed baseline).**
* **Inputs:** the previous event (waiting time, type, distance, size; 48-dimensional embeddings) and ten book
  features.
* **Network:** 2 GRU layers of 512 units. Four heads in sequence: 72 classes of waiting time, 6 types, distance,
  size, each conditioned on the earlier choices. 4.2 M parameters.
* **Training:** AdamW, one-cycle learning rate up to 2×10⁻³, batches of 192 sequences of 512 events, 14 epochs; the
  last 8 % of every training day for validation. The validation loss was still falling slowly at the last epoch.
* **Closed loop:** events act on an order-level book opened with the real resting orders. Feeding the real events
  of a test day reproduces all 13 statistics, so differences come from the network.
* **A run is incomplete** if it does not reach 15:45 within 4× the real number of events.

**Pretrained transformer (strong baseline and ranking arm).**
* **Architecture:** decoder-only, pre-norm RMSNorm, SwiGLU, ALiBi over the last 512 events (a ring buffer in closed
  loop). The same inputs and four factorised heads as the GRU.
* **Sizes:** 26.0 M (width 512, 8 layers) and **87.2 M** (width 768, 12 layers, 12 heads).
* **Pretraining:** AdamW (0.9, 0.95; weight decay 0.05), 12,000 steps of 96 windows, peak learning rate 6×10⁻⁴
  (small) and 4×10⁻⁴ (large), cosine decay, bfloat16, early stopping on held-out blocks. Held-out loss 5.08 (large)
  against 5.20 (small) nats per event.
* **Fine-tuning** per stock-era and fold: learning rate 5×10⁻⁵, batch 64, ≤ 4,000 steps, stop after 6 checks
  without improvement. The pretrained weights are kept unless beaten. A first pilot with learning rate 2×10⁻⁴
  overfitted from the first check.
* **Memory:** a fine-tune needs about 17 GB (2 clients on a small slice, 4 on a medium slice).
* **Ranking arm event cap:** max(2000, 4 × event rate × horizon).

**ABIDES baselines.**
* **Random search:** RMSC04 with fundamental value and shocks scaled to the stock's price. Nine parameters drawn
  log-uniformly: numbers of noise, value and momentum agents; value-agent arrival rate; fundamental volatility; and
  the market maker's participation, number of ticks, wake-up time and backstop size. 128 configurations per
  stock-era (configuration 0 = published), chosen on the training half; 9 GB / 60 min per run. 95–96 of 128 were
  usable per stock-era (the rest exceeded memory).
* **CMA-ES:**
  * 12 parameters on a log scale: noise agents 500–100,000; value agents 10–2,000; value arrivals 0.05–50 /s;
    fundamental volatility × 0.1–50; mean-reversion appraisal × 0.01–100; market-maker participation 0.002–0.5,
    ticks 2–40, wake-up interval 1–120 s, level spacing 0.5–10, spread parameter 0.05–0.95, backstop 1–50,000;
    momentum agents 1–200.
  * 12 candidates × 10 generations, starting from the random search's choice: 121 simulations per fold.
  * 12 GB / 40 min per run.
  * The O(n²) pairwise latency matrix was replaced by one position per agent on a Seattle–New York line, to fit in
    memory.

**Hybrid.** Thinning of drawn market orders a = 0.5 (design 1); (a_m, a_c) = (0.5, 1.0) (design 2).

**Statistics.**
* J tests: one-sided Wilcoxon signed-rank over stocks, Holm. Bootstrap intervals of the median ratio; the number of
  resamples is in `paper_tables.py`.
* Ranking: stock-level percentile bootstrap, 2,000 resamples, seed 0; one-sided Wilcoxon, Holm over baselines
  within each metric.

### 4.4 Computational resources

* **CPU:** Slurm cluster n65, at most 300 CPUs and 50 running jobs per user, with node exclusions for slow or broken
  nodes (`scripts/paper/badnodes.txt`). The login node is used for local runs.
* **GPU:** DGX B200 MIG slices: small 1g.45gb with 6 CPUs and 46 GB; medium 3g.90gb with 12 CPUs and 90 GB; one job
  per user per QOS. On the GPU a hybrid calibration task took about 20 s.
* **Recorded costs:** the large fill test, 1,212 CPU-hours. Other programme totals were **not recorded**
  systematically.
* **Storage:** about 25 GB under `data/neural`. The 42 GB of fine-tuned checkpoints of the second ranking test were
  **deleted** with the user's approval. Large outputs are in `/var/tmp/s24124/store` on the login node (symlinks
  from the repository resolve only there).

---

## 5. Experimental results

### 5.1 Sealed realism test [CONFIRMED] (24 stocks, 48 stock-eras; LOO fits; seeds 1–2)

| Model | Median J | Worst J | J > 100 | Error ratio vs ours [95 %] | Ours better | p |
|---|---|---|---|---|---|---|
| **Ours** | **2.49** | 3×10⁸ (KLAC 2025–26) | 1/48 | | | |
| Ours before the spread repair | 3.79 | 3×10⁹ | 13/48 | 1.1 [1.0, 20.1] | 17/24 | < 0.001 (not pre-registered) |
| Queue-reactive | 12.6 | 1×10⁷ | 3/48 | 5.2 [4.2, 6.4] | 23/24 | < 0.001 (Holm) |
| Poisson | 9.80 | 119.9 | 3/48 | 4.0 [3.3, 5.9] | 23/24 | < 0.001 (Holm) |
| *Later days, 16–18 Dec 2025:* ours / queue-reactive | 4.10 / 23.7 | | 1/24 / 2/24 | 6.7 [4.2, 11.0] | 22/24 | < 0.001 (Holm) |

* **By era:** median J 1.74 (2019–21) and 5.19 (2025–26). In 2025–26 there are too few limit orders and
  cancellations, by about 2 day-to-day deviations.
* 17 of 48 stock-eras are at J ≤ 2 (as close as another real day) and 34 at J ≤ 4.
* **Wide spreads:** the 8 stock-eras with mean spreads of 30–77 ticks have J between 2.3 and 12.3.
* **Development set,** for comparison: ours 2.33 (worst 11.7, 0/48 above 100); queue-reactive 13.5; Poisson 10.5.

### 5.2 Costly and stronger baselines (sealed stocks)

| Baseline | Status | Stocks | Median J (ours) | Ratio vs ours [95 %] | Ours better | Holm p |
|---|---|---|---|---|---|---|
| Queue-reactive, half fits | [CONFIRMED] context | 8 | 14.6 (2.48) | 6.2 [3.9, 8.3] | 8/8 | 0.004 (uncorrected) |
| GRU generator, half fits | [CONFIRMED] | 8 | 37.7 (2.48) | 10.6 [9.3, 25.5] | 8/8 | 0.008 |
| ABIDES, best of 128 | [CONFIRMED] | 8 | 38.6 (2.48) | 16.1 [11.6, 21.9] | 8/8 | 0.008 |
| ABIDES as published | not pre-registered | 8 | 39.5 | 15.2 [12.1, 20.8] | 8/8 | 0.004 (uncorrected) |
| Hawkes queue-reactive, LOO | [POST HOC] | 24 | 6.58 (2.49) | 2.3 [1.9, 3.1] | 23/24 | < 0.001 |
| Transformer 87 M, half fits | [POST HOC] | 8 (INTU 2019–21 dropped: 6 of 12 runs emptied one side) | 6.24 (2.48) | 2.4 [1.7, 3.4] | 8/8 | 0.008 |
| ABIDES + CMA-ES | [POST HOC] | 8 | 29.7 (2.48) | 12.6 [4.0, 20.1] | 8/8 | 0.008 |

**How each baseline fails** (median z on the sealed stocks):

* *GRU generator.* Queues far too long (+5), so the price moves too rarely (volatility −4.5); no runs of same-sign
  trades (lag-1 sign memory −8.4); J > 100 in 4 of 16 stock-eras.
* *ABIDES.* Limit orders and cancellations far too few (−7, −12); too many market orders; no sign memory. On the
  rate statistics alone its error is 17× ours. The search hardly helps.
* *ABIDES + CMA-ES.* Training error 5.5 but test error 29.7, so it overfits. Book matched (z −0.6 to +0.5), order
  flow not matched (−5.6 to −8.6; lag-1 sign memory −7.7).
* *Hawkes queue-reactive.*
  * Runs away in 9 of 48 stock-eras (mean spreads 17–154 ticks).
  * Otherwise best queues too long (+1.5) and spread too narrow (−1.2), so volatility is −4.3 (ours −1.0).
  * Better than ours in 6 stock-eras, all in 2025–26 (XEL overall).
* *Transformer.* Rates as close as ours (z −0.9 to −0.4), but best queues too long (+2.0, +2.1), lag-1 sign memory
  −2.6 and price changes −1.5. Closest stock-era: REGN 2025–26 (9.4 against 7.3).

### 5.3 Where our error is; distributions; fills; ablations; impact; flow response

* **By statistic (sealed).**
  * Within the distance of another real day on 10 of 13 statistics; just beyond it on sell-side cancellations.
  * Volatility too low (median z −0.9 in 2019–21, −1.3 in 2025–26); lag-1 sign memory off.
  * In 2025–26, limit orders and cancellations too few (z −2.1 to −2.4).
* **Sensitivity** (exploratory).
  * Against queue-reactive, leaving out any one statistic keeps ours better on 23 or 24 stocks (ratios 2.5–5.7).
  * Against Poisson, without the two sign-memory statistics ours is better on 17 of 24 stocks by only 1.2×
    (p = 0.017, uncorrected); on the six rate statistics alone Poisson is better on 23 of 24.
* **Distributions:** share of days inside the 90 % real band.
  * Ours 71 %, queue-reactive 60 %, Poisson 54 %, real 90 % (by construction).
  * Weak spots: waiting times 4 % (all models fail: microsecond bursts), placement by spread 44 %, levels consumed
    by a market order 51 %, order sizes 52 %.
* **Fills** (sealed, 8 stocks, 3,000 orders per day, 8 seeds; error / bias at 1 / 10 / 60 s):

| Model or rule | Error | Bias |
|---|---|---|
| Another real day | 0.019 / 0.067 / 0.086 | – |
| **Ours** | 0.022 / 0.092 / 0.127 | +0.006 / +0.043 / +0.086 |
| Queue-reactive | 0.034 / 0.138 / 0.180 | +0.010 / +0.013 / −0.047 |
| Rule "traded through" (replay) | 0.016 / 0.084 / 0.125 | −0.016 / −0.084 / −0.125 |
| Rule "touched" (replay) | 0.009 / 0.030 / 0.026 | +0.006 / +0.019 / +0.017 (reads the same day's future) |

* **Ablations** (development stocks; J ratio of the changed model to the full model, median over stocks):

| Change | Cases | Median J | Ratio [95 %] | Full better | p |
|---|---|---|---|---|---|
| No excitation | 48 | 8.75 | 3.9 [3.1, 5.0] | 24/24 | < 0.001 |
| No refill on one-tick books | 16 | 8.59 | 3.3 [1.6, 7.5] | 12/12 | < 0.001 |
| One cancellation age curve | 48 | 2.42 | 1.0 [1.0, 1.1] | 13/24 | 0.132 |
| Market-order size ignores the queue | 48 | 4.60 | 1.6 [1.4, 1.8] | 24/24 | < 0.001 |
| Uncapped prior | 48 | 2.96 | 1.0 [1.0, 1.3] | 17/24 | 0.006 |
| No wide-spread law | 48 | 2.43 | 1.0 [1.0, 1.0] | 9/24 | 0.583 |
| *Added:* price memory | 48 | 2.64 | 1.3 [1.2, 1.3] | 24/24 | < 0.001 |
| *Added:* agents | 7 | 1.87 | 0.9 [0.8, 1.3] | 1/5 | – |

* **Impact** (development, 12 stock-eras, 1,872 pairs per size).
  * Up to about 0.03 % of daily volume, the price moves by about the square-root scale.
  * Beyond that: exponent 0.85; 0.61 daily sd at 1 %; the whole move is still there after 60 min.
  * Empirical studies: exponent about 0.5, and a third to a half decays.
* **Flow response.** Slope of the mid change on signed market-order volume, sealed stocks:
  * real 12.8 / 8.5 / 3.2 at 1 / 5 / 30 min;
  * ours 12.3 / 12.8 / 14.0;
  * queue-reactive 5.1 / 4.8 / 3.1.

  R² is 0.34–0.42 simulated against 0.04–0.22 real. Ours is right at 1 minute (closer than queue-reactive in 40 of
  48 stock-eras) and 4× too large at 30 minutes.

### 5.4 Ranking tests [CONFIRMED]

**First test** (24 sealed stocks, 456 stock-days, 47,424 entries, seeds 1–4):

| | Ours | Hawkes QR | QR | Poisson |
|---|---|---|---|---|
| ρ | 0.81 [0.74, 0.86] | 0.85 [0.81, 0.88] | 0.84 [0.81, 0.87] | 0.66 [0.60, 0.71] |
| PDE (bp) | 0.93 [0.70, 1.18] | 0.78 [0.64, 0.94] | 0.99 [0.81, 1.20] | 2.64 [1.95, 3.32] |
| Regret | 0.32 [0.24, 0.41] | 0.41 [0.34, 0.47] | 0.19 [0.12, 0.28] | 0.40 [0.33, 0.47] |
| Clear pairs right | 0.90 | 0.92 | 0.92 | 0.80 |

* **Rule:** P1 pass, P2 fail, P3 fail, P4 pass.
* **Large-tick stock-periods (13):** ours has the best PDE (0.23 against 0.43 / 0.48 bp) but the worst ρ (0.62
  against 0.72 / 0.79). On the other 35 stock-periods the three models tie on ρ (0.88, 0.89, 0.85).
* **Bias:** crossing costs 3.25 bp real, and every queue-reactive arm is within 0.05 bp. Resting tactics cost
  2.1–3.1 bp real; ours is 0.9–2.0 bp lower for those resting 30 s or longer.
* **Entry-by-entry correlation** of simulated with real cost: 0.94 for crossing; for resting tactics 0.24 (ours),
  0.35 (both QR models), 0.05 (Poisson).
* **Another real day** (split halves): ρ 0.88, PDE 0.21, regret 0.09; ours on the same halves 0.79, 0.94, 0.35.

**Second test** (32 fresh stocks, 608 stock-days, 63,232 entries, seeds 1–2, same half fits for every arm):

| | Ours | Transformer | Hawkes QR | QR | Poisson |
|---|---|---|---|---|---|
| ρ | 0.88 [0.85, 0.91] | 0.76 [0.70, 0.82] | 0.90 [0.87, 0.92] | 0.87 [0.85, 0.89] | 0.67 [0.59, 0.73] |
| PDE (bp) | 1.24 [1.01, 1.47] | 0.74 [0.61, 0.87] | 1.07 [0.93, 1.23] | 1.41 [1.21, 1.62] | 5.73 [4.39, 7.10] |
| Regret | 0.24 [0.16, 0.32] | 0.19 [0.10, 0.29] | 0.37 [0.31, 0.44] | 0.09 [0.03, 0.17] | 0.51 [0.42, 0.61] |
| Book J (median) | **2.43** | not run (2.4× ours on development) | 6.30 | 11.14 | 10.92 |
| Δρ ours − baseline (stocks ours better, Holm p) | | +0.12 (25/32, .001) | −0.02 (11/32, .96) | +0.01 (21/32, .17) | +0.21 (32/32, < .001) |
| ΔPDE (positive: ours better) | | −0.49 (7/32, 1.0) | −0.16 (7/32, 1.0) | +0.17 (27/32, < .001) | +4.50 (32/32, < .001) |

* **Rule:** P1, P4 pass; P2 fails (ties both QR models); P3 fails (worse than Hawkes QR and the transformer). **H2
  holds for PDE, fails for ρ.** The same outcomes hold with LOO fits and with the unchanged paper model.
* **Join timing vs paper model:** PDE −0.03 bp [0.01, 0.05], 26 of 32; ρ unchanged (−0.002).
* **Book J relative to ours:** paper model 0.99 [0.97, 1.01]; Hawkes QR 2.83 [2.34, 4.77]; QR 4.39; Poisson 4.70;
  each worse on 32 of 32.
* **Resting bias:** ours 1.0–2.6 bp too cheap (real cost 3.1–4.7 bp; crossing within 0.04–0.06 bp); Hawkes QR
  0.9–2.4; QR 1.0–3.0; Poisson 0.6–2.9 (and +10 bp on improving inside). Transformer −0.05 to +0.56 on every
  tactic.
* **The transformer orders near-ties badly:**
  * ρ at a one-tick entry spread 0.17, against 0.56–0.57 for the others;
  * on large-tick periods QR 0.87, Hawkes QR 0.84, ours 0.76, Poisson 0.71, transformer 0.59 (ours has the
    smallest PDE there, 0.25 bp);
  * 1.1 % of its runs hit the cap, touching 17 % of entries; without them its ρ is 0.84, no longer significantly
    below ours.
* **Entry-by-entry correlation for resting tactics:** ours 0.28, Hawkes QR 0.37, QR 0.41, transformer 0.22, Poisson
  0.06 (crossing 0.97).
* **Another real day:** ρ 0.94, PDE 0.26, regret 0.03; ours on the same halves 0.85, 1.26, 0.27.

**Hybrids** (development, 152 stock-days of 8 stocks) [DEV]:

| Look | Runs per entry | PDE hybrid / ours (stocks) | ρ hybrid / ours | Resting bias cut | Regret | Rule |
|---|---|---|---|---|---|---|
| Design 1 | 2 | 0.87 / 1.37 (8/8) | 0.82 / 0.885 | 61 % | 0.16 / 0.09 | fails on ρ |
| Design 2 | 2 | 1.04 / 1.37 (7/8) | 0.814 / 0.885 | 35 % | – | fails on ρ |
| Design 1 | 8 | 0.72 / 1.28 (7/8) | 0.852 / 0.883 (−0.031 [−0.070, +0.007]; 2/8) | 58 % | 0.007 / 0.084 (not in the rule) | fails on ρ |

Under design 1 the transformer alone had PDE 0.58. Runs: design 1 with two runs, 158,080 runs; with eight runs,
632,320; crashes 0.

### 5.5 Live twin, sealed test [CONFIRMED] (24 stocks; 1,848 windows, 168 stock-days)

| Endpoint | Rule | Result |
|---|---|---|
| 1. Forecast of the next half hour (primary) | Jb below static and Jn not worse | **Fails.** Jb −3.33 [−7.18, −0.59] (met), Jn +0.62 [+0.28, +1.02] (not met). Against persistence J +1.12 [+0.11, +1.93]. Medians of J: persistence 0.57, usual value 0.98, twin 1.36, static 1.79 |
| 2. Passive fills within 10 s | below static | **Fails.** +0.023 [−0.002, +0.052] |
| 3. Scenarios | J below twin and Jn not worse by > 0.25 | **None realistic.** "Quiet" (the only one passing on development) does not replicate |
| 4. Execution | cost against persistence and the usual value; drift bands calibrated | Half-spread cost error: twin 0.18 bp, static 0.24, persistence 0.13, usual 0.24. **Drift bands calibrated**: 49 % / 87 % inside the 50 % / 90 % bands (rule [40, 60] and [85, 95]) |
| 5. Market making | descriptive | Median P&L per half hour: static +$2.20, twin +$5.50, twin + quiet +$3.00; margins (0.29–0.38 bp) below the simulated adverse-selection gap (+1.6 to +1.8 bp at 10 s) |

* **Coverage:** the six runs' range covers the real value only 10–57 % of the time (calibrated would be 86 %), so
  the runs are far too alike.
* **BKNG** is worse in the twin (J +8.61).

---

## 6. Failures, limitations and technical issues

### 6.1 Scientific failures

| Failure | Evidence | Cause | Status of the cause |
|---|---|---|---|
| Resting orders 1–3 bp too cheap; PDE and ranking not better than QR | both ranking tests | (a) the short-term simulated price is too calm and mean-reverting (variance ratio 1 s 0.60 vs 0.99; first moves revert), so resting orders are filled by a returning price; (b) simulated queues end by cancellation, not by trade, and a resting order blocks that ending | (a) **[VERIFIED CAUSE]** as a correlate on development data; that fixing it removes the bias is **[HYPOTHESIS]**: no candidate changed the price paths. (b) **[VERIFIED CAUSE]** of the earlier under-fill; its role in the ranking bias is **[HYPOTHESIS]** |
| Ranking dominated by near-ties on large-tick books | first test (13 large-tick stock-periods); second test (ρ at one-tick entries 0.17–0.57) | real tactic costs differ by fractions of a bp, so small errors reorder them | [VERIFIED] descriptively; the remedy is open |
| Book realism ≠ decision realism | second test | 13 book statistics do not constrain the fate of one resting order in its queue | **[HYPOTHESIS]**, consistent with the transformer result |
| Hybrids rank worse | three looks | the transformer's cost errors are not a common shift, so they reorder near-ties, and its market orders pull the ranking toward its own; part of the gap was seed noise | noise part **[VERIFIED]** (8 runs halved the gap); the rest **[HYPOTHESIS]** |
| Impact too large, linear and permanent | probe; flow-response slope flat with window | the excitation and sign memory make the flow's price effect permanent; no latent liquidity | **[HYPOTHESIS]** for the mechanism; that public flow shows no restoring force is **[VERIFIED]** |
| Runaway spread on very wide books | KLAC 2025–26, BKNG | the estimators see orders only within 200 ticks of the opposite best | **[VERIFIED CAUSE]** of the earlier runaways; for KLAC, consistent (real spread > 200 ticks 25 % of the time) |
| 2025–26 rate deficit (limit orders and cancels about 2 sd too few) | sealed by-statistic | **not diagnosed**; candidates: the excitation share or the closed-loop activity level in much busier books | **[HYPOTHESIS]** |
| Volatility too low | sealed by-statistic | linked to the calm short-term price and untraded queues | **[HYPOTHESIS]** |
| Microsecond bursts | waiting times in band on 4 % of days, all models | real messages arrive in bursts that no model reproduces | descriptive |
| Agents not identified; not confirmed on new stocks | [synthetic] recovery; 23 of 40 | 13 moments do not pin down the agent parameters; fits at bounds | [VERIFIED] (recovery) |
| Live twin loses to persistence; untargeted statistics worse | sealed | the knobs that fix rates move the second-order statistics; half-hour persistence is a very strong baseline | [VERIFIED] across four designs |
| Parameter intervals undercover | [synthetic] recovery | probably day-block bootstrap with few days | **[HYPOTHESIS]** |
| Schedules cannot be ranked | development | no ground truth for the reaction at 1 % participation | [VERIFIED] (design analysis) |
| The fill-bias fix makes the book worse on new stocks | J 3.13 → 3.90 | too many market orders, spread too narrow; the development gain did not carry over | [VERIFIED] descriptively |

### 6.2 Limitations of the evidence

* **Days are shared** across all sets; only the stocks are unseen.
* **One venue family**, the continuous session only, 09:45–15:45.
* **Every baseline is our own implementation**, with stated budgets. The strongest ones were added after the sealed
  run [POST HOC]. The transformer budget was capped by one GPU slice; a larger model or corpus might do better.
* **The ranking test covers one 100-share child order** and ten simple tactics, with top-of-book data, one latency
  profile and no fees; the real reference has no market reaction. Larger orders, schedules and learned policies are
  not tested.
* **The hybrid looks were three successive looks** at the same development stock-days, chosen after the previous
  one failed.
* **J weights 13 statistics equally**, with a scale estimated from 8 or 11 days.
* **Development selection is optimistic** (for example the Stage 7 mean J of 2.84 was selected on the same held-out
  days).

### 6.3 Technical issues met (all fixed unless noted)

**Simulator and estimation bugs.**
* A planned-cancel time overflowed (more than 292 years wrapped negative, so the cancel was immediate). This
  affected 9 AMD era-A folds. Fixed, with a regression test.
* The generator did not treat hidden-only market-order batches as excitation parents (−7 % market-order-parent
  children in recovery). Fixed.
* A trades-table bug labelled every hidden-only group as seller-initiated. Fixed; old cluster tables were
  re-extracted.
* Day effects in IPF were confounded with cells. Removed.
* EM did not converge along an add/cancel-parent ridge. Fixed by SQUAREM (same limit, 4–8× faster).

**Analysis bugs and bookkeeping.**
* A fill-attribution analysis normalised the simulation by the real queue ahead. Fixed to each run's own.
* The passive-bias fix protocol said 39 stock-eras where there are 40, and the code grouped FB/META as two tickers.
  Not changed; the verdict is the same either way.
* The paper said two seeds for both ranking tests; the first used four. Corrected on 26 Dec (Section 0).

**Baseline pipeline faults.**
* ABIDES crashed when two runs ended in the same second (shared log-directory name). 42 of 608 runs were repeated.
* The ABIDES latency matrix grew as O(n²) and put large markets out of memory. Replaced.
* The first ABIDES search exhausted node memory. Fixed with a 9 GB ulimit.
* The first GRU book left residual volume after inexact cancels and stuck the price. Fixed.
* Transformer runs locked in sub-microsecond event loops. Fixed with an event cap.
* Signalling an MPS client crashed the other runs on the same GPU slice. Rule: never signal; stop through a stop
  file.
* A GPU worker hung on the MPS daemon after finishing and held both GPU slots idle for 7 hours. Workers must stop
  their MPS daemon.
* The pretrained transformer file was missing from the reserved-stocks test folder, so every fine-tune there failed.
  Fixed by a symlink; no test was affected, because no test ran.

**Live-twin pipeline.**
* The scenario run filtered existing outputs before splitting work into shards, so shards skipped windows. Fixed by
  running unsharded.
* A GlusterFS fault made some old folders refuse new file names. Fixed by rerunning into fresh folders.
* Work directories in `/tmp` on compute nodes were deleted by the system. Use `/var/tmp/<user>/…`.

**Cluster.**
* Some nodes are slow, pre-AVX2 or broken: they are excluded, and binaries are static musl builds.
* `--mem` is not configured on n65.
* Replacing a binary by rsync while a job runs breaks the job: deploy new binaries under new names.
* Parameter structs now reject unknown fields, after two stale-binary incidents.

**Storage.** /home is over its soft quota, with the grace period ending **28 Dec 2026, 10:37 IST**. Large outputs
were moved to `/var/tmp/s24124/store`, with symlinks valid only on the login node.

---

## 7. Successful findings and their robustness

| Finding | Why it works | Robustness | Reproducible? |
|---|---|---|---|
| **Book realism on unseen stocks** (median J 2.49, 2.3–16× better than seven baselines) | state-dependent rates plus multi-scale excitation plus order-level hazards together capture rates, queues, sign memory and price changes | Confirmed twice (first confirmation 2.51 on 40 new stock-eras; sealed 2.49); per-statistic sensitivity holds against QR; against Poisson it depends on sign memory | Yes: frozen hashes, seeds 1–2, single analysis; outputs in `paper/data/` |
| **Excitation is the largest single effect** | trades come in runs and the price moves | ablation 3.9×, 24/24; held-out likelihood +2.8 to +4.1 nats per event | Yes |
| **Queue-sized market orders** | real market orders read the queue and clear thin levels | 35 of 40 new stock-eras; ablation 1.6×, 24/24; fill test 31 → 36 % | Yes |
| **Refill on one-tick books** | real gaps close within 0.1 ms | ablation 3.3×, 12/12 | Yes |
| **Wide-spread law and sliding window** | real placement scales with the spread | runaways 13 → 1 on sealed stocks; fails beyond 200 ticks | Yes |
| **Capped prior** | stops pseudo-cancels at sub-ms ages | [synthetic] ±5 % recovery; small real gain (17/24) | Yes |
| **Passive fills better than queue-reactive** | order-level queues and queue-sized market orders | sealed, 8 stocks, every horizon; still worse than another real day at 10–60 s | Yes |
| **Decision-test design** (exact-queue replay, 10 tactics, P1–P4) | the real arm is model-free for 100 shares | used twice with the same rule; another real day gives the natural ceiling | Yes (`python/mscl_v2/rank/`) |
| **Negative findings** (book ≠ decision realism; a shared passive bias absent in a learned model; no restoring force in public flow; persistence beats the twin) | — | each found on sealed or held-out data | Yes |
| **Infrastructure** (exact engine, firewall, fork, deterministic RNG) | — | conformance, fuzz and determinism tests; replay identical on 751.8 M messages | Yes |

---

## 8. Alternative approaches for the co-author [PROPOSED]

None of these has been run. Each says why it might help and how to test it without contaminating the test data.

### 8.1 Train on fill outcomes

**Status:** this requires the user's decision, because it breaks the "no fill-specific parameters" rule.

* **Why.** The exact-queue replay gives the real outcome of a hypothetical small order on any day. That is a
  training signal public data do provide, and it targets the bias directly.
* **How.**
  * Fit the depletion of the queue ahead of a resting order (trade-ended versus cancel-ended, conditional on queue
    position, the opposite queue and recent flow) to replay outcomes on development stocks, inside the engine.
  * Alternatively, fit a correction to the strategy's own fill hazard only.
* **Test.** The frozen P1–P4 rule on the 16 reserved stocks.
* **Risk.** The model is fitted to 100-share orders and may not transfer to other sizes. The rule change must be
  declared in the paper.

### 8.2 Model the short-term persistence of the price

This addresses the verified correlate of the bias: a short-term price that is too calm and too mean-reverting.

* **Options.**
  * Excitation marked by mid-price changes (events that move the mid excite differently).
  * A race model of best-queue depletion estimated on real data (not tuned to literature values).
  * Market-order and cancellation intensities at the best conditioned on the recent mid move, extending the follow
    covariate that left price paths unchanged.
  * A joint per-level model of joiners, their cancellations and hits. Stage 7 found that fixing these one at a time
    trades one error for another.
* **Target.** 1-s variance ratio near 0.99, first moves that do not revert, smaller cross-minus-rest gap, and J not
  worse.

### 8.3 Couple the learned model to the engine differently

The aim is to avoid the feedback and thinning of event-level hybrids. Three options:

* (a) Use the transformer only to predict the fate of the strategy's own order (fill hazard given the history),
  and correct only that.
* (b) Distil its fill hazards into the engine's rates at the best, conditional on queue position.
* (c) Report two tools: the engine for the order of tactics, and the transformer for the sizes of the cost
  differences.

Any of these needs a new adoption rule and **development stocks other than the 8 used for the hybrids**.

### 8.4 Reduce noise in the decision metric

* Use 8 or more runs per entry (8 runs halved the hybrid's gap), more entries, and common random numbers.
* Report the seed-to-seed agreement of the tactic order (0.97 for ours, 0.81 for the hybrid at two runs) as a
  ceiling.
* Consider a ranking metric that discounts near-ties (for example weighted by the real cost difference) and
  pre-register it.

### 8.5 A stronger learned model

* A larger corpus: the 80 development stocks rather than 24, and other venues.
* Queue-position features.
* A remedy for event-cap runs.
* Diffusion or flow-matching event generators as further baselines.

If a learned model also ordered near-ties correctly, it would win the decision test outright.

### 8.6 Estimators for very wide books

Move the 200-tick observation window with the spread in the estimators themselves (it already moves in the
generator), and test on KLAC 2025–26 and BKNG.

### 8.7 Diagnose the 2025–26 rate deficit

Compare the closed-loop activity level with the fitted baseline by cell. Consider calibrating the activity level by
indirect inference on rates: order flow only, so allowed by the rules.

### 8.8 Impact

* With public data, impact can only be imposed (as in the live twin) and labelled as calibrated.
* A real test needs metaorder or execution records. If a co-author can obtain them, this is the most valuable
  single addition: it would also open schedule-level decision tests.

### 8.9 Data

* Bought full-depth days (Databento XNAS.ITCH or LOBSTER) for truly unseen days.
* The three sealed stress days for a final stress test.
* Real execution records for validation against live fills.

### 8.10 Decision tests beyond one child order

* Train a policy (for example with the Gymnasium adapter) in each simulator, then evaluate it by replay on unseen
  stocks (small orders only).
* Schedules need impact ground truth (8.8).

### 8.11 Live twin

Use persistence for levels, and the simulator only for counterfactual *differences* (strategy versus no strategy on
the same random numbers), which persistence cannot provide.

---

## 9. Future research roadmap

| Priority | Experiment | Expected gain | Validation requirement | Prerequisite |
|---|---|---|---|---|
| 1 | Fill-outcome training (8.1) | largest PDE and bias reduction | adoption rule on development stocks; P1–P4 on the 16 reserved stocks, run once; 8 runs per entry | user decision on the rule |
| 2 | Short-term price persistence (8.2) | addresses the verified correlate of the bias | variance ratio, first-move reversion and gap error on development; J not worse; then the 16 reserved stocks | none |
| 3 | Noise reduction plus a near-tie-aware metric (8.4) | fairer comparison of all arms | metric pre-registered before any new result | none |
| 4 | Fate-only learned correction (8.3a) | transformer's cost levels without its ranking errors | new development stocks (not the 8 hybrid stocks); then the 16 reserved stocks | GPU time |
| 5 | Wide-book estimators (8.6) | removes the last runaway | KLAC 2025–26 and BKNG on development; any new sealed set | none |
| 6 | 2025–26 rate deficit (8.7) | lower J in 2025–26 (median 5.19) | held-out J on development stocks | none |
| 7 | Stronger learned model (8.5) | possible outright win on decisions | the same frozen ranking protocol | GPU time |
| 8 | New data (8.9) | truly unseen days; impact and live fills | a frozen protocol before download | purchase or access |
| 9 | Policy-level decision test (8.10) | closer to the user's aim | replay evaluation on unseen stocks | 1 or 2 first |

**Validation rules to keep.**
* Name the stocks first; freeze the protocol and hashes; analyse once; log every post-freeze change.
* Write the adoption rules before results.
* Keep "another real day" in every table.
* Count the looks at each development set.
* A third look at the hybrid development stocks is already used up.

---

## 10. Reproducibility

### 10.1 Environment

```bash
cd /home/s24124/mscl_v2
export PATH=$HOME/.cargo/bin:$PATH                       # Rust 1.100.1 (rust-toolchain.toml)
cargo test --release                                     # Rust tests (conformance, fuzz, determinism, kernel, accounts, firewall, fork)
cargo build --release -p mscl-tools                      # binaries in target/release/
python3 -m venv .venv && .venv/bin/python -m pip install -r python/requirements-dev.lock
.venv/bin/maturin develop --release                      # builds mscl_v2._core; rerun after every commit (manifest check)
.venv/bin/python -m pytest python/tests -q
# cluster binaries: static musl, e.g.
# CARGO_TARGET_DIR=/var/tmp/s24124/target cargo build --release --target x86_64-unknown-linux-musl -p mscl-tools
```

### 10.2 Data pipeline (one stock-day)

```bash
./target/release/itch-ingest RAW.gz 2019-12-30 data/nasdaq/itch AAPL AMD INTC PEP
./target/release/itch-replay data/nasdaq/itch/2019-12-30 PEP --m2-check --lobster-csv /tmp/lobster
./target/release/flow-extract data/nasdaq/itch/2019-12-30 PEP data/flow/real/2019-12-30
./target/release/flow-sim data/nasdaq/itch/2019-12-30 PEP --model m1 --params M1.json \
    --from 09:45 --to 15:45 --seed 1 --out /tmp/pep_m1
```

### 10.3 Per-study entry points

| Study | Protocol and freeze | Run | Analysis (run once) | Outputs |
|---|---|---|---|---|
| Stage 6–8 increments | `implementation_roadmap.md` | `scripts/cluster/n65_*.sh` | per report | `runs/stage*/`, `reports/stage*_increment*.md` |
| First confirmation | `runs/confirm/PREREGISTRATION.md`, `prereg.sha256`, `NOTES_AFTER_FREEZE.md` | `scripts/cluster/n65_confirm_ingest.sh`, `n65_confirm.sh` (KIND=prep/cal/oot/ootsims), `n65_venues.sh` | `python -m mscl_v2.exp.confirm analyze runs/confirm/results`; `confirm_extra`; `venues` | `runs/confirm/results.*`, `sensitivity.*`, `venues.md` |
| Sealed paper test | `runs/paper/PREREGISTRATION.md`, `frozen.sha256`, `CODE.sha256`, `NOTES_AFTER_FREEZE.md` | `scripts/paper/seal_setup.sh`, `seal_extract.sh`, `seal_run.sh`, `seal_base.sh`, `abs.sh`, `dist.sh`, `fr.sh`, `fills.sh` | `scripts/paper/paper_tables.py seal` (**done; never rerun**), `robust.py`, `dist_sims.py`, `fill_an.py`, `flow_response.py` | `paper/data/seal_tables.json` (SHA-256 256699e8…) |
| Stronger baselines | `runs/paper/ADDENDUM_BASELINES.md`, `ADDENDUM.sha256` | `scripts/paper/ab3.sh`, `ab3pair.sh`, `abides_cma.py`; transformer workers on DGX | `scripts/paper/addendum.py seal paper/data/addendum_seal.json` | `paper/data/addendum_*.json`, `paper/tables/strong.tex` |
| Ablations, impact, latent liquidity | — (exploratory) | `scripts/paper/ablate.py`, `abl.sh`, `probe.sh`, `anchor2.py`, `wide_law.py` | `paper_tables.py dev` | `paper/data/dev_tables.json` |
| Live twin | `reports/live_twin_protocol.md` | `scripts/twin/*.py` (`forecast.py`, `assim.py`, `scenarios.py`, `fill_blocks.py`, `execute.py`, `mm.py`), test tree `/wd/users/s24124/mscl_v2_twintest` | `scripts/twin/score.py`; figure `scripts/twin/fig_sealed.py` | `reports/live_twin.md`, tree `twin/res_seal/` |
| First ranking test | `reports/ranking_protocol.md`, `runs/rank/FROZEN.sha256`, `NOTES_AFTER_FREEZE.md` | `sbatch -c 16 --array=0-11 scripts/rank/place_job.sh res/place_tasks_seal.txt res/placeA_seal 12` | `PYTHONPATH=python python -m mscl_v2.rank.analyze res/placeA_seal runs/rank/seal_partA.json --part A` | `runs/rank/seal_partA.json`, `seal_partA_bkng.json` |
| Passive-bias fix | `reports/ranking_fix_protocol.md`, `runs/rank/FIX_FROZEN.sha256`, `FIX_PARAMS.sha256` | `scripts/rank/slowfit.py`, `variants.py build m3qdrktv_s r`, `diag_job.sh` with `RANK_EXTRA=ours_sr=m3qdrktv_s_r RANK_SEEDS=1,2,3,4` | `scripts/rank/fixtest.py res/placeA_ooi runs/rank/fix_ooi.json ours_sr --exclude BKNG` | `runs/rank/fix_*.json` |
| Second ranking test | `reports/ranking2_protocol.md`, `runs/rank2/FRESH_STOCKS.md` (+ `.sha256`), `FREEZE_DGX.1428.sha256`, `runs/rank2/NOTES.md` | n65 `/wd/users/s24124/mscl_v2_fresh`: `scripts/rank/fresh/nn.sh`, `prep.sh`, `prep_loo.sh`; DGX `scripts/rank/fresh/gpu_job.sh` | `scripts/rank/rank2_eval.py`, `rank2_j.py`, `rank2_figs.py` | `runs/rank2/fresh_partA.json`, `rank2_fresh_j.json` |
| Hybrids | `runs/rank2/NOTES.md` (rules 13:06 and 15:26 on 24 Dec, 10:56 on 25 Dec), `reports/ranking3_protocol.md`, `runs/rank2/FRESH3_STOCKS.md` | `python/mscl_v2/rank/hybrid_arm.py` (`HYB_MODE`), `scripts/rank/hyb/` (`calib_job.sh`, `dev8_job.sh`, `place8.py`, `base8.sh`) | `calib_eval.py`, `dev_eval.py`, `dev8_eval.py`, `seed_noise_diag.py` | `runs/rank2/hyb/`, `runs/rank2/hyb2/` |
| Paper | — | `scripts/paper/build.sh` (tables, then latexmk); figures `make_figs.py`, `teaser_fig.py` | — | `paper/main.pdf` |

### 10.4 Seeds

| Experiment | Seeds |
|---|---|
| Book J (all models) | 1 and 2 per test day |
| Large fill test | 8 seeds (plus 256 on a subset); background arm 8 |
| Sealed fill test | 8 runs per order |
| Impact probes | 8 seeds × both directions, paired with a dry twin on the same seed |
| First ranking test | 1–4 |
| Fix confirmation | 1–4 |
| Second ranking test | 1–2 |
| Hybrids | 2 runs per entry; 8 in the third look |
| Ranking entry times | drawn from a generator seeded by stock and day; the same in every arm |
| Bootstrap | 2,000 resamples, seed 0 (ranking) |
| RNG | Philox4x64-10 with keyed streams; a run is reproducible bit for bit from its manifest |

### 10.5 Checkpoints and large artefacts

* **Transformer (pretrained)**, in `data/neural/tf/`:
  * `pre.pt` and `pre_l.pt`: the same 87.2 M model, 349 MB each;
  * `pre_s.pt`: the 26 M model, 104 MB;
  * `ckpt/`: 36 fine-tuned checkpoints: 32 for the sealed eight stocks (2 eras × 2 folds) and 4 development pilots
    (AMD, INTC, MSFT).
* **GRU generator:** `data/neural/ckpt/`, 48 checkpoints: the 8 sealed and 4 development stocks × 2 eras × 2 folds.
* **Second-test fine-tuned checkpoints (42 GB): deleted** with the user's approval. They can be recreated with
  `scripts/rank/fresh/gpu_job.sh`.
* **Parameter files:** `data/flow/params/` (some symlinked to `/var/tmp/s24124/store/mscl_v2_params`); on n65 under
  each tree's `data/flow/params`.
* **Raw run outputs:** on n65 under the trees named in 10.3; the large fill test raw shards in
  `/wd/users/s24124/mscl_v2_s8/runs/stage8_inc6/raw`; the uncompressed fill-test results in
  `/var/tmp/s24124/store/stage8_inc6/`.
* **The 16 reserved stocks:** extracted in `/wd/users/s24124/mscl_v2_fresh3`. The simpler simulators' 8-run outputs
  there exist but are **unread**; treat them as sealed.

### 10.6 Logs

* Decision logs with times:
  * `runs/rank2/NOTES.md`;
  * `runs/paper/NOTES_AFTER_FREEZE.md`;
  * `runs/rank/NOTES_AFTER_FREEZE.md`;
  * `runs/confirm/NOTES_AFTER_FREEZE.md`;
  * `reports/paper_programme.md`;
  * `reports/live_twin.md` (working log).
* Reports with PDFs: `reports/ranking_study.pdf`, `ranking_fix.pdf`, `ranking2_study.pdf`, `ranking3_hybrid.pdf`.
* A shorter overview: `reports/COAUTHOR_SUMMARY.md`.

### 10.7 State of the repository

* Branch `master`; last commit `f3af895` (live twin).
* **Uncommitted:** ranking studies, fix, hybrids, the 8-run look, the paper rewrite, this handover.
* No remote. A push needs a private repository and the deploy key added with write access.

---

## 11. Appendices

### A. Stock lists

* **Development:** AMD, MSFT, INTC, NVDA.
* **First confirmation:** AAPL, ADBE, AMZN, AVGO, CMCSA, COST, CSCO, EA, FB (era A) / META (era C), GOOG, MU, NFLX,
  PEP, PFE, PYPL, QCOM, SBUX, T, TSLA, VZ.
* **Sealed:** CSX, EBAY, EXC, MDLZ, GILD, MNST, FAST, XEL, AMAT, ADI, TXN, AMGN, PAYX, ROST, MAR, MCHP, IDXX, ISRG,
  REGN, VRTX, INTU, LRCX, KLAC, ORLY; stress BKNG.
* **Fresh 32:** ADP, ADSK, BIIB, CDNS, CHTR, CPRT, CTAS, CTSH, DLTR, ILMN, LULU, NTES, ODFL, PCAR, SIRI, SNPS, VRSK,
  WDAY, XRAY, ALGN, ASML, NXPI, MRVL, ON, TTWO, EXPE, INCY, JD, KHC, DXCM, AKAM, CHKP.
* **Fresh 16 (reserved, unread):** AAL, HBAN, NWSA, FITB, LKQ, NTAP, CHRW, TSCO, STX, TMUS, VRSN, ULTA, POOL, MELI,
  JBHT, ZBRA. FTNT and WDC were replaced by STX and JBHT, because another project's book extracts of those two
  existed.

### B. Glossary

* **Stock-era:** one stock in one era (2019–21 or 2025–26).
* **J:** mean over test days and 13 statistics of z². Another real day scores 2, a perfect 2-seed simulator 1.5,
  the true-mean forecast 1.
* **Jb / Jn (live twin):** J over the targeted (book) statistics / over the untargeted ones.
* **PDE:** RMS over the 45 tactic pairs of the error in the cost difference, in bp.
* **ρ:** Spearman correlation of the ten simulated against real mean tactic costs, per unit.
* **Regret:** real cost of the simulator's chosen tactic, scaled so that 0 = the real best and 1 = a random pick.
* **Exact-queue replay:** a hypothetical order placed in the recorded queue, with real messages replayed against it.
* **Half fit / LOO fit:** estimated on one fixed half of the days / on all days but the test day.
* **Resting (passive) bias:** simulated minus real cost of resting tactics. Negative = too cheap.
* **Persistence forecast:** the usual value for the time of day plus β × the last half hour's deviation.
* **Dry twin:** the same simulation on the same random numbers without the strategy or probe.

### C. Code names

| Code name | Meaning |
|---|---|
| `m0` | Poisson |
| `m1` | queue-reactive |
| `m3` | Hawkes queue-reactive |
| `m3qdr`, `m3qdrx` | Stage 7 backgrounds |
| `m3qdrkt` | the 10 Dec frozen recipe |
| `m3qdrktv` | **the paper model** |
| `m3qdrktm` | with price memory (not adopted) |
| `m3qdrktv_ja_hf` | ours in the second ranking test |
| `m3qdrktv_s_r` | the passive-bias fix |
| `labc` | agent layer |
| `tfx` | transformer arm |
| `hyb` / `hyb2` | hybrid designs 1 and 2 |
| M4, M5, M6, M7 | level-age multipliers, state-modulated excitation, queue-dependent market-order rate, queue-sized market orders |
| `place` / `analyze` | the ranking-test driver and its analysis |

### D. Predecessor project (context only; not compared in the paper)

A first study in November 2026 (repository `mscl_lob`, kept unchanged) used learned "mechanism-space" controllers
driving an aggregate executor, on Nasdaq ITCH and IEX data, judged by pre-registered impact-realism criteria.

* After repairs, the impact exponent was about 0.62–0.65 and stable across seeds, but the square-root amplitude was
  far too large (Y about 8–18).
* With an imposed square-root layer and a lasting-impact term, the version driven by the real labels passed all
  five criteria on fresh days. The learned model still failed by rule, mainly on the price slope late in the
  execution.
* The Nasdaq results did not replicate on IEX, and closing the loop showed no consistent effect.

Those outcomes motivated the order-level redesign documented here. Its full documentation is in `mscl_lob/docs/`.
