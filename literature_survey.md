# Literature survey: realistic limit order book simulation for pre-deployment strategy testing

**Scope.** Only what bears on building, calibrating and validating a single-venue LOB simulator in which trading
strategies execute. Portfolio choice, forecasting and macro models are excluded, as the brief requires. Bracketed
keys, e.g. [huang2015simulating], refer to [`key_references.bib`](key_references.bib). A per-paper matrix is in
[`literature_matrix.csv`](literature_matrix.csv), and the simulator-by-simulator comparison is in
[`existing_simulator_comparison.md`](existing_simulator_comparison.md).

**Method.**
* Foundational and survey works were collected from domain knowledge. Recent work (2023–2026) was searched on arXiv
  (q-fin.TR), PMLR / ICLR / ICAIF / ECAI proceedings, journal sites and exchange / regulator documents. The
  searches were run on 1 Dec 2026.
* Exchange rules were checked against regulator or exchange sources.
* Bibliographic details marked `verified 2026-12-01` in the bib file were checked online. The rest are standard
  references cited from knowledge and should be spot-checked before publication (`validation_checklist.md` V-LIT).
* The local copies of ABIDES and JAX-LOB / LOBS5 (`mscl_lob/baselines/ext/`) were read to check implementation
  claims.
* Four empirical probes on Nasdaq ITCH data (`analysis/empirical_evidence.md`, EV-01…EV-10) test claims where the
  literature disagrees or is silent.

**How each section ends.** With *What v2 takes* (adopt / adapt / reject and why). The closing section (§11) answers
questions 1–2 of the brief: what the literature establishes, and what is missing.

---

## 1. Limit order book mechanics (brief §3A)

### 1.1 The continuous double auction and priority rules

* **The continuous double auction (CDA).**
  * Most equity, futures and crypto venues run a continuous double auction: limit orders rest in a book, and an
    incoming order that crosses the opposite best price executes immediately against resting orders
    [gould2013limit; bouchaud2018trades, ch. 3; harris2003trading].
  * Trades occur only when an incoming (aggressive) order meets resting (passive) liquidity. The aggressor pays the
    spread, and the passive side is selected by a **priority rule**.
* **Price-time priority (FIFO)** is the default on US equity exchanges.
  * Nasdaq Rule 4757 ranks resting orders by price, then by display status (displayed before non-displayed at the
    same price), then by time [nasdaq2025rule4757].
  * Exchange-specific exceptions exist. Nasdaq's *Extended Life Priority* ranks qualifying displayed retail orders
    above other same-price orders. **Priority is therefore not purely price-time even on a FIFO venue.** EV-07
    found that 0.15–8 % of visible executions on 8 Dec 2025 did not hit the oldest known order at their price,
    with the most deviations on large-tick names.
* **Pro-rata and hybrid rules** are common in short-rate and some energy futures.
  * CME Globex supports FIFO, Pro-Rata, Allocation (top order + pro rata), Threshold Pro-Rata, FIFO with LMM and
    Configurable algorithms [cme2025matching].
  * Pro-rata rounding and minimum allocations matter for small orders.
* **Implication.** The matching rule is part of the *market profile*, not of the core engine.

### 1.2 Representations

* **Level 1 (top of book), L2 / market-by-price (MBP: aggregate size per price) and L3 / market-by-order (MBO:
  every order with an identifier)** are the standard data and state representations [gould2013limit;
  huang2011lobster].
* An MBP book cannot answer "how much volume is ahead of my order" without a model. An MBO book answers it exactly
  for the simulated orders.
* Data feeds differ:
  * Nasdaq TotalView-ITCH, IEX DEEP+ and CME MDP 3.0 MBO disseminate order-level messages
    [nasdaq2020itch; databento2025xnas].
  * Many crypto feeds and FI-2010 are MBP only [ntakaris2018benchmark].

### 1.3 Order types, lifecycle, validation

* **Order types.**
  * Core types: limit, market, marketable limit, immediate-or-cancel (IOC), fill-or-kill (FOK), post-only /
    add-liquidity-only, hidden / non-displayed, reserve (iceberg), pegged / midpoint peg.
  * Venue-specific types: IEX D-Peg (discretionary peg, which uses a crumbling-quote signal) [iex2020dpeg].
* **Lifecycle.** New → acknowledged → (partially) filled → filled / cancelled / expired, with modifications.
  * **Replace semantics matter.** On Nasdaq a replace (ITCH `U`) assigns a new order reference and loses time
    priority.
  * A size-only reduction (ITCH `X`, partial cancel) keeps priority.
  * IEX `M` modifies keep priority only when the size falls at the same price [iex2020dpeg; converter docstring in
    `mscl_lob` audit §4].
* **Validation rules.** Price increments (Reg NMS Rule 612, which gained a $0.005 increment for some stocks in 2024
  with phased compliance [sec2024tick]), lot sizes, price collars, Limit Up-Limit Down bands (Tier 1: 5 %, Tier 2:
  10 % above $3; 15-s limit state then a 5-min pause and reopening auction [luld2012plan]), self-trade prevention
  and maximum order sizes.
