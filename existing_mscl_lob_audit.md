# Audit of the existing `mscl_lob` implementation

**Purpose.** Establish what `mscl_lob` actually implements, what can be reused for MSCL v2, and which mechanisms are
missing, unrealistic or unsupported. `mscl_lob` was not modified: every file it contains was only read, and the
empirical probes were written to `mscl_v2/analysis/`.

**Scope and method (1 Dec 2026).**
* Every core module was read in full or by function: `src/mscl/` (14 modules, 4,000 lines), `configs/study.yaml`,
  `docs/01–07`, `REPORT.md` §2, §5 and §6.10–6.18, and `baselines/README.md`.
* The external code used by the study was also read, on the n65 cluster: the ITCH / IEX / CHI-X filters and
  `itch_to_lobster.py` in `/wd/users/s24124/BRACE/tools/`. So were the vendored ABIDES and JAX-LOB (LOBS5) sources in
  `baselines/ext/`.
* Claims were checked against code with line references. Where data could settle a question, it was measured. The
  probes are `analysis/empirical_probe.py` and `analysis/hypothetical_fill_probe.py`, with results in
  [`analysis/empirical_evidence.md`](analysis/empirical_evidence.md) (EV-xx).
* The audit does not assume the existing architecture is correct. `mscl_lob` was built to answer a different
  question: whether a learned controller of *mechanism parameters* gives interventional fidelity. It was not built as
  an execution environment for strategies. Several findings below follow from that difference in purpose, not from
  errors.

Severity: **Blocking** = cannot be used for pre-deployment strategy testing; **Major** = biases execution or price
outcomes; **Minor** = documentation, convenience or performance.

---

## 1. Summary verdict

| Component | Verdict for v2 | Reason (details in §3) |
|---|---|---|
| Order-book representation (aggregate coarse-tick queues, `engine.py`) | **Replace** | No order identity, no queue position, coarse ticks merge up to 7 real price levels (EV-04), sizes are continuous fractions of the day's average event size |
| Matching engine | **Replace** (none exists) | Market orders deplete aggregate queues. Passive agent orders never execute (`engine.py:594-599`) |
| Event taxonomy (16 types, best-relative coarse levels) | **Replace** | Real event semantics are lost: replaces, partial cancels, hidden executions, order identity |
| Hawkes estimation code (`hawkes.py`: EM, Ogata thinning, sum-of-exponentials) | **Reuse with modification** | Correct and tested on synthetic data (E0); re-target to order-level marks and state-dependent baselines |
| Queue-reactive tables (`profiles._qr_table`) | **Reuse the idea, re-estimate** | HLR-style intensity by queue bin is the right family. It must be re-estimated in real ticks and lots with per-order cancellation |
| Impact layer (reaction / square-root layer) | **Do not port** | It imposes a price target on the book. Impact must emerge from order flow (§3.11) |
| Mechanism-space controller (diffusion, `controller.py`, `ctrl_data.py`) | **Out of scope for the core** | Possible later as a scenario generator over calibrated parameter sets |
| Data converter (BRACE `itch_to_lobster.py`) | **Reuse with fixes** | Exact order-level rebuild with integrity counters. It drops replace linkage, auction / NOII messages and non-display attributes |
| LOBSTER → event-array preprocessing (`lobster.py`) | **Replace** | 10:00–15:30 only, coarse ticks, merged executions, hidden executions dropped |
| Interventional test protocol (`impact.py`, C1–C5, pre-registration practice) | **Reuse** | Becomes one diagnostic block in Experiment 6 (liquidity and market impact) |
| Distributional metrics (`metrics.py`: W1 / L1, discriminator, Hurst, sign memory) | **Reuse partly** | Marginal metrics are insufficient alone (requirement 15). The discriminator saturates (M-10). The sign-memory exponent is ambiguous (M-14) |
| Strategy testing (`execution.py`: 9 schedule / RL policies, market orders only) | **Replace** | No limit orders, no cancels, no latency, no fees, no execution reports, and agents read engine state directly |
| Replay controls (`replay.py`) | **Reuse the idea, re-implement at order level** | Aggregate-deficit replay becomes exact-queue MBO replay (EV-06) |
| Split / stress-rule infrastructure (`data.py` strata, date-blocked splits) | **Reuse** | Sound blocked design. Extend to more days |
| Statistics (`impact.day_bootstrap`, Holm, wild cluster bootstrap) | **Reuse** | Day-clustered resampling is the right unit |
| Compute scripts (SLURM / MPS drivers) | **Reuse patterns only** | Cluster-specific. v2 runs CPU-parallel simulations (`computational_requirements.md`) |
| Price-time book with order IDs (`baselines/common/lobbook.py`) | **Reuse as the Python reference model** | Correct FIFO matching and LOBSTER output. Becomes the slow *oracle* for differential testing of the v2 engine |

