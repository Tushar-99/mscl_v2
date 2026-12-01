# MSCL v2 simulator requirements

Every requirement has an ID, a priority, its source and how it is verified. Priorities:
* **MUST**: needed for any claim of pre-deployment usefulness.
* **SHOULD**: needed for the full programme.
* **COULD**: optional extension.

Sources:
* **B§n**: section n of the project brief.
* **SC-n**: scientific constraint n of the brief's §10.
* **AUD-xx**: audit finding.
* **EV-xx**: empirical evidence.

Verification:
* **EXP-n**: experiment n in `experimental_protocol.md`.
* **T-x**: unit or conformance test in `matching_engine_specification.md` §9.
* **V-x**: checklist item in `validation_checklist.md`.

## 1. Design principle (B§14)

Build a realistic order book first, a credible execution environment second, and a strategy-testing framework third.
Requirements are grouped in that order, and the roadmap gates follow it (`implementation_roadmap.md`).

## 2. Order book and matching engine (F)

| ID | Requirement | Pri. | Source | Verified by |
|---|---|---|---|---|
| F-01 | Order-level (MBO) book: every resting order has an ID, side, price, displayed and hidden quantity, priority class, entry sequence number and owner | MUST | B§5B; AUD-03 | T-1…T-6, EXP-1 |
| F-02 | Prices are integers on the venue's tick grid (tick table by price band and effective date); sizes are integers in shares with venue lot rules | MUST | AUD-02, AUD-04; EV-04, EV-05 | T-7, EXP-1 |
| F-03 | Matching is configurable per market profile: price–display–time (default), priority classes (e.g. ELO), pro-rata / allocation (future profiles) | MUST (FIFO + classes); COULD (pro-rata) | B§4; EV-07 | T-8, EXP-1 |
| F-04 | Order types: limit, market, marketable limit, IOC, FOK, post-only (reject or slide per profile), non-displayed, reserve (iceberg) | MUST (first five); SHOULD (rest) | B§3A, B§5A | T-9 |
| F-05 | Order actions: new, cancel, partial cancel (keeps priority), replace (loses priority unless the profile says otherwise), mass cancel | MUST | B§5A; AUD-08 | T-10 |
| F-06 | Validation and rejection: tick conformity, lot size, price collars / LULD bands, max order size, self-trade prevention, session state; rejects carry reason codes | MUST | B§4, B§5A | T-11 |
| F-07 | Session state machine: pre-open, continuous, halted / paused, closed; opening / closing / reopening auctions | MUST (continuous, halts); SHOULD (auctions) | B§4 | T-12 |
| F-08 | Deterministic total order of events: integer nanosecond timestamps + a global sequence number; identical inputs and seed give identical outputs bit for bit | MUST | SC-17; AUD-09; EV-03 | T-13, EXP-13 |
| F-09 | Every book change emits market-data messages (MBO and derived MBP / L1) and trade reports; the engine never exposes internal state to participants | MUST | B§5A; AUD-01 | T-14 |
| F-10 | No liquidity created or removed except by participant orders (no clamps, redraws, caps, refills) | MUST | AUD-05, AUD-07, AUD-14 | T-15 (invariant), EXP-1 |
| F-11 | Book invariants checked continuously in debug builds: uncrossed after matching, queue sums equal level totals, no negative sizes, FIFO order within a priority class | MUST | — | T-15 |
| F-12 | Replay mode: ingest real MBO messages (LOBSTER / ITCH-derived) and reproduce the published book exactly | MUST | DR-10 | EXP-1 (replay conformance) |

## 3. Order flow, participants and price formation (R)

| ID | Requirement | Pri. | Source | Verified by |
|---|---|---|---|---|
| R-01 | The background order flow is generated at order level (adds with price offset and size, cancels of specific orders, marketable orders) and reacts to the current book state | MUST | B§5C; EV-01 | EXP-2, EXP-7 |
| R-02 | Cancellations select specific resting orders through a calibrated order-selection model (position in queue, age, size) | MUST | DR-05; EV-08 | EXP-5 (queue advance) |
| R-03 | Intraday seasonality of activity, spread and volatility is modelled explicitly | MUST | B§3C | EXP-7 |
| R-04 | Event clustering (self- and cross-excitation) is represented | MUST | B§3B | EXP-2, EXP-7 |
| R-05 | Persistent order-flow direction (trade-sign long memory) comes from an explicit mechanism (metaorder population) or is reported as missing | SHOULD | B§3B, B§3D | EXP-7, EXP-12 |
| R-06 | Prices (best bid / ask, mid, microprice, trade prices) change only through booked or matched events; no exogenous price process by default | MUST | B§3C, B§5E; AUD-16, AUD-17 | T-15, EXP-4 |
| R-07 | The market reacts to strategy orders through the same mechanisms as to any other order; impact is an output, never a target | MUST | SC-6, SC-8 | EXP-6, EXP-9 |
| R-08 | Hidden (non-displayed) liquidity is represented with its priority rules; its unobservable resting volume is an explicit, documented assumption | SHOULD | EV-02; AS-09 | EXP-5, EXP-6 |
| R-09 | Small-tick and large-tick regimes are both supported by the same model family, with regime-specific parameters | MUST | EV-04 | EXP-3 per regime |
| R-10 | The minimal agent set is justified by ablation (each layer must improve fidelity) | MUST | B§3D, B§5D | EXP-12 |
| R-11 | Optional reference-price (away-market) component is off by default, documented and ablated when used | COULD | DR-22 | EXP-12 |

