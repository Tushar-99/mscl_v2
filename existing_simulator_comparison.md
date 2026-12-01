# Comparison of existing LOB simulators and frameworks

**Question.** What can MSCL v2 adopt, improve or reject from existing simulators?

**Evidence used.** Three kinds, marked in the tables:
* **[P]** the papers;
* **[C]** code read locally (`mscl_lob/baselines/ext/`: ABIDES `abides-jpmc-public`, LOBS5 / JAX-LOB `AlphaTrade`,
  DeepMarket / TRADES, DiffLOB, M3);
* **[R]** `mscl_lob`'s own runs of five external simulators (`mscl_lob/baselines/README.md`, `REPORT.md` §6.9).

Literature context: [`literature_survey.md`](literature_survey.md) §7.

## 1. Criteria

Each simulator is judged on what pre-deployment strategy testing needs:

| # | Criterion | Why it matters here |
|---|---|---|
| K1 | Order-level (MBO) book with exact priority | Queue position and fills (EV-06) |
| K2 | Realistic order types, validation, sessions | Execution mechanics (brief §4–5A) |
| K3 | Background flow reacts to book state **and** to the strategy | Interactivity (requirement 6) |
| K4 | Background flow calibrated to real data, with uncertainty | Requirement 2 |
| K5 | Price formation emerges from the book | Brief §3C, §5E |
| K6 | Latency, fees and the information firewall | Requirements 7, 9 |
| K7 | Validation beyond marginals (conditional, execution, impact) | Requirement 15 |
| K8 | Throughput for many seeds × days × strategies | Experiments 10, 13 |
| K9 | Determinism and reproducibility | Requirement 17 |
| K10 | Openness (licence, code) and maintainability | Research workflow |

## 2. Comparison table

✓ = yes, ◐ = partly, ✗ = no, ? = not established.