* **Hidden liquidity.**
  * Non-displayed and reserve orders are common. Their resting size is unobservable in public feeds; only their
    executions are seen [avellaneda2011forecasting].
  * EV-02 measured hidden executions at 19–35 % of executed volume.

### 1.4 Tick size

* **Large-tick assets** (spread almost always one tick) have long queues, and queue dynamics dominate price
  formation. **Small-tick assets** have wide spreads in ticks, so orders are placed at many prices inside and around
  the spread [eisler2012price; dayri2015large; bouchaud2018trades, ch. 6].
* The two regimes need different modelling granularity. Queue-reactive models were developed for large-tick assets
  [huang2015simulating; noble2026bridging].
* EV-04: AMD and MSFT (median spread 7 and 5 ticks) versus INTC and NVDA (one tick about 80 % of the time) on the
  same day.

### 1.5 Sessions and auctions

* **Sessions.** US equity venues run pre-market, an opening cross, continuous trading, a closing cross and
  post-market sessions.
* **Halts.** LULD trading pauses and market-wide circuit breakers interrupt continuous trading, which resumes by
  auction [luld2012plan].
* **Auction design.** Auction-based designs, e.g. frequent batch auctions [budish2015high], are an alternative
  market design and a useful contrast case.

**What v2 takes.**
* An MBO book on the real tick grid with integer sizes.
* Priority rules, order types, validation, sessions and halts configured per market profile.
* Explicit hidden-liquidity handling.
* Auctions deferred until auction data (NOII) are parsed (DR-19).

---

## 2. Order-flow modelling (brief §3B)

### 2.1 Zero-intelligence and Poisson models

* **Smith, Farmer, Gillemot & Krishnamurthy** (statistical ZI model) and **Farmer, Patelli & Zovko** (fitted to LSE
  data): Poisson arrivals of limit orders (uniform or power-law prices), market orders and proportional
  cancellations [smith2003statistical; farmer2005predictive; daniels2003quantitative; gode1993allocative].
  * The ZI model explains much of the cross-sectional variation in spread and price diffusion from order-flow rates
    alone.
  * But it produces no clustering, no long memory and an unrealistic book shape away from the best.
* **Cont, Stoikov & Talreja (CST)** [cont2010stochastic]: a Markov queueing model with Poisson rates that depend on
  the distance to the opposite best. It is analytically tractable (probabilities of a mid move, of execution before
  a price change).
* **Verdict.** Essential *baselines*. They are known to understate volatility clustering and to overstate
  mean-reversion of depth.

### 2.2 Queue-reactive (state-dependent Markov) models

* **Huang, Lehalle & Rosenbaum (HLR)** [huang2015simulating]:
  * Event intensities (limit, cancel, market) at each queue depend on the current queue sizes (in units of average
    event size).
  * Models I–III progressively add between-queue dependence and a *reference price* that moves when a queue
    depletes, with probability θ, and a reinitialisation of the book after moves.
  * Calibrated on French large-tick equities. It reproduces queue-size distributions and the mean-reversion of the
    price at high frequency, but needs the exogenous θ for the price dynamics.
* **Ergodicity and diffusive limits** for Markovian books [huang2015ergodicity; cont2013price;
  abergel2013mathematical].
* **Bodor & Carlier extensions.**
  * State-dependent order *sizes* [bodor2024novel]: in Bund futures, a stationary size distribution skewed to small
    orders makes queues deplete too slowly and simulated volatility too low.
  * A deep-learning conditional-intensity version that relaxes the independence across levels [bodor2025deep].
    The authors report a fitted square-root impact exponent of about 0.55 (R² 0.89).
* **Noble, Rosenbaum & Souilmi (2026)** [noble2026bridging] (verified 2026-12-01):
  * A practical, interactive QR simulator for large-tick assets that tracks queues up to four levels from the best.
  * Workflow framed as "project, estimate, validate, adapt".
  * It adds a feedback mechanism: a power-law-decaying memory of signed trade flow that modifies intensities. This
    reproduces concave impact during execution and partial reversion afterwards, which the original QR model lacks.
  * This is the most direct precedent for MSCL v2's design.
* **Sfendourakis (2025)** [sfendourakis2025multi]: couples a multi-dimensional QR book to a hidden efficient
  (Brownian) price. This gives transient impact for large market orders, but not permanent impact.
* **RL in QR simulators** [espana2025reinforcement]: QR models used as RL execution environments.
* **Verdict.**
  * The strongest empirically grounded family for *large-tick* books.
  * Weaknesses: dependence across levels, small-tick generalisation, lack of long memory, and impact without
    feedback (fixed by [noble2026bridging]).

### 2.3 Hawkes processes

* **Background.**
  * Self- and mutually-exciting point processes [hawkes1971spectra] capture clustering of order-book events.
    Reviews: [bacry2015hawkes; chakraborti2011econophysics].
  * Early LOB applications: resiliency after market orders [large2007measuring]; trades-through
    [toke2012modelling]; market making in a Hawkes order book [toke2011market]; long-time behaviour
    [abergel2015long].
