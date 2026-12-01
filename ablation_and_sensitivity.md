# Ablation and sensitivity

This is the detailed plan for Experiment 12. It establishes which mechanisms contribute materially to realism
(R-10), how simplifications change outputs (brief §9, Experiment 12), and how sensitive results are to each
registered assumption (AS-xx).

## 1. Design

* **Reference configuration.** The model selected in Stage 3 (M4, or whatever Experiment 2 selects), with its
  frozen parameters.
* **One factor at a time (OFAT).** Each ablation changes one component. Parameters are re-fitted where the
  ablation changes the model, e.g. removing excitation requires re-estimating the baselines. This isolates
  *mechanism* effects from mere parameter mismatch.
* **Interactions.** The 4 ablations with the largest effects are crossed pairwise.
* **Outputs per ablation:**
  * the scorecard delta (pass rates and ρ per family, `benchmark_design.md`);
  * the execution delta (Experiment 5 cells);
  * the impact delta (Experiment 6 identifiable metrics);
  * the strategy delta on two reference strategies (passive-then-aggressive execution; AS market maker).
* **Statistics.** Paired by day, with CRN seeds. Day-block bootstrap CIs. Holm within the ablation family
  (`statistical_fidelity.md` §8).
* **Decision rule.**
  * A component stays if removing it worsens at least one Tier A metric, or the Tier B family pass rate, with the
    CI excluding zero.
  * Components with no material effect are removed for parsimony. The removal is recorded in the decision register
    (DR-07 / DR-13 updates).

## 2. Mechanism ablations

| ID | Ablation | Tests | Expected to affect | Decision |
|---|---|---|---|---|
| A-01 | Hawkes excitation off (M3 → M2), baselines re-fitted | Clustering | M-OF-03/08/09, M-TM-04/07 | DR-07 |
| A-02 | Flow memory off (θ = 0) | Emergent impact (DR-08) | M-LQ-03/08, M-PR-07, M-TM-05; strategy IS | DR-08 |
| A-03 | State dependence off (μ constant, Hawkes only) | Queue reactivity | M-BS-*, M-CV-03, stability (runaways) | DR-07 |
| A-04 | Unconditional marks (sizes, offsets) | [bodor2024novel] effect | M-OF-04/05, M-PR-01, volatility | DR-07 |
| A-05 | Cancel selection: C1 vs C2 vs uniform-random order vs newest-first | Queue advance (DR-05) | M-OF-07, M-EX-01…04 | DR-05 |
| A-06 | Hidden flow off; hidden lifetime ×0.5 / ×2 (AS-09) | Hidden liquidity | M-EX-06/07, strategy marketable costs | DR-18 |
| A-07 | Priority classes off (pure FIFO) vs the calibrated ELO share | EV-07 | M-EX-01 (large-tick cells), M-OF-07 | DR-21 |
| A-08 | Metaorder layer L-B off; α ± 0.2; π_B ×0.5 / ×2 | Long memory | M-TM-02/05, M-LQ-07, strategy impact | DR-13 |
| A-09 | Strategic MMs L-C on / off | Withdrawal | EXP-8 ST-06, M-LQ-01/02 | DR-13 |
| A-10 | Background reaction delay 0 / 10 µs / 100 µs / 1 ms (AS-05) | Reaction speed | M-EX-08, M-LQ-08, strategy markouts | AS-05 |
| A-11 | Seasonality off | Intraday | M-TM-01, M-OF-01 | — |
| A-12 | Replace modelled as independent cancel + add (no same-ns pairing) | EV-03 | M-OF-03/10, M-BS-07 | — |
| A-13 | Kernel variants: exponential vs power-law memory; decay grid ±1 octave | Kernel shape | M-TM-*, M-LQ-08 | — |
| A-14 | State discretisation ×0.5 / ×2 bins | Over- / under-fitting | Held-out LL; M-CD-* | — |
| A-15 | Exogenous reference-price covariate on (DR-22) | Away-market moves | M-PR-01/02 at ≥ 1 min; strategy P&L | DR-22 |
| A-16 | Same-ns tie rule: random (default) vs strategy-first vs strategy-last (AS-04) | Race sensitivity | Strategy fills under `colo_fast` | AS-04 |

## 3. Representation ablations (quantify what v2's design choices buy)

| ID | Ablation | Purpose |
|---|---|---|
| A-17 | MBP book + probabilistic queue model (power-law exponent n ∈ {1, 2, 3}) for strategy fills, with the same background flow | Measures the value of MBO strategy orders (DR-01, DR-04) on M-EX-* and strategy outcomes |
| A-18 | Coarse ticks (w = median spread, as in `mscl_lob`) for small-tick stocks | Measures the AUD-02 distortion on M-BS-*, M-EX-*, strategy costs |
| A-19 | Naive touch fill rule for strategy orders | Measures the EV-06 effect at strategy level |
| A-20 | Zero latency (vs profile) | DR-12; strategy sensitivity |
| A-21 | Zero fees (vs schedule) | DR-12; rebate dependence |
| A-22 | Clamped best level / redrawn deep levels (the `mscl_lob` stabilisers) | AUD-05 / AUD-07 distortion on volatility, resiliency, impact |

A-17…A-22 are not candidates for adoption. They exist to report quantitatively how much each common shortcut
changes conclusions.

## 4. Assumption sensitivity (AS register)

| AS | Varied as | Primary outputs |
|---|---|---|
| AS-02 | Collar 100 / 500 / 1,000 bps | Sweep tails (M-OF-11), ST-07 |
| AS-03 | ELO share 0 / calibrated / 2× | M-EX-01 large-tick |
| AS-04 | A-16 | Races |
| AS-05 | A-10 | Reaction |
| AS-06 / AS-07 | Flow-memory scale ×0.5 / ×2; permanent component via the slow kernel ×2 | Strategy impact and IS range |
| AS-08 | A-08 | Long memory, impact |
| AS-09 | A-06 | Hidden |
| AS-10 | Latency profiles (`strategy_testing.md` §5) | Strategy outcomes |
| AS-12 | A-15 | Price fidelity |
| AS-17 | Reserve refresh keeps vs loses priority | Queue position (reserve-heavy names) |
| AS-18 | Post-only reject vs slide | Passive fill rates |
| AS-19 | Warm-up 15 / 30 / 60 min | Early-window statistics |

## 5. Global parameter sensitivity

* **Parameters.** Continuous parameters (intensity scales, branching scale, θ, hidden scale, L-B π_B and α) are
  sampled over their bootstrap ranges (K draws), with an extended range of ±2 SE.
* **Outputs.** Mean spread, 1-min volatility, L1 depth, fill probability (join best, 10 s), single-child impact at
  10 s, and reference-strategy IS.
* **Method.** Sobol first-order and total indices via a Gaussian-process emulator fitted to ≥ 500 simulator runs
  [saltelli2010variance].
* **Result.** The parameters to which conclusions are most sensitive. These get priority for better data or tighter
  estimation.

## 6. Reporting

* **Ablation table:** delta ± CI per family, decision.
* **Tornado plots** for strategy outcomes.
* **Representation-ablation summary.** For example: "using MBP queue models instead of MBO changes passive fill
  probability by X and strategy IS by Y."
* **Updated decision register** (DR-05, DR-07, DR-13, DR-18, DR-21, DR-22 statuses).