| Simulator | K1 | K2 | K3 | K4 | K5 | K6 | K7 | K8 | K9 | K10 |
|---|---|---|---|---|---|---|---|---|---|---|
| **ABIDES / ABIDES-Markets / ABIDES-Gym** [P,C,R] | ✓ price-time, order IDs, L3 views (`order_book.py`) | ◐ limit, market, hidden, post-only, price-to-comply, replace, partial cancel; no auctions or halts | ✓ agents react | ✗ hand-set agent mixes (RMSC03/04); fundamental oracle | ◐ trades emerge, but value agents anchor on an exogenous OU fundamental with megashocks | ◐ pairwise latency (cubic jitter, `latency_model.py`), computation delay; no fees | ◐ stylised facts [vyetrenko2020get] | ✗ Python; `mscl_lob` ran it as CPU arrays | ✓ seeded kernel | ✓ BSD-3-Clause [C]; `pomegranate` dependency broken on Py 3.12 [R] |
| **JAX-LOB** [P,C] | ✓ price-time; fixed-capacity order arrays per side (`JaxOrderBookArrays.py`) | ◐ limit, market, cancel; no hidden or auctions | ✗ replay only unless coupled to a generator | n/a (replays data) | ✓ in replay | ✗ no latency, no fees | ✗ | ✓ thousands of books on GPU, up to 75× per message [P] | ✓ JAX PRNG | ✓ open |
| **LOBS5 (generative AI on JAX-LOB)** [P,C,R] | ✓ via JAX-LOB | ◐ as JAX-LOB | ✓ learned reaction to agent messages | ◐ trained on LOBSTER; reproducing it took 5 epochs on one B200 [R] | ◐ learned | ✗ | ◐ LOB-Bench | ✗ ~0.6 s / message at batch 1 [R]; the E4 protocol (20k–40k messages per rollout) was infeasible | ◐ | ✓ open; needed porting to jax 0.6 [R] |
| **TRADES / DeepMarket** [P,C,R] | ✓ ABIDES-based engine | ◐ | ✓ diffusion world agent reacts to an experimental agent [P] | ◐ the published checkpoint link returned 404; retrained on INTC [R] | ◐ learned | ◐ ABIDES latency | ◐ predictive score; qualitative [R] | ✗ ~3,600 GPU-h estimated for the `mscl_lob` E6 evaluation [R] | ◐ | ✓ open |
| **MarS / LMM** [P] | ✓ order-level | ? | ✓ controllable generation | ◐ Chinese A-share data | ◐ learned; impact studied [P] | ? | ◐ impact experiments [P] | ? | ? | ✓ code released |
| **M3 (HF `Arthur210/M3-market-microstructure`)** [R] | ◐ tokens decoded into a price-time book by `mscl_lob`'s driver | ◐ | ✓ | ✗ zero-shot on Nasdaq (trained on CSI 300/500) | ◐ | ✗ | ◐ | ◐ | ◐ | ◐ CC-BY-NC-4.0 |
| **CGAN world agent (Coletta et al.)** [P] | ✓ inside ABIDES | ◐ | ✓ | ◐ | ◐ learned | ◐ | ◐ OOD fragility documented [coletta2023conditional] | ◐ | ◐ | ◐ |
| **DiffLOB** [R] | ✗ generates book states, not orders | ✗ | ✗ | ◐ | ✗ no order flow | ✗ | ✗ | ◐ | ◐ | ◐ HEAD lacked packages; old commit used [R] |
| **FlowLOB** [P] | ✗ L2 states (HKEX) | ✗ | ◐ scenario control | ◐ | ✗ | ✗ | ◐ distributional + counterfactual control | ✓ 10-step sampling | ? | ? |
| **QR simulator (HLR 2015; Noble–Rosenbaum–Souilmi 2026)** [P] | ◐ MBP queues to ±4 levels | ◐ | ✓ state- and flow-reactive (2026) | ✓ MLE per queue state | ✓ (2026: signed-flow feedback) | ? | ✓ impact, execution risk, P&L [P] | ✓ cheap | ? | ? code not confirmed |
| **Hawkes + C++ engine (El Karmi 2025)** [P] | ✓ deterministic engine | ◐ | ◐ excitation only, not state | ✓ MLE, time-rescaling GOF | ✓ | ? | ◐ GOF + stylised facts | ✓ C++ | ✓ deterministic | ✓ GitHub |
| **CoinTossX + Hawkes (Jericevich et al.)** [P] | ✓ | ✓ JSE-like rules | ◐ | ✓ simulated | ✓ | ◐ UDP / Aeron transport | ✓ shows the engine distorts the generated flow | ◐ Java engine | ◐ | ✓ open |
| **MAXE** [P] | ✓ C++ agent-based | ◐ | ✓ agents | ✗ | ◐ | ✓ latency studies | ◐ | ✓ | ? | ? |
| **PyMarketSim** [P] | ✓ | ◐ | ✓ agents incl. RL background | ✗ synthetic fundamentals | ◐ | ? | ◐ | ◐ | ? | ✓ MIT |
| **mbt-gym** [P] | ✗ model-based dynamics | ✗ | ◐ model reacts | ✗ stylised | ✗ | ✗ | ✗ | ✓ vectorised | ✓ | ✓ open |
| **hftbacktest** [P] | ◐ MBP with probabilistic queue models; MBO / L3 FIFO in recent versions (unverified) | ✓ exchange-like order handling (GTC, GTX, IOC, FOK) | ✗ replay: the market does not react | n/a (real data) | ✓ real prices | ✓ order and feed latency models from live data | ◐ tuned against live fills | ✓ Rust | ✓ | ✓ MIT |
| **NautilusTrader** [P] | ◐ L1–L3 data; fills by fill model | ✓ rich order types | ✗ replay | n/a | ✓ real | ◐ | ✗ | ✓ Rust core | ✓ | ✓ LGPL |
| **mscl_lob** (audit) | ✗ aggregate coarse ticks | ✗ | ✓ Hawkes + QR | ✓ labels, simulated moments | ✗ impact imposed | ✗ | ✓ pre-registered interventional tests | ◐ GPU latency-bound | ◐ distributional | in-house |

## 3. What `mscl_lob` learned by running five external simulators

From `REPORT.md` §6.9 and `baselines/README.md`:

* **ABIDES (RMSC03 / RMSC04).**
  * Ran end to end on CPU arrays, after a shim for a broken dependency.
  * Its distributional distance was not worst, yet its interventional and decision fidelity dissociated from it.
    This is one of the observations behind "LOB-Bench-style distance does not predict interventional fidelity"
    (13 simulators).
  * The published RMSC03 imports an agent the release does not ship.