---

## 2. What `mscl_lob` established (lessons that v2 must keep)

These are results, not code, and they constrain v2's design:

1. **The executor driven by real mechanism labels passed all five pre-registered impact criteria on fresh days**
   (`REPORT.md` §6.18). The learned generator did not. In practice, realism came from calibration to the real state
   path, not from generative flexibility.
2. **Impact was imposed, not emergent.** With Γ = 0 the metaorder impact was −0.2 bps (`docs/06` M-4). Every
   impact result measured the parametrised propagator inside the engine. v2 must not repeat this if it is to claim
   that market impact is a simulator *output*.
3. **Impact labels estimated from public data are poorly identified.**
   * Nasdaq: the day-level β sits at the grid edge on 92 % of stock-days.
   * IEX: the impact-regression R² median is 0.015 (`docs/02` §2.6).
   * Public data have no metaorder identities, so a simulator cannot be calibrated to metaorder impact directly
     (`calibration_methodology.md` §6).
4. **A single venue that is a small share of a fragmented market is not a closed book.** IEX quotes follow prices
   set elsewhere. The executor could not reproduce IEX dynamics, and 99th-percentile 5-min moves were 35× too large
   (`REPORT.md` §5). This drives decision DR-03 (market profiles, a closed-book validation venue).
5. **Marginal distributional distance did not predict interventional or decision fidelity** (13 simulators, ρ 0.20,
   p 0.49). **A sequence discriminator saturated at 1.00** for every aggregate simulator. Both findings shape
   `benchmark_design.md`.
6. **Survivorship from explosion guards biases scores.** Rollouts stopped by the guard were excluded (`simulate.py:257-266`,
   M-13). v2 must report instabilities as failures, not drop them.
7. **Pre-registration with SHA-256 freezing worked** and caught post-hoc choices. It is kept in
   `reproducibility_protocol.md`.
8. **Held-out days were reused** (M-12, §6.16 "held-out days used twice"). v2 needs a data budget with untouched
   confirmation days (`calibration_methodology.md` §8).

---

## 3. Component audit

### 3.1 LOB architecture

* `LOBEngine` (`engine.py:70-319`) simulates B independent books in a batch on the GPU. Each step runs one Ogata
  thinning candidate per rollout (`_step_fn`, `engine.py:523`), compiled with `torch.compile` and replayed with
  CUDA graphs (`make_runner`, `engine.py:292-318`).
* The "executor" (order flow) and the "exchange" (book mechanics) live in the same pure function. There is no
  separation between order generation, matching and market-data dissemination.
* Agent orders (the metaorder children) are applied inside the same step, after the background event
  (`engine.py:592-646`), with zero latency.
* **AUD-01 (Blocking):** there is no separation between the exchange, the participants and the market-data
  channel. A strategy reads the engine's internal tensors directly (`execution.py:89-96` reads `e.S["Q"]`,
  `e.S["vol_mo"]`). Requirement 7 (no access to unavailable information) cannot be enforced.

### 3.2 Order-book representation

* `Q[B, 2, L]` holds aggregate queue sizes on L = 6 contiguous **coarse** price levels per side (`engine.py:33`).
  Only levels 0–2 receive events; levels 3–5 are a reservoir.
