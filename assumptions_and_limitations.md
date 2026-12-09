# Assumptions and limitations

This document is the register required by SC-14 and G-01. Every modelling assumption has an ID (AS-xx), its type,
the evidence for it, how it is tested, and its expected direction of bias where known. §3 answers the brief's
question 7: **what limitations remain between simulation results and live-market performance?**

**Types:**
* **EX**: exchange- or regulation-defined (low risk, but must be checked for the simulated date);
* **EMP**: supported by data;
* **MOD**: modelling assumption;
* **UNV**: unverified fact.

## 1. Assumption register

| ID | Assumption | Type | Evidence / reason | Tested in | Likely bias if wrong |
|---|---|---|---|---|---|
| AS-01 | Tick, lot and priority rules are those of the profile for the simulated date; the $0.005 increment and the amended round-lot tiers are flagged unverified | EX / UNV | `lob_mechanics.md` §2.1–2.2; [sec2024tick; sec2025exemptive; sec2026exemptive] | V-MECH | Wrong queue lengths and spreads for affected stocks |
| AS-02 | Market orders are protected by a collar (profile parameter) | MOD | Nasdaq has protections; the value is not modelled from data | T-9; sensitivity | Sweep depth of rare huge orders |
| AS-03 | Background orders get ELO priority with a calibrated probability (ITCH has no ELO flag) | MOD | EV-07; Rule 4757 | Stage 2 EV-07 diagnosis; EXP-1 RC-2 | Queue advance for strategy orders on large-tick names (up to 0.04–0.05 in fill probability on INTC, EV-07) |
| AS-04 | Same-nanosecond arrivals are ordered by a random but reproducible tie key | MOD | [zhou2026queuing]; EV-03 | T-13; sensitivity (strategy-first / strategy-last) | Race outcomes for ultra-low-latency strategies |
| AS-05 | Background reaction delay is contained in the estimated intensities (exchange-time states); the generator reacts to the current state | MOD | Estimation uses exchange-timestamped states | EXP-12 (delays 10 µs – 1 ms) | Over-fast background reaction to strategy orders |
| AS-06 | **Anonymity:** the background reacts to strategy flow as it reacts on average to observed flow of the same type, size and state | MOD | Anonymous feeds [glosten1985bid]; [noble2026bridging] | Only testable with strategy live data (`strategy_testing.md` §8) | Impact mis-stated if real counterparties treat the strategy's flow as more or less informed |
| AS-07 | No information channel beyond AS-06; permanent impact arises only from slow flow memory and the metaorder layer | MOD | `price_formation.md` §4 | EXP-6 diagnostics vs literature decay ratios | Permanent impact possibly understated |
| AS-08 | Metaorders are unobserved; L-B sizes are Pareto with α from the LMF relation; signs independent across metaorders; participation from a prior | MOD | [lillo2005theory; toth2015why]; no account IDs | EXP-7 (sign ACF); EXP-12; CHI-X broker check | Long-memory and competition-for-liquidity effects mis-sized |
| AS-09 | Hidden resting volume is unobservable; hidden lifetime is set equal to the displayed lifetime at the same price | MOD | EV-02; `order_flow_models.md` §4 | Sensitivity ×0.5 / ×2 (EXP-12); hidden-share match (EXP-5) | Marketable-order costs (more hidden ⇒ cheaper); passive queue competition |
| AS-10 | Latency profiles are assumptions unless the user supplies logs | MOD | No public participant latency data; bounds from [aquilina2022quantifying; iex2020dpeg]; EV-08 | Latency sweep (EXP-10) | Any latency-sensitive result |
| AS-11 | Parameters are stationary within an era block apart from seasonality, state dependence and explicit regime sets | MOD | `mscl_lob` §6.17 (within-era transfer) | EXP-10 across periods | Results do not transfer across eras |
| AS-12 | Single venue: away-market quotes and trades do not move the simulated book (no exogenous reference price by default) | MOD | Scope (brief §1); DR-22 | EXP-4 price fidelity; closed-book profile (DR-03) | Understated volatility and "unexplained" price moves for fragmented equities |
| AS-13 | LULD uses the venue BBO in place of the NBBO | MOD | Single venue | T-12 | Timing of limit states |
| AS-14 | No order protection (Rule 611), routing, ISO or round-lot dissemination effects | MOD | Scope | — | Execution paths of routable orders |
| AS-15 | Off-exchange (TRF) volume is excluded; "daily volume" in impact diagnostics is on-venue volume | MOD | ITCH content | Labelled in reports | Participation rates overstated vs consolidated volume |
| AS-16 | Auctions not simulated; evaluation window 09:45–15:45 | MOD | DR-19 | — | Open and close strategies cannot be evaluated |
| AS-17 | Reserve-order refresh appears as a new order at the tail of the displayed queue | UNV | `lob_mechanics.md` §2.3 | V-MECH; EV-07 diagnosis | Queue position of reserve orders |
| AS-18 | Post-only marketable orders are rejected (not slid) by default | MOD | Profile option | T-9 | Passive-fill rate of post-only strategies |
| AS-19 | Initial book: the real snapshot at t₀ (M4), or a warm-up of ≥ 30 min of simulated flow from a real snapshot (M3) | MOD | Avoids synthetic book shapes | EXP-3 (state occupation after warm-up) | Early-window statistics |
| AS-20 | Strategy computation delay defaults to 0 beyond the latency profile | MOD | User-configurable | — | Over-fast strategy reactions |
| AS-21 | Fee schedules are entered from published documents per date; there are no built-in defaults | EX / UNV | `lob_mechanics.md` §2.8 | V-MECH | Net P&L of rebate-dependent strategies |
| AS-22 | Raw-data converters are correct within their integrity counters; the CHI-X layout is reverse-engineered | EMP / UNV | Converter checks (audit §4) | EXP-1 RC-1; integrity reports | Quarantined days; CHI-X results provisional |
| AS-23 | One instrument per simulation; no cross-impact or cross-asset signals | MOD | Scope (brief §1) | — | Strategies using cross-asset signals cannot be evaluated |
| AS-24 | The background does not adapt across days to a recurring strategy (no learning or crowding response) | MOD | Calibrated stationary population | Multi-strategy crowding test (I-07) | Alpha decay and adverse reaction to a known strategy understated |
| AS-25 | EV-01…EV-09 come from one day and four stocks; they motivate design, not parameters | EMP (limited) | `analysis/empirical_evidence.md` | Re-measured in Stage 9 | Design choices may need revisiting |
| AS-26 | Each strategy's order-entry, report and feed channels are FIFO. All messages of one engine batch share one latency draw per channel (one packet) | MOD | OUCH / FIX over TCP; MoldUDP64 sequenced feeds | Kernel tests K-5, FIFO stress (`reports/stage6_increment2.md`) | A cancel can be delayed by the order ahead of it on the same session. Packet-level draws remove intra-packet dispersion |
| AS-27 | One exchange clock for all participants. No clock skew, packet loss, gap recovery or gateway throttling (stress scenarios ST-11 / ST-12 add load-dependent latency only) | MOD | Scope; GAP-7 | — | Infrastructure failures and timestamp errors are not represented |
| AS-28 | M2 (replay + injection) adjustment rules: real executions first fill simulated orders with priority over their target; consumed volume moves to the next order in the queue or is dropped; real cancels of consumed volume are dropped; volume left on a real order when the real stream ends it is removed. The real flow does not react to simulated orders | MOD | `simulator_architecture.md` §3; exact-queue rules (a)–(c) | M2-1…M2-6, R-1, R-3 (`reports/stage6_increment5.md`) | M2 is a mechanical lower bound on impact. A large simulated order empties the book (example in test PR-2) |
| AS-29 | In replay runs, simulated order ids start at 2⁴⁰, above every real ITCH order reference. **Since Stage 8 increment 2** strategies see public ids (AS-37), in which real and simulated orders are indistinguishable | MOD | Id collision avoidance | PF-2 / firewall tests (`reports/stage8_increment2.md`) | None left for strategies; the engine-id range still separates them in the event log |
| AS-30 | The aggressor side of an execution group with only hidden executions is inferred from its average price against the displayed quotes before it (at or above the ask: buyer; at or below the bid: seller; otherwise by the side of the mid). At the exact midpoint it is unknown. The side field of ITCH non-cross trade messages (`P`) is not used, in real or simulated data | EMP | Nasdaq fills that field with `B` whatever the resting side (7,178 of 7,178 on AAPL, 30 Dec 2019); the flow observer uses public events only (`crates/mscl-flow/src/observe.rs`) | O-1, O-2 (`reports/stage7_increment1.md`) | Hidden-only groups at the midpoint have no aggressor side, and side-based statistics exclude them: 10.4 % of all 16.6 M aggressor groups in the 491 symbol-days (6.5–7.7 % in 2019–21, 8.9–13.7 % in 2025–26) |
| AS-31 | A replace, in real and simulated data alike, is a delete immediately followed by an add on the same side in the same nanosecond. A real delete followed by an unrelated add in the same nanosecond also counts | MOD | That is how an ITCH `U` and an engine replace reach the feed; `order_flow_models.md` §2.1 models replaces as exactly this pair | O-1, O-2 | Replace counts in real data may include a few coincidental pairs |
| AS-32 | Hidden (non-displayed) adds in M1 have the displayed add-size distribution, a constant rate per side times the side's ADD seasonality, and a placement 0–5 ticks inside the same-side best. The rate and placement are a first pass from hidden executions: rate = hidden volume executed / (mean size × Σ_j placement_j × executed share of displayed orders born at −j) | MOD | Hidden orders are unobservable (EV-02, AS-09); only their executions are seen | Increment 4: calibration by simulated moments (eq. 9) and the hidden-share metrics | Hidden-execution shares of the M1 screen are a first-pass fit, not a target met. Hidden executions at the exact midpoint (side unknown, AS-30) and hidden-only executions at the displayed touch price (EV-13) are not produced (GAP-8) |
| AS-33 | M1 models the order population placed 1–200 ticks from the opposite best. Adds placed further away (deep quotes, EV-12) are not generated; real deep quotes resting at a warm start are left in the book and never cancelled | MOD | The cancellation and placement estimators use this population as their risk set; deep quotes do not interact with the near book | Message-rate metrics (M-OF-01, M-OF-03) include deep-quote traffic in real data | Message counts of M1 runs lack the deep-quote traffic: 1.4–15 % of rows on the development stocks (EV-12) |
| AS-34 | Excitation (M3) acts on the arrival processes ADD and MKT only, with exponential kernels on a fixed grid (10 µs … 1 s), not multiplied by the seasonality; cancellations are excited only indirectly (through the orders that excited adds create); parents at the same nanosecond as a child do not excite it | MOD | EV-14; `order_flow_models.md` §5.3 | Held-out likelihood M3 vs M2; M-OF-03; spectral radius | Excited cancel bursts (ladder pulls) are produced only through planned lifetimes |
| AS-35 | The cancellation hazard of an order at the same-side best is a stratum of its own (age baseline h_B) scaled by r(queue third × imbalance) · s(own L1 size bin) (Cox main effects); behind the best the planned hazard is scaled by g(distance bin behind the best); stratum and covariates are those of the displayed book; h_B and the away curve are shrunk to their class-pooled values (Gamma prior, κ = 1 order-second) | MOD | EV-15, EV-16 | Held-out likelihood M2 vs M1, M2q vs M2, M2qd vs M2q; M-BS-02/03/04, M-OF-07 | No interaction of age with position, size or distance; the factors are main effects |
| AS-36 | A replace is a cancel whose mark (replace or not, price change Δ) depends on the order's location when cancelled: at the best, one tick behind, further (M2qr, M2qdr); the new size keeps the side-level same-size probability | MOD | EV-17 | Replace share by location in closed loop (M1-11 exact); M-BS-02/03, replace-born share of at-best exposure | Location is the only state of the mark; no dependence on age or on the queue |
| AS-37 | Strategies see public order ids (MBO feed, Glimpse, execution reports): a keyed pseudo-random permutation of the engine's ids, which come from one counter for all participants. Public ids are unique for the life of an order but not increasing in time | MOD | A venue numbers orders across thousands of symbols, so one symbol's gaps carry next to no information; a single-symbol counter would count the hidden orders a strategy never saw (leak F-2) | T-19 audits with an id-consuming perturbation, mutation check (`reports/stage8_increment2.md`) | A strategy cannot infer arrival order or age from ids; it can from the feed's add times and queue order |