* **Multivariate and high-dimensional fits.**
  * Rambaldi, Bacry & Lillo [rambaldi2017role]: volume-marked Hawkes.
  * Lu & Abergel [lu2018high]: 12-dimensional LOB Hawkes.
  * Bacry, Jaisson & Muzy [bacry2016estimation]: slowly decaying (power-law) kernels.
  * Achab et al. [achab2018analysis]: non-parametric branching matrices from integrated cumulants.
* **Criticality.**
  * Fitted branching ratios are close to 1 with power-law kernels [hardiman2013critical; filimonov2012quantifying]
    and lower with exponential kernels.
  * Near-unstable limits give rough volatility [jaisson2015limit].
  * El Karmi (2025) [elkarmi2025deterministic] (verified): couples a deterministic C++ matching engine to marked
    multivariate Hawkes order flow and finds that a nearly-unstable subcritical regime is needed for realistic
    clustering.
* **State-dependent Hawkes.**
  * Morariu-Patrichi & Pakkanen [morariupatrichi2022state]: the excitation and the event marks depend on a
    discrete book state, with exact likelihood and the `mpoints` software.
  * Wu, Rambaldi, Muzy & Bacry [wu2019queue]: queue-reactive Hawkes models, QR baselines plus excitation.
  * Muni Toke & Yoshida [toke2017modelling; toke2020analyzing]: Cox-type covariate-dependent intensities.
* **Matching-engine interaction.**
  * Jericevich, Chang & Gebbie [jericevich2021simulation] (verified) fed a 10-variate Hawkes order generator
    through the CoinTossX matching engine.
  * Market mechanics alter the orders and trades so much that a likelihood-ratio test practically rejects
    recovering the generating process from the output. **The process fed to the engine is not the process
    observed after matching.**
  * This is the reason v2 calibrates *through* the engine (closed loop), not only open loop
    (`calibration_methodology.md` §5).
* **Neural point processes.** Shi & Cartlidge [shi2022state] propose a state-dependent parallel neural Hawkes
  process for LOB event streams.
* **Verdict.**
  * Hawkes excitation is the best-supported mechanism for event clustering across time scales.
  * Pure Hawkes models without state dependence drift, because they do not react to depleted queues (`mscl_lob`
    needed caps and stabilisers, audit AUD-10).
  * The state-dependent or QR-Hawkes hybrid is the defensible combination.

### 2.4 Markov, semi-Markov and regime-switching models

* **Semi-Markov.** Semi-Markov models of the mid-price and queue dynamics replace exponential holding times with
  general distributions [fodra2015semi; swishchuk2017semi]. This is useful because inter-event times are far from
  exponential (EV-08: heavy mass below 1 ms).
* **Regime switching.** In LOB microstructure, regime switching is mostly handled through intraday seasonality and
  through volatility or activity states rather than formal latent-regime models. The literature on latent regimes
  *in LOB event intensities* is thin.
* **v2's handling.** Regimes enter as observable state (intraday time, realised activity) and as calibrated
  per-window parameter sets for stress testing (`stress_testing.md`).

### 2.5 Long-memory order flow

* **Trade-sign long memory.** Trade signs have a long-memory autocorrelation C(ℓ) ∝ ℓ^(−γ) with γ ≈ 0.2–0.7
  [lillo2004long; bouchaud2004fluctuations; bouchaud2018trades, ch. 10].
* **Splitting, not herding.** Tóth et al. [toth2015why] show that this comes mainly from **order splitting** by the
  same investors, not herding.
* **The LMF mechanism.** Lillo, Mike & Farmer [lillo2005theory]: metaorders with a power-law size tail
  P(L > x) ∝ x^(−α) give γ = α − 1.
* **Implication.** A background population of split metaorders is the *mechanism*-level way to generate long
  memory. A long-memory kernel imposed on signs is the reduced-form way.
* `mscl_lob` generated sign-ACF exponents of 0.13–0.27 versus 0.90 real, with an ambiguous reading (`docs/06`
  M-14).

### 2.6 Empirical, non-parametric and deep generative order flow

* **Empirical replay** (market replay) is exact but non-reactive [balch2019evaluate].
* **Deep generative models** learn the conditional distribution of the next message(s) from data:
  * LOBS5: a token-level autoregressive state-space model [nagy2023generative];
  * TRADES: diffusion [berti2025trades];
  * MarS / LMM: an order-level foundation model [li2025mars];
  * GANs [coletta2021towards; coletta2022learning; cont2023limit];
  * an RNN [hultin2023generative];
  * FlowLOB: flow matching on L2 [wang2026flowlob].
* **Benchmark results.** LOB-Bench [nagy2025lobbench] finds autoregressive deep models closest to real data on
  distributional metrics among those benchmarked. It also finds a discriminator score that remains hard to pass.
* **Open problems.**
  * Controllability and reaction to *out-of-distribution* agent actions [coletta2023conditional].
  * Generation cost: `mscl_lob` measured LOBS5 at about 0.6 s per message for batch-1 generation.
  * No guarantee of mechanical consistency unless the output goes through a matching engine.
  * Interpretability of what drives execution outcomes.

