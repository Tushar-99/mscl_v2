# Background market participants

This is the deliverable for brief §3D and §5D. Its aim is the **minimum** set of background components that
reproduces realistic order-book evolution and strategy interaction (DR-13). It is not a simulation of individual real
traders.

## 1. Which participant behaviours matter for LOB realism

| Behaviour (brief §3D) | Effect on the book that a strategy feels | Literature | v2 component |
|---|---|---|---|
| Market makers / liquidity providers | Depth at and near the best; quick cancels; quote skew with inventory | [menkveld2013high; avellaneda2008high; gueant2013dealing] | L-A (statistical), optionally L-C |
| HFT submission / cancellation | Fleeting orders, clustering, queue churn | [hasbrouck2009technology; hasbrouck2013low]; EV-08 | L-A (cancel model C2 fleeting component; Hawkes) |
| Liquidity takers (uninformed) | Marketable flow | [smith2003statistical] | L-A (MKT intensities) |
| Institutional execution algorithms | Persistent one-sided flow; long memory of signs; competition for liquidity | [lillo2005theory; toth2015why; bacry2015market] | **L-B metaorder population** |
| Retail flow | Small marketable orders; special priority (ELO) | Nasdaq Rule 4757 | L-A marks + ELO class |
| Inventory-sensitive market making | Withdrawal and skew under one-sided pressure or volatility | [avellaneda2008high] | L-A state dependence + flow memory M_t; L-C for stress |
| Strategic limit-order placement | Placement-depth trade-off | [parlour1998price; rosu2009dynamic] | L-A offset marks (state-dependent) |
| Liquidity-seeking | Sweeps when depth is available | [bodor2024novel] | L-A MKT size conditional on opposite depth |
| Adaptive behaviour | Responses to the state and to recent flow | [huang2015simulating; noble2026bridging] | L-A (μ_e(x), θ_e M_t) |
| Herding / correlated flow | Clusters of same-direction orders | [kirman1993ants]; mostly splitting per [toth2015why] | Hawkes cross-excitation in L-A; L-B |

## 2. The three layers

### 2.1 L-A: statistical background flow (always on)

* **What it is.** The state-dependent marked point process of `order_flow_models.md`. It represents the *aggregate*
  of all participants whose behaviour can be summarised as a reaction to the book state and recent flow.
* **What it covers.** Most of what the brief lists as agent behaviour enters here as estimated state dependence, not
  as explicit agents:
  * reactive liquidity provision;
  * quick cancellation;
  * uninformed taking;
  * adaptive placement.

### 2.2 L-B: metaorder population (kept only if Experiment 12 shows it is needed)

* **Why.** A stationary state-dependent process with short-memory kernels cannot produce trade-sign autocorrelations
  that decay as a power law with γ ≈ 0.2–0.7 [lillo2004long]. The documented cause is order splitting
  [toth2015why; lillo2005theory].
* **Model.** Background metaorders arrive as a non-homogeneous Poisson process with intraday seasonality. Each one has:

| Attribute | Distribution | Identification |
|---|---|---|
| Size L (shares) | Pareto tail P(L > x) ∝ x^(−α), with α from the LMF relation γ = α − 1 [lillo2005theory], γ measured on training days | Indirect (sign-ACF exponent) |
| Side | ±1, independent across metaorders | Assumption (AS-08) |
| Horizon / participation | Participation-rate distribution (e.g. lognormal around 1–10 %) | Weak; prior from literature [bacry2015market]; sensitivity in Experiment 12 |
| Child execution style | Mix of marketable children and passive children with a deadline, POV-like, with randomised timing | Weak; constrained by the passive / aggressive split of the flow |

* **Consistency with L-A (no double counting).** Children of L-B metaorders *replace* part of L-A's flow:
  * L-A's MKT and ADD baselines are rescaled so that L-A + L-B reproduces the total observed intensities by state
    (joint calibration, `calibration_methodology.md` §4);
  * the share π_B of marketable volume coming from L-B is a calibrated parameter, constrained by the ACF level C(1)
    and by aggregate rates.
* **Data that help.** The CHI-X Canada rebuilds carry **broker IDs** on every order (EV-10). There, the split of sign
  persistence into "same broker" (splitting) and "different brokers" (herding) can be measured directly, as in
  [toth2015why], giving an external check on π_B and α. Broker IDs are not account IDs, so they bound the splitting
  share rather than measure it.

### 2.3 L-C: strategic market makers (stress scenarios only, unless Experiment 12 says otherwise)

* **Why it is optional.** L-A's state dependence and flow memory already reproduce *average* liquidity reactions.
  An explicit agent is justified only for **withdrawal** behaviour beyond the calibrated range: correlated
  cancellation of most best-level liquidity when inventory or volatility thresholds are crossed.
