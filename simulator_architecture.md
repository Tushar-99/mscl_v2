# MSCL v2 simulator architecture and design-decision register

This document answers the brief's question 3: **what is the most defensible architecture for MSCL v2?**
* §1 gives the architecture.
* §2 registers every major design decision (DR-xx) with its evidence.
* §3 describes the operating modes.
* §4 traces one strategy order through the system.

Component details:
* Software: `software_architecture.md`.
* Engine: `matching_engine_specification.md`.
* Order flow: `order_flow_models.md`.

## 1. Architecture

```
                    ┌────────────────────────── OFFLINE ──────────────────────────┐
  raw ITCH / DEEP+  │  data pipeline ─► MBO event store ─► estimators ─► parameter │
  (read-only)  ───► │  (integrity checks)  (Arrow/Parquet)   (MLE, bootstrap)  sets│
                    └────────────────────────────────────────────────┬────────────┘
                                                                     │ frozen, hashed
 ┌─────────────────────────────── SIMULATION (one instrument, one venue) ────────────────────────┐
 │                                                                                              │
 │  MARKET PROFILE (config): tick table, lot table, priority rule & classes, order types,      │
 │  validation, sessions / LULD / halts, fee schedule, default latency distributions           │
 │                                                                                              │
 │  ┌──────────────── EVENT KERNEL (discrete-event, integer ns clock, global sequence) ───────┐ │
 │  │  priority queue of (time, seq) ─ RNG streams (seed, run, stream id) ─ latency injection   │ │
 │  └──────────────▲──────────────────────────────▲──────────────────────────────▲─────────────┘ │
 │                 │ order messages               │ order messages               │ md / exec msgs│
 │  ┌──────────────┴───────────┐   ┌──────────────┴──────────────┐   ┌───────────┴─────────────┐ │
 │  │ BACKGROUND POPULATION    │   │ STRATEGY ADAPTERS           │   │ MATCHING ENGINE          │ │
 │  │ L-A statistical flow     │   │ user strategies via API     │   │ MBO book, priority,      │ │
 │  │ (state-dependent marked  │   │ (Python / Rust), RL wrapper │   │ validation, sessions,    │ │
 │  │ point process)           │   │ accounting + risk checks    │   │ trades, rejects          │ │
 │  │ L-B metaorder population │   │ sees ONLY delivered msgs    │   │ emits MBO events         │ │
 │  │ L-C strategic MMs (opt.) │   └──────────────▲──────────────┘   └───────────┬─────────────┘ │
 │  │ reads book state with    │                  │ feed latency                  │               │
 │  │ calibrated reaction delay│   ┌──────────────┴──────────────────────────────┴─────────────┐ │
 │  └──────────────────────────┘   │ MARKET-DATA PUBLISHER: MBO feed, MBP-N / L1 builders,      │ │
 │                                 │ trade feed; per-subscriber latency; execution reports      │ │
 │  REPLAY SOURCE (real MBO)       └────────────────────────────────────────────────────────────┘ │
 │  (modes M1, M2, M4)                                                                            │
 │                                                                                              │
 │  RECORDERS: full event log (engine truth), per-participant views, metrics hooks               │
 └──────────────────────────────────────────────────────────────────────────────────────────────┘
                                                                     │
                    ┌──────────────────────── OFFLINE ─────────────▼───────────────┐
                    │ benchmark (8 fidelity dimensions, R2R bands) · execution      │
                    │ analytics · stress / robustness reports · claim register      │
                    └───────────────────────────────────────────────────────────────┘
```

**Separation of concerns:**
* **The matching engine knows nothing about who sends orders**, apart from an owner ID used for self-trade
  prevention and execution reports.
* **The background population is part of the environment.** It reads the engine's book state with a calibrated
  reaction delay. Its intensities are estimated against the book state stamped in exchange time, so the delay of
  real participants is already inside the estimates (AS-05).