### 2.7 Comparison of order-flow model classes

Ratings are from the literature above and EV-xx, for the purpose of strategy testing.

| Class | Arrivals / clustering | Cancels (order-level) | State reaction | Long memory | Reacts to strategy | Calibration identifiability | Cost | v2 role |
|---|---|---|---|---|---|---|---|---|
| Poisson ZI / CST | No clustering | Proportional hazard | Distance only | No | Mechanically only | High | Very low | Baseline B-0 |
| Non-homogeneous Poisson | Intraday shape only | As above | No | No | Mechanically | High | Very low | Seasonality component |
| QR (HLR Models I–III) | Through state only | Per-queue intensity | Strong (queues) | No | Through queues | High (occupation-time MLE) | Low | Baseline B-1; component of primary |
| QR + sizes (Bodor–Carlier) | As QR | As QR | Queues → sizes | No | Through queues | High | Low | Component of primary |
| Hawkes (pure) | Strong | Type-level | No (drifts) | Power-law kernels | Through excitation | Medium (baseline / branching trade-off; AUD-11) | Medium | Ablation only |
| State-dependent / QR-Hawkes | Strong | Per-queue + excitation | Strong | Partial | Both | Medium | Medium | **Primary candidate** (DR-07) |
| QR + flow-feedback kernel ([noble2026bridging]) | Through state | Per-queue | Strong | Partial (through impact memory) | Yes (impact) | Medium | Low–medium | **Primary candidate** (DR-07, DR-08) |
| Semi-Markov | Holding times | — | Yes | No | Mechanically | Medium | Low | Diagnostic for inter-event times |
| Metaorder population (LMF) | — | — | — | Yes, mechanism | Yes (competition for liquidity) | Low (metaorders unobserved) | Low | Background layer (DR-13) |
| Deep generative (LOBS5, TRADES, MarS) | Learned | Learned (if MBO) | Learned | Learned | Learned, OOD risk | Not interpretable | High | External baseline (Experiment 11) |

**What v2 takes.**
* **Primary order-flow model:** a state-dependent marked point process. Its parts are QR baselines in real ticks and
  lots, intraday seasonality, Hawkes excitation, state-dependent sizes and price offsets, an order-selection model
  for cancellations, and a signed-flow memory term that feeds back into intensities.
* **Selection:** out-of-sample likelihood and the benchmark decide between it and its ablations. Sophistication
  does not.
* Deep generators are external baselines, not the core.

---

## 3. Order-book dynamics and price formation (brief §3C)

### 3.1 Stylised facts of the book

* **Book shape.** The average depth is hump-shaped away from the best on many markets
  [bouchaud2002statistical; biais1995empirical].
* **Placement.** Limit-order placement relative to the best has a power-law tail [zovko2002power].
* **Queue sizes.** Queue sizes at the best have heavy-tailed distributions, and queue sizes at the best and second
  levels depend on each other [huang2015simulating].
* **Spread and volatility.** The spread tracks volatility per trade, s ∝ σ₁ in steady state
  [wyart2008relation; bouchaud2018trades, ch. 17].
* **Seasonality.** Intraday seasonality is strong: U-shaped activity and volatility, a wide spread at the open
  [biais1995empirical; bouchaud2018trades].

### 3.2 Mid-price, microprice and imbalance

* **Queue imbalance** I = (q_b − q_a)/(q_b + q_a) at the best predicts the direction of the next mid move,
  especially for large-tick assets [gould2016queue; lipton2013trade].
* **Microprice.** The micro-price [stoikov2018micro] is a martingale-corrected adjustment of the mid using
  imbalance and spread.
* **Order-flow imbalance (OFI).**
  * Over short intervals, OFI is linearly related to mid-price changes, with a slope inversely proportional to
    depth [cont2014price].
  * Multi-level and deep versions improve the fit [xu2019multi; kolm2023deep].
  * Cross-impact across stocks exists but is mostly explained by own OFI [cont2023cross].

### 3.3 Price changes caused by order-book events

* **Event-type impact.** Eisler, Bouchaud & Kockelkoren [eisler2012price] decompose impact by event type: market
  orders, limit orders and cancellations all have impact, with different signs and sizes.
* **Response function.** The response function R(ℓ) = E[ε_t (m_{t+ℓ} − m_t)] rises and saturates
  [bouchaud2004fluctuations].
* **Propagator.** The propagator / transient-impact model reconciles long-memory signs with diffusive prices
  [bouchaud2004fluctuations; taranto2018linear].
* **Information.** Price discovery through informed flow [kyle1985continuous; glosten1985bid;
  hasbrouck1991measuring] means that part of the impact is permanent.

### 3.4 Resiliency and liquidity dynamics

* After a large market order, the book replenishes, with half-lives from seconds to minutes depending on asset and
  regime [large2007measuring; biais1995empirical; obizhaeva2013optimal].
* Resiliency is itself state- and time-dependent.

### 3.5 Volatility clustering and intraday patterns