## 2. Limitations of the data on hand (from `data_requirements.md` §4)

| ID | Limitation | Consequence |
|---|---|---|
| LD-1 | Only 23 non-contiguous Nasdaq sample days (2019–2026); all previously used in `mscl_lob` | Development-grade results only; calibrated claims need acquired data |
| LD-2 | No metaorder or account identifiers | Impact laws are diagnostics, not targets |
| LD-3 | No ELO flags, no hidden resting volume | Inferred (AS-03, AS-09) |
| LD-4 | No participant latency data | AS-10 |
| LD-5 | No consolidated NBBO or SIP on hand | Away-market effects cannot be quantified on the days on hand |
| LD-6 | Converter drops replace linkage, execution prices, MPID, NOII, LULD messages | Fixed by task T-D1 before Stage 9 |
| LD-7 | IEX is a thin venue whose quotes follow other venues | Not a calibration venue (DR-03) |

## 3. Remaining gap between simulation and live performance (brief question 7)

Even if every benchmark passes, the following separate simulated from live results. Each item names how it is
reported or bounded.

| # | Gap | Why it remains | How v2 reports or bounds it |
|---|---|---|---|
| GAP-1 | **Strategy-specific market reaction** | Calibration uses anonymous average reactions (AS-06). Real counterparties may detect and react to a specific strategy (information leakage, predatory trading) | Impact sensitivity bands (flow-memory scale ×0.5 / ×2); deployment ramp with live comparison (`strategy_testing.md` §8) |
| GAP-2 | **Adaptation of other participants** | The background does not learn (AS-24). Profitable patterns get competed away | Crowding test (two copies); simulated P&L is stated as an *upper envelope* under no adaptation |
| GAP-3 | **Model risk in the order-flow model** | Benchmarks test finitely many statistics. Unmeasured dependencies may matter for a particular strategy | Results are reported only inside the validated envelope (metrics and regimes that passed). Outside it a run is flagged "unvalidated regime" |
| GAP-4 | **Non-stationarity** | Calibrated eras end. Market structure changes (tick and fee reforms pending, AS-01) | Era robustness (EXP-10); re-calibration schedule; date-versioned profiles |
| GAP-5 | **Rare events beyond the calibrated range** | Stress magnitudes are bounded by observed data | Stress scenarios at empirical extremes (`stress_testing.md`); explicit statement that beyond-sample tails are not covered |
| GAP-6 | **Fragmentation** (US equities) | Single venue (AS-12…AS-15). Real execution uses several venues, routing and dark pools | Closed-book profile comparison; DR-22 sensitivity; strategy results labelled "single-venue" |
| GAP-7 | **Infrastructure** | Real systems have outages, throttles, gateway rejects, clock skew, partial-information recovery | Latency and congestion stress (ST-11, ST-12); user-supplied logs; not otherwise modelled |
| GAP-8 | **Hidden and pegged liquidity** | Resting volume unobservable; pegs deferred | AS-09 sensitivity; marketable-cost bands |
| GAP-9 | **Auctions** | Not simulated (AS-16) | Open- and close-dependent strategies are out of scope |
| GAP-10 | **Execution costs outside the book** | Broker commissions, clearing, borrow, taxes | Configurable cost add-ons; reported separately from exchange fees |
| GAP-11 | **Statistical uncertainty** | Finite days, parameter uncertainty | Parameter draws + seeds; intervals on every reported metric |

**Statement to accompany every strategy report** (S-03):

> These results describe the strategy's behaviour in a simulated single-venue order book calibrated to
> <data, era>, under latency profile <…> and fee schedule <…>. They are within the simulator's validated envelope for
> <list of passed metric families and regimes> and outside it for <…>. They are not evidence of live performance. The
> differences that remain are GAP-1…GAP-11 in `assumptions_and_limitations.md`.