## 4. Execution environment (X)

| ID | Requirement | Pri. | Source | Verified by |
|---|---|---|---|---|
| X-01 | Strategy orders are ordinary orders in the same book, under the same matching rules; fills come only from matching | MUST | SC-4, SC-5; AUD-13, AUD-15; EV-06 | T-16, EXP-5 |
| X-02 | Latency layers: order entry, acknowledgement, market-data feed, cancel; distributions configurable (constant, empirical, heavy-tailed, load-dependent) | MUST | SC-9; EV-08 | EXP-9, EXP-10 |
| X-03 | Cancel / fill races resolved by the engine's event order (a cancel arriving after a fill gets "too late to cancel") | MUST | B§3E | T-17 |
| X-04 | Fees and rebates per profile (maker / taker / tier); access-fee caps; no zero-cost default for evaluation runs | MUST | SC-9 | T-18 |
| X-05 | Execution reports: new ack, reject (reason), partial fill, fill, cancel ack, cancel reject, replace ack; each with engine timestamp, sequence, price, quantity, liquidity flag (add / remove / hidden), fee | MUST | B§5F | T-14 |
| X-06 | Queue position of each strategy order is computable inside the simulator (for diagnostics only; never shown to the strategy unless the profile publishes it) | MUST | B§3E | EXP-5 |
| X-07 | Execution metrics computed by the framework: fill / partial-fill probability, time-to-fill, slippage, IS, effective / realised spread, adverse selection, impact, costs | MUST | B§6A | EXP-9 |
| X-08 | Exact-queue replay of hypothetical small orders against real MBO data, as the model-free execution reference | MUST | DR-10; EV-06 | EXP-5 |
| X-09 | Pathwise counterfactual impact: the same seed with and without the strategy (common random numbers), plus exact conditional simulation where applicable | SHOULD | [leclere2026exact] | EXP-6 |

## 5. Strategy interface and information (I)

| ID | Requirement | Pri. | Source | Verified by |
|---|---|---|---|---|
| I-01 | Strategies interact only through a standard API: market-data callbacks, timers, order actions, execution reports | MUST | B§5F; AUD-01 | V-API |
| I-02 | Observation levels: L1, MBP-N, MBO (anonymous IDs as the venue publishes), trades; configurable per run | MUST | B§5F | V-API |
| I-03 | Information firewall: no access to engine internals, future events, other participants' identities or hidden orders; the strategy's view is reconstructed only from delivered messages | MUST | SC-7 | T-19 (leak tests) |
| I-04 | Strategy-agnostic: market making, execution, RL and custom strategies use the same interface; a Gymnasium-style adapter for RL | MUST | B§6 | EXP-9 |
| I-05 | Inventory, cash, fee and P&L accounting per strategy, marked to mid and to a configurable benchmark | MUST | B§5F | T-18 |
| I-06 | Pre-trade risk checks: max position, max order size, price collar, message-rate limit | SHOULD | B§5F | T-11 |
| I-07 | Multiple strategies in one simulation (to study interaction or crowding) | COULD | B§6 | EXP-10 |

## 6. Data and calibration (C)

| ID | Requirement | Pri. | Source | Verified by |
|---|---|---|---|---|
| C-01 | Calibration data, tuning data and confirmation data are disjoint date blocks; confirmation days are untouched until the frozen run | MUST | SC-12; `mscl_lob` M-12 | V-DATA |
| C-02 | Every parameter has a provenance record: dataset, days, estimator, code hash, uncertainty | MUST | SC-2, SC-14 | V-CAL |
| C-03 | Parameter uncertainty is estimated (day-block bootstrap) and propagated to outputs by simulating parameter draws | MUST | SC-13; AUD-18 | EXP-10 |
| C-04 | Calibration is checked in closed loop (simulated through the engine), not only by open-loop likelihood | MUST | [jericevich2021simulation]; AUD-11 | EXP-2 |
| C-05 | Missing data are never filled silently; mechanisms the data cannot support are listed as such | MUST | B§7 | `assumptions_and_limitations.md` |
| C-06 | Data integrity checks at ingestion (sequence gaps, unknown references, crossed books, FIFO consistency) with logged counters | MUST | B§7 | V-DATA |