* **Clustering.** Volatility clusters, with a slowly decaying ACF of |r| [cont2001empirical]. Hawkes and
  near-critical dynamics can generate it from order flow [jaisson2015limit; hardiman2013critical].
* **Seasonality.** It must be modelled explicitly (non-homogeneous baselines), not left to emerge.

**What v2 takes.**
* The mid-price, spread, microprice and imbalances are *derived* from the book (DR-08).
* The response function, OFI-price slope, event-type impact and resiliency curves become *validation metrics*, not
  inputs (`benchmark_metrics.md`).
* No exogenous price process by default. An optional latent reference price, in the spirit of HLR's θ and
  [sfendourakis2025multi], is allowed only as a documented, ablated component for fragmented equities (DR-22).

---

## 4. Market participants and order-flow behaviour (brief §3D)

### 4.1 Liquidity providers and market makers

* **Inventory models.** Inventory-sensitive quoting [avellaneda2008high; gueant2013dealing] and its LOB
  extensions [cartea2015algorithmic] describe how market makers skew quotes with inventory.
* **HFT market making.**
  * HFT market makers are a large share of passive volume [menkveld2013high; brogaard2014high].
  * They cancel quickly. Fleeting orders, cancelled within ms, are common [hasbrouck2009technology;
    hasbrouck2013low]; EV-08 found 27–46 % of cancelled orders living under 1 ms.

### 4.2 Liquidity takers and institutional execution

* **Metaorders.** Institutional metaorders are split over hours to days [bacry2015market; toth2015why]. Their
  impact follows the square-root law (§6).
* **Retail flow.** Retail flow is partly internalised off-exchange in US equities. On-exchange retail interacts
  with special priority classes, e.g. Nasdaq ELO.

### 4.3 HFT, latency races and strategic placement

* **Latency races.** Latency-arbitrage races occur about once a minute per symbol on FTSE 100 stocks. The winner
  usually leads by 5–10 µs, and the races cost about 0.5 bp of trading volume [aquilina2022quantifying]
  (verified). The arms race follows from continuous-time matching [budish2015high].
* **Latency and placement.** Latency affects optimal placement and the value of queue position
  [moallemi2013cost; lehalle2017limit; cartea2021shadow; bonart2017latency]. Random latencies make the queue order
  of near-simultaneous orders uncertain [zhou2026queuing] (verified).
* **Strategic placement.** Strategic limit-order placement equilibria [parlour1998price; foucault1999order;
  foucault2005limit; rosu2009dynamic; parlour2008limit] explain the trade-off between execution probability and
  price.

### 4.4 Agent-based LOB models

* **Heterogeneous agents.** Chartists, fundamentalists and noise traders [chiarella2009impact; preis2006multi;
  leal2016rock; mcgroarty2019high], E-mini flash-crash ABMs [paddrik2012agent; kirilenko2017flash], and latency
  arbitrage [wah2013latency].
* **Herding.** [kirman1993ants] is a classic mechanism, but [toth2015why] finds splitting dominates herding in
  equity order flow.
* **What these models show.** They reproduce stylised facts qualitatively. Calibration is usually by moment
  matching on a few statistics, and identification of agent parameters is weak [platt2020comparison;
  fagiolo2019validation; grazzini2017bayesian; lamperti2018agent].

### 4.5 Minimum agent set

* The brief asks for the minimum set of agent types needed. The literature supports three distinct sources of
  order-flow structure:
  1. **reactive liquidity provision and cancellation**, which a state-dependent statistical background flow
     captures (§2.2–2.3);
  2. **persistent directional flow from split metaorders**, which needs a metaorder population with a power-law
     size tail (§2.5);
  3. **strategic liquidity withdrawal and inventory-driven quoting** under stress. Explicit market-maker agents are
     needed only if (1) does not reproduce withdrawal episodes.
* Fundamental-value / chartist agents, as in ABIDES, add an exogenous price oracle. This conflicts with "prices
  emerge from the book" unless the oracle is itself justified.

**What v2 takes.** DR-13: a statistical background flow, plus a metaorder population, plus optional strategic
market makers. Each layer is kept only if Experiment 12 (ablation) shows that it improves fidelity
(`background_agents.md`).

---

## 5. Queue dynamics and execution modelling (brief §3E)

### 5.1 Fill probability and execution time

* **Survival and first-passage models.**
  * Lo, MacKinlay & Zhang [lo2002econometric]: limit-order execution times are poorly described by first-passage
    times of a price diffusion. Survival models with covariates do better.
  * Earlier: [cho2000probability; handa1996limit; harris1996market].
* **Deep survival models** estimate time-to-fill from book features:
  * an RNN [maglaras2022deep];
  * a convolutional Transformer with a monotone decoder, including in-spread orders, which shows that common
    survival metrics are improper [arroyo2024deep] (verified);
  * KANFormer [zhong2025kanformer].
* **Confounding.** All of these are estimated on *real orders*, whose cancellation is decided by their owners. EV-09
  shows that real-order fill rates even change direction with queue size between tick regimes.