* **Model.**
  * N_MM agents quote at or near the best with inventory skew (Avellaneda–Stoikov / GLFT form
    [avellaneda2008high; gueant2013dealing]).
  * They pull quotes when their inventory |q| > q̄ or their short-horizon realised volatility > σ̄, then re-enter
    after a recovery time.
  * They replace a fraction π_C of L-A's displayed best-level adds (rescaled as in L-B).
* **Calibration.** Partly identifiable:
  * Nasdaq ITCH `F` messages carry MPID attribution for some orders (dropped by the current converter, audit §4,
    task T-D1);
  * CHI-X broker IDs show the depth share of the top liquidity-providing brokers and their behaviour around large
    moves.
  Parameters not identified are set as documented assumptions with stress ranges (`stress_testing.md` ST-06).

## 3. What is deliberately not included

| Excluded | Why |
|---|---|
| Fundamental-value agents with an exogenous value process (ABIDES-style) | Introduces a price oracle that drives prices independently of the book (conflicts with R-06); its parameters are not identified from LOB data (`literature_survey.md` §4.5) |
| Chartist / momentum agents | Their effect on LOB statistics is captured by M_t and the Hawkes terms; separate agents add unidentified parameters |
| Individual trader simulation | Not required (brief §5D); not identifiable from anonymous data |
| Learning or adaptive background agents (RL) | Non-stationary environment; cannot be calibrated to data; reserved for multi-strategy studies (I-07), never the default |

## 4. Minimal-set test (Experiment 12)

| Configuration | Compared on |
|---|---|
| L-A only | All benchmark dimensions; especially sign-ACF level and exponent (M-TM-02), metaorder diagnostics (M-LQ-07), withdrawal episodes (EXP-8) |
| L-A + L-B | Same |
| L-A + L-B + L-C | Same, plus stress fidelity |

**Decision rule.**
* A layer is kept if it improves the R2R pass rate on its target metrics, with a day-block bootstrap CI excluding
  zero, without degrading other dimensions beyond their R2R bands.
* Otherwise it is dropped and the limitation is recorded (for example, "long memory not reproduced").

## 5. Participant-level data needed

| Data | Use | Status |
|---|---|---|
| ITCH `F` (MPID-attributed adds) | Share and behaviour of attributed market makers | On hand in the raw ITCH. Converter task T-D1 |
| CHI-X broker IDs | Splitting vs herding; liquidity-provider concentration | On hand (26 days, 22 symbols, ms timestamps) |
| Account-level data (regulatory, e.g. CAT) | Direct metaorder identification | Not available. Out of reach (AS-08) |

## 6. As built (Stage 7 increment 4)

* **Code.** `crates/mscl-agents`: `MetaorderExecutor` (L-B) and `MarketMaker` (L-C), implementations of the kernel's
  `Agent` trait (own latency profile and stream, the public MBO feed through the local book, submit / cancel / replace
  through the engine); `AgentsConfig` / `install` for `flow-sim --agents FILE`; L-A rescaling by `M1Params.scale`
  ([adds, market orders]; the excitation unchanged).
* **L-B as specified in §2.2:** Poisson metaorder arrivals; size Pareto with tail α = 1 + γ̂ (γ̂ the sign-ACF exponent of
  the calibration days, clipped to [1.3, 2.0]); side ±1 independent; participation lognormal per metaorder; children
  every check interval for the participation deficit, marketable or passive at the own best with a deadline (then
  re-sent marketable). Every metaorder is logged (start, end, size, executed, VWAP, mid at start and end and 60 s /
  300 s after) for M-LQ-07.
* **L-C as specified in §2.3:** GLFT quotes with inventory skew [gueant2013dealing], post-only and never through the
  opposite best; withdrawal when |inventory| exceeds q̄ (then the inventory is flattened with a marketable order, so the
  agent is not withdrawn for good) or the realised mid volatility over a window exceeds σ̄; re-entry after a recovery
  time.
* **Tests:** A-1 (GLFT quotes: symmetric, skew, widening with volatility), A-2 (inventory limit, withdrawal, flattening,
  re-entry), A-3 (metaorders complete exactly; realised participation within a factor 2 of the target), A-4
  (determinism with common random numbers).
* **Calibration** (`python/mscl_v2/exp/abm_calib.py`): simulated method of moments with common random numbers and
  CMA-ES [hansen2016cma; franke2012structural] on 13 moments (event rates, L1 sizes, spread, sign autocorrelation C(1)
  and C(10), mid-change rate, 1-minute realised variance), weighted by their real day-to-day variance; per stock and
  era in two folds (alternate days calibrate and test).
* **Experiment 12 configurations**, each calibrated on its own: L-A with its scale free (2 parameters), L-A + L-B (5),
  L-A + L-B + L-C (7), against the unscaled M3qdr; the decision rule of §4.
* **Not built, as decided in §3:** value agents driven by an exogenous fundamental (they would violate R-06) and
  momentum agents. The user's request for an "agentic" simulator (2026-12-07) is met by L-B and L-C, the agent layers
  of this design.