* Prices are in coarse ticks w = max(1, round(median spread in ticks)) of the day (`lobster.py:75`). Sizes are in
  units of the day's average event size, as continuous floats (`lobster.py:115`).
* **AUD-02 (Blocking): coarse ticks destroy the price grid for small-tick stocks.**
  * On 8 Dec 2025 the median spread was 7 ticks for AMD and 5 ticks for MSFT (EV-04). One coarse tick therefore
    merges 5–7 real price levels and all their queues.
  * Sub-spread order placement, which accounts for most order flow in small-tick stocks, is not represented.
  * Queue sizes at a "level" are sums over several real prices.
* **AUD-03 (Blocking): no order identity.** There are no order IDs, so:
  * there is no FIFO, no queue position and no partial-fill bookkeeping per order;
  * the agent's resting order cannot be tracked;
  * time-to-cancel is "n.i." for every simulator (`docs/02` §2.5).
* **AUD-04 (Major): sizes are not integer lots.** Fractional AES units ignore round- and odd-lot structure.
  * Odd lots (< 100 shares) were 16 % (AMD), 52 % (NVDA) and 71 % (MSFT) of adds on 8 Dec 2025 (EV-05).
  * Executions merged by timestamp and direction (`lobster.py:78`) further blur the size distribution.
* **AUD-05 (Major): artificial liquidity.**
  * The best level is clamped to at least 0.5 AES on both sides after every event (`engine.py:233`, `487-488`),
    so a side can never empty.
  * Deep levels are redrawn from an unconditional quantile table when the book shifts (`_fresh`, `engine.py:338-344`).
  * Queues are capped at 200 AES (`engine.py:646`).
  * The spread is capped at 20 coarse ticks with a symmetric pull-in (`engine.py:516-519`).
  * Each of these creates or removes liquidity that no participant submitted.

### 3.3 Matching engine

* None exists in the usual sense.
* A market order removes volume level by level from the aggregate queues and shifts the book (`_apply_mo`,
  `engine.py:457-470`). A limit add increments a level (`engine.py:560`). A cancel decrements one
  (`engine.py:561`). An in-spread add inserts a new level uniformly inside the gap (`engine.py:562-570`).
* **AUD-06 (Blocking):** marketable limit orders, IOC / FOK, partial fills against individual orders, rejections,
  modifications, self-trade prevention, auctions and halts are all absent. Trades exist only as volume removed
  from a level. The trade price is the coarse level price.
* **AUD-07 (Major): non-mechanical price moves.**
  * After a best level is depleted, the "Model III" rule resolves the depletion at once with probability 0.8. The
    price then moves with probability θ_move, or else the level refills at the old price (a "bounce")
    (`engine.py:493-505`, constants at `35-36`).
  * After any best-price change, levels 1–3 on both sides are redrawn with probability 0.5 (`engine.py:506-515`).
  * These are statistical shortcuts from Huang, Lehalle & Rosenbaum (2015) Model III. They make price changes
    partly exogenous to the order flow. With a strategy present, the redraw also erases the strategy's footprint on
    the queues.

### 3.4 Order lifecycle and event processing

* Events are one of 16 types: limit add at coarse level 0–3 per side, cancel at level 1–3, market buy / sell
  (`data.py:22-30`).
* A thinning candidate is accepted or rejected. The accepted event is applied, then the agent order, then
  normalisation (`engine.py:529-572`).
* **AUD-08 (Major):** there is no order lifecycle: no new → acknowledged → partially filled → filled / cancelled
  states, and no replace semantics.
  * In the real data, a replace (ITCH `U`) is a delete plus an add with a new ID and loses priority
    (`itch_to_lobster.py`, converter docstring).
  * Partial cancels (LOBSTER type 2) keep priority. These are distinct mechanics in v2.
* **AUD-09 (Major): timestamps.**
  * The clock is float64 in the state, but recorded traces and child times are float32 (`engine.py:633`, `655`).
    At t ≈ 50,000 s, float32 resolves only about 4 ms.
  * 18–36 % of real messages share an exact nanosecond timestamp with their predecessor (EV-03), so ordering must
    use sequence numbers.