* **v2's reference instead.** Execution validation uses non-cancelling hypothetical orders replayed through MBO data
  (EV-06), with the real-order survival models as secondary comparisons.

### 5.2 Queue position

* **Value of position.** Queue position has economic value of the order of half a spread for large-tick assets
  [moallemi2017model; huang2019glosten] (verified).
* **Position dynamics.** Queue-position dynamics and related queues are analysed in [guo2015dynamics] and
  [cont2017optimal] (optimal order placement across levels and venues).
* **MBP approximations.** Backtesting practice with MBP data uses *probabilistic queue models*. For example,
  hftbacktest's `PowerProbQueueModel` estimates the share of a queue decrease that happened ahead of the order as
  f(back) / (f(back) + f(front)), with f(x) = x^n [hftbacktest2025] (verified). These models need a free
  parameter tuned against live fills.
* **With MBO data, the model is unnecessary** for replayed queues, and in a generative simulator the order-selection
  model of cancellations decides it (DR-05).

### 5.3 Adverse selection and trade-through effects

* Passive fills are adversely selected: fills cluster before moves against the passive side
  [glosten1985bid; lehalle2017limit; cartea2015algorithmic].
* A fill caused by a sweep that trades through the price is followed by an adverse move by construction.
* EV-06: for a never-cancelling order joining the best on NVDA, the price traded through its level within 1 s /
  10 s in 37 % / 75 % of entries (INTC: 9 % / 40 %). Fills of resting orders therefore often coincide with adverse
  moves. Markouts conditional on fill are measured in Experiment 5.

### 5.4 Latency

* **Latency layers.** Order entry, acknowledgement, market-data feed and cancel latencies are separate and
  asymmetric. Their distributions have heavy tails and depend on message rates.
* **Simulation precedents.** ABIDES models pairwise latency with a cubic jitter model (read in
  `abides_core/latency_model.py`). hftbacktest uses order-entry / response latency models interpolated from live
  data [hftbacktest2025]. MAXE studies latency effects in a C++ agent-based simulator [belcak2022fast].

**What v2 takes.**
* Strategy orders are ordinary MBO orders (DR-04).
* Background cancels select specific orders (DR-05).
* Latency layers are explicit and configurable (DR-12).
* Exact-queue MBO replay is the model-free execution reference (DR-10).
* No probabilistic fill model is used inside the generative simulator.

---

## 6. Market impact and liquidity (brief §3F)

### 6.1 Metaorder impact

* **The square-root law.** The peak impact of a metaorder of size Q, executed over a horizon, is approximately
  I ≈ Y σ_D (Q/V_D)^δ with δ ≈ 0.4–0.7 and Y of order 1 across markets
  [almgren2005direct; toth2011anomalous; zarinelli2015beyond; bouchaud2018trades, ch. 12].
* **Crossover.** It crosses over to linear for small participation [bucci2019crossover].
* **Decay.** After execution, impact decays to about ½–⅔ of the peak [moro2009market; bershova2013non;
  bacry2015market].
* **Theory.**
  * Latent-liquidity models give a microfoundation [toth2011anomalous; donier2015fully].
  * Propagator models with power-law kernels G(t) ∝ t^(−β) [gatheral2010no; gatheral2012transient;
    bouchaud2004fluctuations].
  * Linear transient impact with exponential resilience [obizhaeva2013optimal; alfonsi2010optimal].
  * Linear temporary plus permanent impact [almgren2001optimal].
* **Data requirement.** Estimating metaorder impact requires *proprietary* metaorder data: broker or fund execution
  records, or account-level data. Public MBO data do not identify metaorders. `mscl_lob`'s attempt to estimate impact
  kernels from public flow was poorly identified (audit §2, point 3).

### 6.2 Event-level and aggregate impact

* **Observable from public data.** The impact of individual events (§3.3) and the aggregate impact of signed
  volume over a window can be estimated from public data [patzelt2018universal; cont2014price].
* **Pathwise counterfactual impact.**
  * Leclère, Ouazzani Chahdi, Rosenbaum & Szymanski [leclere2026exact] (verified) derive exact conditional
    simulation of point processes under perturbed intensities, using a thinning representation of the latent
    Poisson measure.
  * Counterfactual paths with and without a strategy share their randomness. This gives *pathwise* market-impact
    estimates for aggressive, passive and mixed strategies.
  * This is the principled version of `mscl_lob`'s common-random-number pairing, and it is adopted in v2's impact
    measurement (`price_formation.md` §6).

### 6.3 Execution costs

* **Implementation shortfall** is measured against the decision or arrival price [perold1988implementation].
* **Effective and realised spreads** follow [bessembinder2003issues; hasbrouck2007empirical].
* **Production estimates.** Trading-cost estimates from production data [frazzini2018trading] give realistic
  magnitudes for comparison.

**What v2 takes.**
* Impact is an **output** of the simulator (DR-08).
* Validation uses only what public data can identify: event-level response functions, OFI slopes, resiliency
  curves, and the impact of large observed sweeps.