* **Strategies are outside the environment.** They see only messages delivered to them after latency (DR-06).
* **The market profile is data, not code.** The same engine runs the `nasdaq_equity` profile and future profiles
  such as `cme_futures` (DR-03).

## 2. Design-decision register

**Status values:**
* **Adopted**: supported by evidence now.
* **Provisional**: adopted, but must pass the named experiment.
* **Deferred**: not in the first release.

**Evidence codes:** literature keys, EV-xx (`analysis/empirical_evidence.md`) and AUD-xx (`existing_mscl_lob_audit.md`).

| ID | Decision | Alternatives considered | Evidence | Status | Revisit if |
|---|---|---|---|---|---|
| DR-01 | **Order-level (MBO) book on the venue's real tick grid**, with MBP / L1 views derived incrementally | Aggregate MBP queues (`mscl_lob`, QR literature); coarse ticks | AUD-02, AUD-03; EV-04 (5–7 levels merged); EV-06 (fill errors up to 2–3×); [moallemi2017model] | Adopted | — |
| DR-02 | **Integer prices and sizes; raw message semantics kept** (no merging of same-timestamp executions, replaces kept as replaces) | Normalised units (AES), merged executions | AUD-04; EV-03, EV-05 | Adopted | — |
| DR-03 | **Market profiles as configuration.** First profile `nasdaq_equity` (data on hand). A closed-book validation profile (CME futures, licensed MBO) is recommended. **IEX is not a calibration venue** | One hard-coded venue; IEX (474 days on hand) as primary | `mscl_lob` IEX failure (REPORT §5, 99th-pct moves 35× too large); IEX ≈ 2–3 % of volume; AUD-19 | Adopted (profile mechanism); Provisional (venue choice, EXP-3) | Nasdaq-only book fails price fidelity because of away-market moves (EXP-4) |
| DR-04 | **Strategy orders are ordinary book orders**, under the same rules; fills only by matching | Probabilistic fill models; queue-position estimators on MBP | EV-06; [hftbacktest2025] (needs tuning to live fills); AUD-13, AUD-15 | Adopted | — |
| DR-05 | **Background cancellations target specific orders** through a calibrated order-selection model (relative queue position, age, size, owner type unknown) | Uniform random order at the level; cancel the newest (LIFO); aggregate decrement | EV-08 (fleeting orders → age dependence); queue advancement of strategy orders depends on it | Provisional (EXP-5) | EXP-5 shows a simpler rule is equivalent |
| DR-06 | **Information firewall**: strategies receive only market-data messages (after feed latency) and their own execution reports | Direct state access (`mscl_lob`, many gyms) | AUD-01, AUD-21; SC-7 | Adopted | — |
| DR-07 | **Background order flow = state-dependent marked point process**: QR baselines in real ticks / lots, intraday seasonality, multivariate Hawkes excitation, state-dependent marks (price offset, size, type), order-selection for cancels. Selected against ablations by out-of-sample likelihood and the benchmark | Pure Hawkes; pure QR; deep generative (LOBS5, TRADES, MarS); ABM with fundamentals | [huang2015simulating; wu2019queue; morariupatrichi2022state; bodor2024novel; noble2026bridging]; `literature_survey.md` §2.7 | Provisional (EXP-2, EXP-12) | A simpler ablation is not worse on held-out data |
| DR-08 | **Prices only from booked or matched events; impact is emergent** through (i) liquidity consumption, (ii) state-dependent reaction, (iii) a signed-flow memory term in the intensities. No price targets, redraws, bounces or refills | Imposed propagator (`mscl_lob`); reference-price jumps (HLR Model III); latent efficient price | AUD-07, AUD-14, AUD-16, AUD-17; [noble2026bridging]; [jericevich2021simulation] | Adopted (principle); Provisional (feedback form, EXP-6) | Impact fails identifiable metrics → add the DR-22 component, documented |
| DR-09 | **No injected liquidity**: empty sides allowed; the far book is generated by explicit order flow at deep levels (calibrated by distance) | Clamps / redraws (`mscl_lob`); infinite reservoir | AUD-05 | Adopted | — |
| DR-10 | **Four operating modes**: M1 pure replay, M2 replay + injection, M3 generative (interactive), M4 replay warm-start → generative. M3 is for strategy testing; M1 / M2 give model-free references | Generative only; replay only | [balch2019evaluate]; EV-06; [frey2023jaxlob] | Adopted | — |
| DR-11 | **Integer nanosecond clock + global sequence number**; total order (time, seq); same-ns events ordered by arrival sequence | Float seconds | AUD-09; EV-03 (18–36 % same-ns) | Adopted | — |
| DR-12 | **Explicit latency layers** (entry, ack, feed, cancel) with empirical / parametric distributions and load dependence; **fees per profile**. Evaluation runs require non-zero latency and fees (zero only in labelled ablations) | Zero latency and fees (`mscl_lob`) | AUD-12; EV-08; [aquilina2022quantifying; moallemi2013cost] | Adopted | — |
| DR-13 | **Minimal background population**: L-A statistical flow (always), L-B metaorder population (power-law sizes; for long memory and persistent pressure), L-C strategic market makers (only for withdrawal stress). Each layer kept only if EXP-12 shows it helps | Rich ABM (ABIDES-style) | [lillo2005theory; toth2015why]; `literature_survey.md` §4.5 | Provisional (EXP-12) | — |
| DR-14 | **No silent stabilisers**: any cap or guard is instrumented; hits are counted and reported; runaways are failures | Caps and guards with exclusion (`mscl_lob`) | AUD-10; `mscl_lob` M-13 | Adopted | — |
| DR-15 | **Core engine and event kernel in Rust**, Python bindings (PyO3) for strategies, calibration and analysis; a **pure-Python reference engine** (ported from `mscl_lob/baselines/common/lobbook.py`) for differential testing | Python only (ABIDES); JAX / GPU arrays (JAX-LOB, `mscl_lob`); C++ | `software_architecture.md` §2; `mscl_lob` GPU latency-bound | Adopted | Team constraints favour C++ |
| DR-16 | **Counter-based RNG** (Philox family; implemented as Philox4x64-10, NumPy-compatible) keyed by (seed, run, stream, sub-stream), one addressable block per draw; common random numbers across paired arms | Global RNG | [salmon2011parallel; oneill2014pcg]; `mscl_lob` R-5 | Adopted | — |
| DR-17 | **Blocked calibration / tuning / confirmation splits**; untouched confirmation days; parameter uncertainty by day-block bootstrap and propagated by simulation | Random day splits; point estimates | `mscl_lob` M-12, AUD-18; SC-12, SC-13 | Adopted | — |
| DR-18 | **Hidden liquidity as a separate non-displayed order flow** with display-before-hidden priority; calibrated to hidden *executions*; resting hidden volume assumed (AS-09) | Ignore hidden (`mscl_lob`); treat as displayed | EV-02 (19–35 % of volume); [nasdaq2025rule4757; avellaneda2011forecasting] | Provisional (EXP-5, EXP-6) | Midpoint / pegged flow dominates → add a peg model |
| DR-19 | **Continuous session first**; LULD bands and halts in the engine from the start; opening / closing / reopening auctions after NOII parsing | Full session at once | Converter lacks NOII (audit §4); auctions need imbalance data | Deferred (auctions) | — |
| DR-20 | **Benchmark acceptance by real-to-real (R2R) reference bands** on held-out days; joint / conditional / temporal metrics; discriminator as a diagnostic only | Fixed thresholds; discriminator AUC | AUD-20; [nagy2025lobbench]; `mscl_lob` M-10 | Adopted | — |
| DR-21 | **Priority classes in the matching rule** (e.g. Nasdaq ELO above same-price non-ELO, display before non-display) | Pure FIFO | EV-07 (0.15–8 % non-FIFO executions); [nasdaq2025rule4757] | Provisional (Stage 2 diagnosis of EV-07) | Non-FIFO executions turn out to be reconstruction artefacts |
| DR-22 | **Single venue; an optional exogenous reference-price covariate** for fragmented equities (away-market moves), off by default, ablated and labelled when used | Multi-venue simulation; ignore the issue | `mscl_lob` IEX; [sfendourakis2025multi]; Nasdaq is one of many lit venues | Deferred / Provisional (EXP-4, EXP-12) | EXP-4 shows the Nasdaq book alone reproduces price fidelity |