### 3.5 Order arrival and cancellation models

* Intensities are a queue-reactive baseline × mechanism scale × (1 − n) plus multivariate Hawkes excitation with
  three exponential decays, capped at 10× the training mean rate (`_base`, `engine.py:359-407`; `_intensity`,
  `422-454`). In-spread adds also depend on a 9-cell spread × imbalance table.
* Cancels are an intensity per level with no per-order hazard (`engine.py:561`), so the engine cannot represent
  which order in the queue is cancelled.
* **AUD-10 (Major):** the bid / ask symmetry is imposed (`profiles.symmetrise`, `profiles.py:115-136`), and the
  market-order queue-reactive factor is capped at 3 (`profiles.stabilise`, `profiles.py:110`). Both are
  stabilisers, not estimates. They were added because free simulation drifted or cascaded.
* **AUD-11 (Major): rate gains were tuned by simulated moments on validation windows** (`calibrate_executor.py`).
  They compensate for the gap between conditional estimation on the real state path and free simulation, in which
  the state distribution differs. This is a known symptom of a misspecified state-dependent model. v2 handles it
  with explicit closed-loop calibration diagnostics (`calibration_methodology.md` §5).
* Order sizes come from unconditional per-group quantile tables (`engine.py:543-545`): they do not depend on the
  state. Bodor & Carlier (2024) show that state-dependent sizes matter for volatility.

### 3.6 Trade execution and transaction mechanics

* An agent market order sweeps levels and is charged Σ take × coarse price (`_apply_mo`, `engine.py:465-466`).
* **AUD-12 (Blocking): no fees, no rebates, no latency, no rejections, no partial-fill reports.**
* **AUD-13 (Blocking): passive agent orders never execute.** A passive child adds volume to the agent's own best
  level, but its fills are never tracked (`engine.py:594-599`; the comment reads "no execution"), and
  `agent_filled` counts market orders only.
* **AUD-14 (Major): `latent_refill`.** Volume an agent takes without clearing the best level is restored at once
  (`engine.py:609-611`). This is favourable to the agent and removes its liquidity consumption. It was used in the
  final square-root layer runs (§6.16–6.18).
* Hidden executions (LOBSTER type 5) are removed from the fitted flow (`lobster.py:101`). They were 19–35 % of
  executed volume on 8 Dec 2025 (EV-02), so a strategy's marketable orders never meet hidden liquidity.

### 3.7 Queue-position modelling

* **AUD-15 (Blocking):** there is none. With aggregate queues and no order identity there is no queue position, no
  execution probability per order, no time-to-fill, and no effect of cancellations ahead of or behind the order.
* EV-06 shows why this matters. For a non-cancelling 100-share order at the best, the naive rule "filled when the
  market trades at my price" overstates the 1-s full-fill probability about 2× on small-tick names (AMD 0.22 vs
  0.11; MSFT 0.23 vs 0.10). A trade-through rule understates it about 3× on large-tick names (INTC 0.09 vs 0.28).

### 3.8 Price and spread formation

* The mid moves by aggregate depletion (`_apply_mo`), in-spread inserts, the Model III resolve / bounce rule, the
  spread cap and, in sqrt mode, by a direct re-quote of the whole book by one coarse tick (`engine.py:553-555`,
  `573-574`).
* Microprice, order-flow imbalance and depth are computable only on coarse levels.
* **AUD-16 (Major):** the price is *partly* order-flow driven and partly rule driven (AUD-07). The re-quote of the
  square-root layer moves the price without any order (AUD-17).

### 3.9 Order-flow generation

* The flow is a Hawkes + queue-reactive point process over 16 types. Its window-level (5-min) parameters θ (13
  dims) are either real labels ("oracle"), stock means ("static"), or generated by a diffusion controller (V2–V5).
* Strengths: a clean point-process formulation with exact thinning, state dependence, clustering, and
  sum-of-exponentials kernels with an EM estimator validated on synthetic data (E0).