* Metaorder-level laws (the square-root law, the decay ratio) are **external literature diagnostics**, reported
  with their provenance. They are never calibration targets, unless proprietary metaorder data become available
  (`calibration_methodology.md` §6).

---

## 7. Existing simulators and frameworks (brief §3G)

The detailed comparison is in [`existing_simulator_comparison.md`](existing_simulator_comparison.md). A recent
review [jain2024review] (verified) classifies LOB simulation models by methodology and summarises the stylised facts
used to test them; it singles out price impact as the effect that matters most for algorithmic trading. Its
taxonomy is broadly the one used here.

| Family | Representatives | Key property | Main limitation for v2's purpose |
|---|---|---|---|
| Agent-based, discrete-event | ABIDES [byrd2020abides; amrouni2021abides], PyMarketSim [mascioli2024financial], MAXE [belcak2022fast] | Interactive; explicit latency; full matching | Exogenous fundamental oracle drives prices; agent parameters weakly calibrated; Python speed (ABIDES) |
| GPU replay engines | JAX-LOB [frey2023jaxlob] | Thousands of books in parallel, LOBSTER replay with agent orders | Replay is non-reactive without a generative model; fixed-capacity arrays |
| Deep generative + engine | LOBS5 on JAX-LOB [nagy2023generative], TRADES / DeepMarket [berti2025trades], MarS [li2025mars], CGAN world agents [coletta2022learning], FlowLOB [wang2026flowlob] | Learned reactivity | Cost, OOD behaviour, opaque impact mechanism; benchmarks mostly distributional |
| Statistical (QR / Hawkes) + engine | QR simulator [noble2026bridging], Hawkes + C++ engine [elkarmi2025deterministic], CoinTossX + Hawkes [jericevich2021simulation], mbt-gym (model-based) [jerome2023mbtgym] | Interpretable, calibratable, fast | Large-tick focus (QR); calibration-through-engine gap |
| Backtesting frameworks | hftbacktest [hftbacktest2025], NautilusTrader [nautilus2025] | Real-data replay, latency and queue models, production-grade engineering | Non-reactive (no market response to the strategy); MBP queue position is modelled, not known |
| Previous own work | `mscl_lob` (audit) | Pre-registered interventional tests | Aggregate book, imposed impact |

**Recurring gaps across simulators:**
1. Interactivity and realism are rarely achieved together. Replay is realistic but non-reactive; ABMs are reactive
   but weakly calibrated.
2. Queue position is exact only in order-level engines, and fill realism is rarely *validated* against a model-free
   reference.
3. Impact is either absent, imposed, or learned opaquely. It is rarely validated against identifiable quantities.
4. Benchmarks are dominated by marginal distributions and discriminators [vyetrenko2020get; nagy2025lobbench].
   Conditional, interventional and execution fidelity are rare.

---

## 8. Exchange mechanics and market data (brief §4)

See [`lob_mechanics.md`](lob_mechanics.md) for the full specification.

| Mechanism | Source | v2 handling |
|---|---|---|
| Price-display-time priority, ELO | Nasdaq Rule 4757 [nasdaq2025rule4757] | Profile `nasdaq_equity`: priority tiers |
| Tick size $0.01 (≥ $1); $0.005 second increment adopted 2024, compliance deferred by exemptive orders in Nov 2025 and Jun 2026 | Reg NMS Rule 612 [sec2024tick; sec2025exemptive; sec2026exemptive] | Tick table per profile with an effective date; **current compliance date unverified** |
| Round-lot definition by price tier | Reg NMS amendments [sec2024tick] | Lot table per profile with an effective date (unverified) |
| LULD bands (5 % / 10 % above $3; 20 % for $0.75–3), limit state 15 s, pause 5 min, doubled near open / close | LULD Plan [luld2012plan] | Price-band validation + halt state machine |
| Access-fee cap (Rule 610; reduced by the 2024 amendments) | [sec2024tick] | Fee schedule per profile |
| IEX 350 µs speed bump, D-Peg with crumbling-quote indicator | IEX filings [iex2020dpeg] | Not a primary profile (audit §2, point 4) |
| CME matching algorithms (FIFO, pro-rata, allocation, LMM) | CME documentation [cme2025matching] | Profile `cme_futures` (future) |
| ITCH 5.0 message set; ns timestamps | Nasdaq spec [nasdaq2020itch] | Data ingestion |

---

## 9. Data (brief §7)

See [`dataset_comparison.md`](dataset_comparison.md).

| Dataset | Notes |
|---|---|
| LOBSTER [huang2011lobster] | The de facto academic standard for Nasdaq MBO-derived data |
| FI-2010 [ntakaris2018benchmark] | MBP, normalised, no messages. A forecasting benchmark, unsuitable for order-flow calibration |
| Databento XNAS.ITCH and GLBX.MDP3 [databento2025xnas] | MBO for Nasdaq since 2018 and for CME. Usage-based licence |
| Nasdaq public ITCH sample files | Used by `mscl_lob`. Order-level but only a handful of days |
| Deep-learning benchmark datasets [prata2024lob] | Built for prediction, not simulation |

---

## 10. Validation and realism metrics