## 7. Validation and benchmark (V)

| ID | Requirement | Pri. | Source | Verified by |
|---|---|---|---|---|
| V-01 | Benchmark covers the eight fidelity dimensions with joint, conditional and temporal metrics, not only marginals | MUST | B§8; SC-15 | `benchmark_metrics.md` |
| V-02 | Acceptance thresholds are derived from real-to-real variability on held-out days | MUST | SC-13; AUD-20 | `benchmark_design.md` §3 |
| V-03 | Every claim names the experiment and metric that supports it; failures are reported | MUST | SC-11, SC-16 | `validation_checklist.md` |
| V-04 | Fair baseline comparison through the same engine, data and metrics | MUST | SC-16 | EXP-11 |
| V-05 | Instabilities (runaways, guard stops) count as failures, never silently excluded | MUST | `mscl_lob` M-13 | EXP-2, EXP-10 |

## 8. Strategy testing and stress (S)

| ID | Requirement | Pri. | Source | Verified by |
|---|---|---|---|---|
| S-01 | Stress scenarios defined from empirical episodes or documented exchange mechanisms; magnitudes cite their source | MUST | B§6C | EXP-8 |
| S-02 | Robustness grid over instruments, periods, volatility / liquidity / spread regimes, latency, fees, seeds and parameter draws | MUST | B§6D | EXP-10 |
| S-03 | Reports distinguish simulated from demonstrated performance and state the simulator's validated envelope | MUST | SC-11 | `strategy_testing.md` §7 |
| S-04 | No component is tuned to improve any strategy's outcome | MUST | B§14 | V-GOV |

## 9. Performance and reproducibility (P)

| ID | Requirement | Pri. | Source | Verified by |
|---|---|---|---|---|
| P-01 | Engine throughput ≥ 1 M messages/s/core for replay; full simulation ≥ 100 k events/s/core (targets, measured in EXP-13) | SHOULD | B§11 | EXP-13 |
| P-02 | A full trading day of a liquid stock (2–8 M messages, EV-01) simulated in ≤ 2 min on one core | SHOULD | B§11 | EXP-13 |
| P-03 | Counter-based RNG streams keyed by (seed, run, stream); common random numbers across paired arms | MUST | SC-17 | T-13 |
| P-04 | Every run records config hash, code commit, data manifest hash, seeds, and environment | MUST | SC-17 | V-REPRO |
| P-05 | Version control, CI with unit / conformance tests, and frozen pre-registration documents | MUST | AUD-22 | V-REPRO |

## 10. Governance (G)

| ID | Requirement | Pri. | Source |
|---|---|---|---|
| G-01 | Every modelling assumption is registered (`assumptions_and_limitations.md`, AS-xx) with status: exchange-defined, empirical, modelling assumption, or unverified | MUST | SC-14 |
| G-02 | Every design decision is registered (`simulator_architecture.md` §2, DR-xx) with its evidence | MUST | brief closing paragraph |
| G-03 | `mscl_lob` remains unchanged; v2 reads its data and code only | MUST | B§2 |

## 11. Traceability of the brief's scientific constraints (§10)

| SC | Constraint | Requirements |
|---|---|---|
| 1 | Realism over novelty | R-01…R-10, V-01 |
| 2 | Empirical calibration over assumptions | C-02, C-05, G-01 |
| 3 | Accurate matching mechanics | F-01…F-12 |
| 4 | Realistic queue position and fills | X-01, X-06, X-08, R-02 |
| 5 | No unrealistic fills | X-01, F-10, EXP-5 |
| 6 | Market reacts to strategy | R-07, X-09 |
| 7 | No future / hidden information | I-03, F-09 |
| 8 | Impact not ignored | R-07, X-07, X-09 |
| 9 | Latency and costs configurable | X-02, X-04 |
| 10 | No favourable execution assumptions | F-10, X-01, X-04, S-04 |
| 11 | Simulated ≠ demonstrated | S-03, V-03 |
| 12 | Calibration / validation separation | C-01 |
| 13 | Statistical tests and CIs | V-02, C-03 |
| 14 | Record assumptions | G-01 |
| 15 | Not only a few stylised facts | V-01 |
| 16 | No presumed superiority | V-04 |
| 17 | Reproducible | F-08, P-03, P-04, P-05 |