* Weaknesses:
  * the baseline / branching split is poorly identified (`engine.py:183-189` comment: test R² of the old mapping
    −21 to +0.6);
  * the window-level parameter path is exogenous;
  * there are no marks beyond type and size: no price offset in real ticks, no order lifetime, no hidden flag.

### 3.10 Market participants

* There are no agents except the single "agent" executing a metaorder. V1 (DigMA-style) uses stateless
  mid-anchored order placers without cancellations (`engine.py:362-370`).
* The background flow is aggregate. Market makers, institutional metaorders and fast traders are not represented,
  so the long memory of trade signs is not generated: simulated sign-ACF exponents were 0.13–0.27 vs 0.90 real,
  with an ambiguous reading (M-14).

### 3.11 Liquidity and market-impact modelling

* **AUD-17 (Blocking for v2's purpose): the impact is a control target.** A tagged reaction layer drives the
  agent-attributable displacement D toward Γ φ_t (old layer) or toward a square-root propagator with a lasting
  fraction `perm` (final layer) (`engine.py:431-446`).
  * This guarantees concave impact by construction: Γ = 0 gives −0.2 bps (M-4).
  * For strategy testing, the impact of any strategy, including passive ones, would be whatever the layer is set
    to. It would not follow from the strategy's interaction with liquidity.
* `latent_refill` (AUD-14) and the redraw rules (AUD-07) also change resiliency mechanically.
* Resiliency is therefore not an emergent property. "Depth recovery" after a sweep comes from `_fresh` draws and
  the Model III redraw.

### 3.12 Calibration and parameter estimation

* Per-window labels θ_k are estimated by window Hawkes fits (estimator (c)) and a transient-impact regression.
  Per-stock profiles come from training days only (`profiles.build_profile`). Rate gains, θ_move, directional gains
  and the activity model are fitted by simulated moments on validation windows.
* Good practice to keep:
  * strict training-day profiles;
  * date-blocked splits;
  * frozen, hashed calibration records;
  * an explicit record of every deviation (`configs/study.yaml` "(DEV)").
* **AUD-18 (Major):** several calibrated quantities are stabilisers selected for stability (the branching
  simulation cap 0.80 vs estimation cap 0.95, `study.yaml` `hawkes.sim_cap`). Label uncertainty is not propagated
  (Wald coverage ≈ 0.15, `docs/02` §2.9). v2 response: `parameter_estimation.md` §9.
* **AUD-19 (Major):** there are 20 Nasdaq days spanning 7 years. Train (2019–21) and test (2025–26) are years apart,
  and most stocks have 0–2 stress days. This is too little to estimate state-dependent order-level models with
  uncertainty.

### 3.13 Benchmark metrics

* **D0** is W1 / L1 on spread, L1 volumes, imbalance and inter-arrival times, conditional on hour or spread, plus a
  gradient-boosted discriminator. **D3** is drift, Hurst and sign memory. **D4** is ranking agreement.
  **C1–C5** test impact build-up, monotonicity, visibility, the square-root law and relaxation.
* Missing:
  * joint and conditional order-flow statistics (response functions, event-type cross-correlations, conditional
    intensities);
  * queue-level statistics (queue size by level, depletion and replenishment times);
  * execution metrics of any kind;
  * intraday seasonality;
  * point-process goodness of fit (time rescaling).
* **AUD-20 (Major):** the discriminator saturates (M-10), and the real-data reference variability was not used to
  set acceptance thresholds. v2 adopts a real-to-real reference band (`benchmark_design.md` §3).

### 3.14 Strategy-testing capabilities

* `ExecEnv` (`execution.py:76-130`) runs a buy parent order with 30-s decisions. Every child is a market order;
  any remainder is forced at T. The cost is shortfall against the arrival mid.
* Policies: TWAP, VWAP, POV, Almgren–Chriss, Obizhaeva–Wang, PPO, DDQN.
* **AUD-21 (Blocking):** strategies cannot post limit orders that execute, cancel, modify, see execution reports,
  pay fees or experience latency.
  * The POV policy observes the engine's exact background market-order volume (`execution.py:94-95`), which is
    information a real strategy would get only from the trade feed, with delay.
  * There is no market-making or passive-execution support, which together make up most of the strategy classes in
    scope.

### 3.15 Computational efficiency and reproducibility

* **Efficiency.** The batched GPU design is fast for many identical aggregate rollouts. But the memory notes record
  that the simulator is latency bound: one event per step, a chain of tiny kernels, and DCGM SM activity of 1–33 %
  while `nvidia-smi` showed 80–100 %. MPS gave about 2.8× aggregate throughput. Order-level books with
  variable-length queues do not map to this design (JAX-LOB uses fixed-capacity arrays per side,
  `baselines/ext/LOBS5/AlphaTrade/gymnax_exchange/jaxob/JaxOrderBookArrays.py`).
* **Reproducibility.**
  * The repository is not under version control (R-3).
  * There are no unit tests for the engine (none in `src/`; `scripts/test_engine.py` is a smoke / speed test).
  * Results reproduce in distribution, not bitwise (R-5: CPU vs CUDA random numbers, GPU non-determinism).
  * Common random numbers across paired arms (`_rand` with `pid`, `engine.py:323-326`) are a good idea to keep.

---

## 4. Data pipeline audit (`BRACE/tools/itch_to_lobster.py` and filters, read on n65)

| Aspect | Finding | Consequence for v2 |
|---|---|---|
| Message coverage | ITCH `A F E C X D U P Q H` handled; IEX `a M R L T C H`; CHI-X `A E X P H` | Order-level rebuild is possible for all three venues |
| Replace (`U`) | Emitted as deletion (old id) + new order (new id) at the same timestamp; **the link is not written** | Modifications cannot be distinguished from cancel + new. Fix: write a `replace_of` column (Stage 6 data task) |
| Execution with price (`C`) | Book updated at the order's price; the execution price and printable flag are not kept | Fix: keep execution price and printable flag |
| MPID attribution (`F`) | Treated as `A`; the attribution is dropped | Keep the MPID (participant studies, `background_agents.md` §5) |
| Hidden / non-cross trades (`P`) | Kept as type 5 with side | Needed for hidden-liquidity modelling |
| Auctions (`Q` cross, NOII `I`) | Cross volume kept; NOII imbalance messages not parsed; only 09:30–16:00 written | Opening / closing auctions cannot be modelled from current rebuilds. Parse NOII (Stage 9) |
| Halts / LULD | `H` kept as type 7; LULD band messages (`J`) and MWCB not parsed | Price-band validation needs the LULD reference price. Parse `J` |
| Integrity checks | Counters for unknown refs, crossed rows, executions off best, negative sizes | Good; extend with FIFO consistency (EV-07) |
| IEX `M` (modify) | Priority kept when only the size falls (flag bit 0), else delete + add with the **same** id | Correct per IEX semantics; v2's data model must allow id reuse after re-pricing |
| CHI-X layout | Reverse-engineered from data; the specification could not be downloaded; ms timestamps | Usable with caution; integrity counters only |

---

## 5. Reuse map

| `mscl_lob` file | Disposition in v2 | Where |
|---|---|---|
| `baselines/common/lobbook.py` | Port as the pure-Python reference matching model (oracle for differential tests) | `software_architecture.md` §10 |
| `src/mscl/hawkes.py` (EM, thinning, `_full_R`) | Re-use algorithms; generalise to marks and state-dependent baselines | `order_flow_models.md` §4 |
| `src/mscl/profiles.py::_qr_table` | Re-implement in real ticks / lots with occupation-time estimator | `parameter_estimation.md` §3 |
| `src/mscl/impact.py` (C1–C5, `fit_law`, `day_bootstrap`) | Keep as a diagnostic block of Experiment 6 and the statistics library | `benchmark_metrics.md` M-LQ-07 |
| `src/mscl/metrics.py` (W1, L1, Hurst, sign memory) | Keep; add the ACF level and lag count (M-14), conditional and joint metrics | `benchmark_metrics.md` |
| `src/mscl/replay.py` | Re-implement as exact-queue MBO replay | `queue_dynamics_and_execution.md` §6 |
| `src/mscl/data.py` (strata, splits) | Keep the logic; generalise to market profiles | `calibration_methodology.md` §8 |
| `src/mscl/engine.py`, `simulate.py`, `controller.py`, `ctrl_data.py`, `labels.py`, `execution.py`, `lobster.py` | Not ported | — |
| `scripts/*` (SLURM, MPS, claims-based task pools) | Patterns reused for CPU arrays | `computational_requirements.md` §5 |

---

## 6. Findings register

| Id | Severity | Finding | Evidence | v2 response |
|---|---|---|---|---|
| AUD-01 | Blocking | No exchange / participant / market-data separation; agents read engine state | `execution.py:89-96` | DR-06 information firewall |
| AUD-02 | Blocking | Coarse ticks merge up to 7 price levels | `lobster.py:75`; EV-04 | DR-01 real tick grid |
| AUD-03 | Blocking | No order identity | `engine.py:33`, design | DR-01 MBO book |
| AUD-04 | Major | Continuous sizes, merged executions | `lobster.py:78,115`; EV-05 | DR-02 integer lots, raw messages |
| AUD-05 | Major | Artificial liquidity (best ≥ 0.5, redraws, caps) | `engine.py:233,338-344,487,516,646` | DR-09 no injected liquidity; empty sides allowed |
| AUD-06 | Blocking | No matching engine; no order types / rejections / auctions | `engine.py:457-470` | `matching_engine_specification.md` |
| AUD-07 | Major | Resolve / bounce and redraw rules move prices without orders | `engine.py:493-515` | DR-08 prices only from matched events |
| AUD-08 | Major | No order lifecycle or replace semantics | design; converter | `lob_mechanics.md` §4 |
| AUD-09 | Major | float32 time traces; timestamp collisions | `engine.py:633,655`; EV-03 | DR-11 integer ns + sequence numbers |
| AUD-10 | Major | Symmetry and caps imposed as stabilisers | `profiles.py:98-136` | DR-14 no stabiliser without a stability diagnostic |
| AUD-11 | Major | Moment gains compensate open/closed-loop mismatch | `calibrate_executor.py` | `calibration_methodology.md` §5 |
| AUD-12 | Blocking | No fees, latency, rejections | design | DR-12 latency + fee models |
| AUD-13 | Blocking | Passive agent orders never execute | `engine.py:594-599` | DR-04 agent orders are real book orders |
| AUD-14 | Major | `latent_refill` favours the agent | `engine.py:609-611` | Prohibited (requirement 10) |
| AUD-15 | Blocking | No queue position | design; EV-06 | DR-04, DR-05 |
| AUD-16 | Major | Price partly rule-driven | AUD-07 | DR-08 |
| AUD-17 | Blocking | Impact imposed by a reaction layer | `engine.py:431-446`; M-4 | DR-08, `price_formation.md` §5 |
| AUD-18 | Major | Stabilising caps; no uncertainty propagation | `study.yaml`; `docs/02` §2.9 | `parameter_estimation.md` §9 |
| AUD-19 | Major | 20 days over 7 years | `docs/02` §2.3 | DR-03, `dataset_comparison.md` |
| AUD-20 | Major | Discriminator saturates; no reference thresholds | M-10 | `benchmark_design.md` §3 |
| AUD-21 | Blocking | Market-order-only execution env; oracle volume feature | `execution.py:76-130` | `strategy_interface.md` |
| AUD-22 | Minor | No version control, no unit tests | R-3; `src/` | `reproducibility_protocol.md` |
| AUD-23 | Minor | Converter drops `U` link, `C` price, MPID, NOII, LULD | §4 | Stage 6 data task T-D1 |

**Overall.** `mscl_lob` is a careful study of *parametric interventional fidelity of an aggregate LOB*. It is not a
matching-engine-based execution environment, and no amount of tuning would make it one. The parts worth carrying
over are the statistics, the validation discipline (blocked splits, pre-registration, real-label oracle runs), the
Hawkes estimation machinery, the queue-reactive idea, and the order-level data rebuilds.