* **LOBS5.**
  * No public checkpoint existed. Training to the published architecture took 5 epochs on one B200, against 100
    epochs on 4 GPUs in the paper.
  * Generation cost made full interventional protocols infeasible.
* **M3.** Zero-shot transfer from Chinese A-shares to Nasdaq worked mechanically. Fidelity on Nasdaq is not
  established.
* **TRADES.** The published checkpoint was unavailable (HTTP 404). Retraining on one stock was possible but small.
* **DiffLOB.** It generates book states without order flow, so it cannot host a strategy.
* **Lessons.**
  1. **Availability.** Most published simulators cannot be run as published without repair: missing checkpoints,
     broken dependencies, absent packages.
  2. **Cost.** Deep generators are orders of magnitude too slow for many-seed strategy evaluation.
  3. **Comparability.** A common event schema (LOBSTER messages through one book, `common/lobbook.py`) made a fair
     comparison possible. v2 keeps this design: every baseline is scored through the same engine and metrics.

## 4. Adopt / improve / reject for MSCL v2

| Source | Adopt | Improve | Reject |
|---|---|---|---|
| ABIDES | Discrete-event kernel with per-message latency; agent / exchange separation; L1 / L2 / L3 query API | Calibrated (not hand-set) background flow; deterministic integer clock; fees | Exogenous fundamental oracle as the price driver; Python core for throughput |
| JAX-LOB | Replay of LOBSTER-format messages with agent orders inserted; batch evaluation | Variable-length queues on CPU; exact replay with order identities (hypothetical-order reference) | GPU fixed-capacity order arrays as the core engine (DR-15) |
| LOBS5 / TRADES / MarS / M3 | As external baselines scored through v2's engine and metrics (Experiment 11) | — | As the core order-flow model: cost, opacity, OOD risk (`literature_survey.md` §2.6) |
| QR (HLR; Noble et al. 2026) | State-dependent intensities on queues; signed-flow feedback for emergent impact; the project → estimate → validate → adapt workflow | Real tick grid for small-tick names; order-level cancellation targeting; hidden liquidity; latency | Reference-price jump θ and book re-initialisation as default price mechanisms (audit AUD-07) |
| Hawkes simulators (El Karmi; Jericevich et al.) | Deterministic engine + point-process flow; time-rescaling diagnostics; closed-loop calibration lesson | State dependence | Pure Hawkes without state (drift; `mscl_lob` AUD-10) |
| hftbacktest / NautilusTrader | Latency model layers (order entry, response, feed); exchange-like order handling; Rust core with Python API; replay backtest as a reference mode | Replace probabilistic queue models with exact MBO queues where data allow | Probabilistic "fill-on-touch" style fill models in the generative simulator (EV-06) |
| mbt-gym, PyMarketSim | Gym-style wrapper for RL strategies on top of the event API | — | Stylised or synthetic-fundamental dynamics as evaluation environments |
| mscl_lob | Statistics, pre-registration, real-label oracle runs, Hawkes EM, splits | — | Aggregate book, imposed impact, stabilisers (audit §1) |
| LOB-Bench | Its LOBSTER-format metrics, for comparability with the literature | Add conditional, joint, execution and impact metrics, plus real-to-real reference bands | Discriminator score as an acceptance criterion |

## 5. Baselines for Experiment 11

To be scored through v2's engine and benchmark (`experimental_protocol.md`, Experiment 11):

| Id | Baseline | Why | Feasibility |
|---|---|---|---|
| B-REPLAY | Exact MBO replay (non-reactive) | Upper bound on marginal realism; zero impact | ✓ (data on hand) |
| B-POI | Poisson ZI / CST in v2's engine | Classical minimal model | ✓ |
| B-QR | HLR queue-reactive (sizes, Bodor–Carlier) in v2's engine | Strongest statistical family without feedback | ✓ |
| B-HAWKES | Pure multivariate Hawkes in v2's engine | Clustering without state | ✓ |
| B-ABIDES | ABIDES RMSC04 | Most used open ABM | ✓ (`mscl_lob` ran it) |
| B-GEN | LOBS5 (and TRADES if a checkpoint can be trained), short horizons only | Deep generative reference | ◐ cost-limited, as in `mscl_lob` |
| B-MSCL1 | `mscl_lob` oracle executor (real labels, final layer) | Previous in-house system | ◐ aggregate book: book-state and price metrics only |