## 3. Operating modes (DR-10)

| Mode | Background | Strategy orders | Market reacts? | Use |
|---|---|---|---|---|
| **M1 Pure replay** | Real MBO stream | None (hypothetical orders tracked analytically) | n/a | Exact-queue execution reference (EXP-5); engine conformance (EXP-1) |
| **M2 Replay + injection** | Real MBO stream | Matched against the real book; consumed liquidity tracked per real order | No (only mechanical depletion) | Lower bound on impact; comparison with M3; quick strategy sanity checks |
| **M3 Generative** | Calibrated population (L-A/B/C) | Ordinary orders | Yes | Strategy testing, stress, robustness |
| **M4 Warm start** | Real stream until t₀, then generative from the exact real book state | From t₀ | Yes, after t₀ | Conditional fidelity: same initial state, sim vs real continuation (EXP-3…EXP-7) |

**M2 semantics.** When the strategy consumes a real resting order, later real messages that refer to that order are
handled as follows:
* an execution of a consumed order becomes an execution of whatever is next in the queue, or is dropped if the
  level is empty;
* a cancel of a consumed order is dropped.
Each such adjustment is counted, and the counts measure how far the run departs from pure replay.

**As implemented** (`Engine::replay_m2`, Stage 6 increment 5; assumption AS-28). Two rules were added to the above
so that simulated passive orders are treated consistently with the exact-queue reference:
* **Execution redirect.** A real execution first fills simulated orders that have priority over its target. Those
  are orders at a better price on the target's side, which the sweep traded through, and orders at the same price
  ahead of the target in the queue. These are rules (a) and (b) of `queue_dynamics_and_execution.md` §6.1.