* **Stylised-fact metrics.** Vyetrenko et al. [vyetrenko2020get] proposed realism metrics for LOB simulators:
  return distributions, volatility clustering, order-volume and inter-arrival distributions, and intraday patterns.
* **LOB-Bench.** LOB-Bench [nagy2025lobbench] standardised distributional metrics (spread, volumes, imbalance,
  inter-arrival times), a discriminator score, and market-impact response functions on LOBSTER-format data.
* **General statistical tools.**
  * Two-sample tests for distributions and processes: energy distance [szekely2013energy], MMD
    [gretton2012kernel], signature-based MMD for path laws [chevyrev2022signature], and classifier two-sample tests
    [lopezpaz2017revisiting].
  * Point-process goodness of fit by time rescaling [brown2002time; ogata1988statistical].
  * Dependent-data resampling: block / stationary bootstrap [kunsch1989jackknife; politis1994stationary].
  * Multiplicity control [holm1979simple; benjamini1995controlling].
  * Equivalence tests [schuirmann1987comparison].
  * Survival comparisons [kaplan1958nonparametric].
* **Calibration of simulation models.** Simulated moments [mcfadden1989method], indirect inference
  [gourieroux1993indirect], Bayesian ABM estimation [grazzini2017bayesian], ML surrogates [lamperti2018agent],
  comparisons of calibration methods [platt2020comparison], and simulation-based inference [cranmer2020frontier].
* **What is missing in practice.** Acceptance thresholds tied to *real-data variability*, conditional and joint
  metrics, and execution fidelity. v2's benchmark adds these (`benchmark_design.md`).

---

## 11. Synthesis

### Q1. What does the literature establish about realistic LOB simulation?

| Finding | Strength | Key sources |
|---|---|---|
| Event intensities depend strongly on the book state (queue sizes, spread, imbalance) | **Established** | huang2015simulating; cont2010stochastic; toke2017modelling; bodor2024novel |
| Order flow is clustered at many time scales; Hawkes excitation captures it, near-critical | **Established** | bacry2015hawkes; hardiman2013critical; jaisson2015limit |
| Trade signs have long memory, mainly from metaorder splitting | **Established** | lillo2004long; toth2015why; lillo2005theory |
| Price changes are explained to first order by OFI scaled by depth; queue imbalance predicts the next move | **Established** | cont2014price; gould2016queue; stoikov2018micro |
| Metaorder impact is concave (≈ square root) and partly transient | **Established** (from proprietary data) | toth2011anomalous; almgren2005direct; zarinelli2015beyond; bacry2015market |
| Large- and small-tick assets need different modelling granularity | **Established** | eisler2012price; dayri2015large; EV-04 |
| QR models need an extra mechanism (reference price or flow feedback) to produce impact and diffusive prices | **Established** | huang2015simulating; noble2026bridging; sfendourakis2025multi |
| The matching engine alters a generated flow enough that model recovery fails | **Shown once** | jericevich2021simulation |
| Deep generative models match marginal statistics best among benchmarked models but remain distinguishable | **Shown (one benchmark)** | nagy2025lobbench |
| Queue position has economic value of order half a spread | **Shown** | moallemi2017model; huang2019glosten |
| Latency races are frequent and economically material | **Shown (FTSE 100)** | aquilina2022quantifying |
| Counterfactual impact can be computed pathwise with shared randomness | **New method (2026)** | leclere2026exact |

### Q2. What is missing or insufficiently realistic in existing simulators?

1. **Order-level execution realism validated against a model-free reference.** No surveyed simulator validates its
   passive fills against exact-queue replay of hypothetical orders. EV-06 shows that naive alternatives err by up
   to 2–3×.
2. **Impact that is emergent *and* checked against identifiable quantities.** Simulators either impose impact
   (`mscl_lob`, ABIDES's oracle), learn it opaquely (deep generators), or produce none (pure QR, replay).
3. **Small-tick order-level generative models.** QR work concentrates on large-tick assets. Small-tick names, where
   most orders land inside a wide spread, lack an equally validated statistical simulator.
4. **Hidden liquidity and priority classes.** These are rarely modelled, though they carry 19–35 % of executed
   volume (EV-02) and explain up to 8 % of non-FIFO executions (EV-07).
5. **Latency as a first-class mechanism with realistic distributions** in calibrated (not toy) simulators.
6. **Benchmarks with acceptance criteria tied to real-data variability, covering conditional, temporal and
   execution fidelity.** Discriminators saturate (`mscl_lob` M-10) or are hard to interpret.
7. **Calibration through the engine.** Open-loop estimates do not survive closed-loop simulation
   ([jericevich2021simulation]; `mscl_lob` AUD-11). Few works report closed-loop calibration diagnostics.
8. **Honest scope statements.** The single-venue book versus a fragmented market, and the absence of metaorder
   ground truth in public data, are rarely stated.

These gaps define MSCL v2's contribution. v2's novelty does not come from a new model class. It comes from
assembling established mechanisms on an exact matching engine, calibrating them through the engine, and validating
execution and impact against model-free and identifiable references.