* **Crossing adds.** A real add that crosses resting simulated liquidity trades against it first (rule (c)).
* **Real remaining size.** It is tracked per real order. When the real stream ends an order, any simulated volume
  left on it (after a redirect) is removed with it, so redirected volume cannot persist as phantom liquidity.
* **Checks:**
  * without simulated orders, the output equals pure replay: 4 synthetic streams, and every real symbol-day
    (`itch-replay --m2-check`);
  * a single resting simulated order receives exactly the exact-queue reference's fills: synthetic data (M2-6) and
    real data (R-3).
* **Warm start.** The real stream builds the book until t₀. Strategies then join and receive a snapshot of their
  view (Glimpse) after their feed latency.

## 4. Lifecycle of one strategy order (M3)

```
strategy t_s ── submit ──► [entry latency L_e ~ profile] ──► engine arrival t_s+L_e: assign seq,
   validate (tick, lot, band, session, STP) ── reject? ──► exec report (reject) ──► [ack latency] ──► strategy
   │ accepted
   ├─ marketable part: match by priority ─► trades ─► exec reports to both sides; MD trade + book updates
   └─ resting part: enters queue tail of its (price, class) ─► MD add message
        ... background flow reacts to the changed book (reaction delay) ...
        ... cancels ahead of it advance it; cancels behind do not (order-selection model) ...
   strategy cancel at t_c ──► [cancel latency] ──► arrives t_c+L_c: if already filled → "too late to cancel"
```

## 5. What is deliberately **not** in the architecture

These are excluded by the brief or by the evidence:
* portfolio, macro and forecasting layers;
* multi-asset and multi-venue books (single-venue first, DR-22);
* an exogenous fundamental-value process driving prices (`literature_survey.md` §4.5);
* any probabilistic fill rule inside the generative simulator (DR-04);
* any learned model as the core order-flow engine before it beats the statistical model on held-out data
  (DR-07, EXP-11).
