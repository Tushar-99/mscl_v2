# Stage 7, increment 5: market impact of the hybrid simulator, and the re-run on the improved background

Status: work in the main tree, not committed. It builds on increment 4 (a731b68).

## 1. Summary

| Item | What | Result |
|---|---|---|
| Impact estimator fixed | `abm_calib impact` fitted the square-root law only on metaorders with I > 0. It now uses conditional means per log-φ bin with every metaorder kept (`sqrt_law_fit`, §2) | The positive-only fit is biased when noise dominates small metaorders (unit test). Corrected population result for labc: δ 1.01, Y 67, no decay |
| Impact protocol 3 (Experiment 14) | A probe agent runs one TWAP metaorder; a dry twin on the same seed gives the counterfactual (§3) | **The square-root law fails.** labc: δ 0.78, Y 15, 81 % of the peak left after 60 min. Background alone: δ 0.92, Y 13, no decay (0.99) |
| Experiment 13 (32 of 32 tasks) | labc re-fitted on the increment-4 background (m3qdrx) with wide bounds (§4) | Held-out J falls in 5 of 8 against the Experiment 12 labc, e.g. INTC A 3.35 → 2.25, MSFT C 5.22 → 4.22, NVDA A 3.91 → 3.35. Worse on AMD C (6.01 → 6.96), NVDA C (2.41 → 2.98) and INTC C (1.42 → 1.50). Mean over the 8 stock-eras 3.24 → 3.04, median 2.88 → 2.62 |

**Verdict.** The hybrid simulator reproduces the market's state (closed-loop moments) much better than the background
alone. Its price response to a large trader is not realistic:
* Impact grows almost linearly in size instead of as √size.
* Above about 1 % participation it is too large: 4× the square-root curve at φ = 1 % of daily volume.
* It is nearly permanent.

Under `price_formation.md` §5 this is an external diagnostic, reported as a limitation and **not tuned away**. Strategy
results that depend on impact above η ≈ 1 % participation must not be taken from this simulator.

## 2. The estimator (M-LQ-07 on the population of metaorders)

* **Old fit (increment 4 code).** Least squares of log(I/σ) on log φ over metaorders with I > 0. Small metaorders
  are noise-dominated, so keeping only the positive ones reports |noise| as impact. The unit test
  `test_sqrt_law_fit_unbiased_under_noise` shows the bias on synthetic data with known δ and Y.
* **New fit (`sqrt_law_fit`).**
  * Metaorders are grouped into 8 quantile bins of log φ.
  * The mean signed I/σ is taken per bin, with negative impacts kept.
  * log mean = log Y + δ log φ is fitted by weighted least squares, with weights mean / s.e. [toth2011anomalous].
  * The decay ratio is the pooled mean impact 300 s after the end over the pooled mean at the end.
* **Result on the logged executor metaorders of the evaluation runs** (`runs/stage7_inc5/impact_population.json`):

| Config | Metaorders | δ | Y | Decay 300 s |
|---|---|---|---|---|
| lab | 18 193 | 1.03 | 75 | 0.98 |
| labc | 22 326 | 1.01 | 67 | 0.95 |
| labcd | 8 426 | 0.93 | 38 | 0.98 |
| labc on m3qdrx, wide bounds (partial) | 5 270 | 0.82 | 22 | 0.97 |

* **Caveat.** The population estimate has no counterfactual: it conditions on the background's own moves. §3 is the
  clean measurement.

## 3. Experiment 14: paired probes (protocol 3)

* **Probe agent (`mscl_agents::Probe`).**
  * Buys or sells Q shares with IOC children at the opposite best, on a TWAP schedule over 30 min from 10:30.
  * Records the mid every 30 s for 90 min.
  * The **dry** twin submits nothing.
  * Probes are installed after all other agents, so every other stream is unchanged. Test A-5 checks that a run with
    the dry probe equals the run with no probe.
* **Design.**
  * 8 stock-eras × 2 folds, on each fold's held-out days, with the Experiment 12 labc fit and with the background alone.
  * Per day: 8 seeds × (1 dry + 5 φ × 2 sides).
  * φ = Q / V_day ∈ {10⁻⁴, 3·10⁻⁴, 10⁻³, 3·10⁻³, 10⁻²}, with V_day the real day's executed market-order volume over
    09:45–15:45. Over the 30-min horizon the participation is η ≈ 12 φ, so the grid spans η ≈ 0.1–12 % and covers
    M-LQ-07's {1, 5, 10 %}.
  * I(t) = ε (m_live − m_dry) / m_dry(start) / σ_real, with σ_real the real day's volatility.
  * 1 216 pairs per φ and configuration; n65 array 180174.
* **Result** (`runs/stage7_inc5/probe_labc.json`, `probe_m3qdr.json`). Mean I/σ at the end of execution
  (± s.e.); decay = I(end + 60 min) / I(end):

| φ (η) | √φ (Y = 1) | labc I/σ | labc decay | Background I/σ | Background decay |
|---|---|---|---|---|---|
| 10⁻⁴ (0.1 %) | 0.010 | 0.013 ± 0.013 | – | 0.001 ± 0.002 | – |
| 3·10⁻⁴ (0.4 %) | 0.017 | 0.020 ± 0.014 | – | 0.008 ± 0.002 | – |
| 10⁻³ (1.2 %) | 0.032 | 0.063 ± 0.015 | 0.60 | 0.023 ± 0.003 | 0.92 |
| 3·10⁻³ (3.6 %) | 0.055 | 0.171 ± 0.016 | 0.90 | 0.065 ± 0.003 | 0.99 |
| 10⁻² (12 %) | 0.100 | 0.419 ± 0.016 | 0.81 | 0.196 ± 0.005 | 0.99 |
| **Fit** | | **δ 0.78, Y 15** | **0.81** | **δ 0.92, Y 13** | **0.99** |

Literature: δ 0.4–0.7, Y of order 1, decay to ½–⅔ [toth2011anomalous; bacry2015market; zarinelli2015beyond].
(Y here is the intercept at φ = 1; with δ > ½ it is not comparable to a Y fitted with δ fixed at ½.) Decay ratios at
φ ≤ 3·10⁻⁴ are noise.

* **Reading.**
  * **Background alone.** The response is linear and permanent: the purely mechanical channel. Hawkes / Cox flow places
    orders relative to the current quotes, so the book moves with the price. Nothing remembers past prices, and
    nothing pulls the price back.
  * **With agents.** Impact is about twice as large: the market makers widen, skew and withdraw, and the executors'
    flow is excited. Some of it reverts (0.81 after 60 min), so the market makers' inventory management gives a little
    temporary impact. The curve becomes concave only marginally (δ 0.78).
  * **Small trades.** Impact is roughly right up to η ≈ 1 % (within 1–2 s.e. of √φ). The error grows with size.
* **Why it fails, and what would fix it.** The square-root law and its decay are attributed to latent liquidity
  anchored at past prices [toth2011anomalous; donier2015fully]: slow traders whose orders become visible as the price
  approaches them. v2 has no such population. Adding one would not violate R-06: it places only booked orders, with no
  exogenous price. But its parameters are not identified from public LOB data, and §5 forbids tuning to the
  literature without independent data. This is left as a design decision for the user (§6).

## 4. Experiment 13: labc on the increment-4 background, wide bounds

* **Background m3qdrx.** Capped prior with a₀ per stock-era (plain prior on AMD A, NVDA A); refill on one-tick
  era-A stocks.
* **Wide bounds.** Add scale ≥ 0.1, market-order scale ≤ 2.5, participation ≤ 0.6.
* **Held-out J** (`runs/stage7_inc5/heldout_J13.json`; job 180123, all 32 tasks; the earlier
  `heldout_J13_partial.json` lacked NVDA C fold 0):

| Stock-era | Background m3qdr | labc (Exp 12) | Background m3qdrx | labc on m3qdrx (Exp 13) |
|---|---|---|---|---|
| AMD A | 3.38 | 2.31 | 3.09 | **1.84** |
| AMD C | 10.10 | **6.01** | 10.38 | 6.96 |
| MSFT A | 2.59 | 1.31 | 2.20 | **1.25** |
| MSFT C | 4.95 | 5.22 | 5.10 | **4.22** |
| INTC A | 20.86 | 3.35 | 2.56 | **2.25** |
| INTC C | 2.12 | **1.42** | 2.27 | 1.50 |
| NVDA A | 4.04 | 3.91 | 4.04 | **3.35** |
| NVDA C | 6.22 | **2.41** | 6.49 | 2.98 |
| Mean (median) | 6.78 (4.50) | 3.24 (2.88) | 4.52 (3.56) | **3.04 (2.62)** |

* **Reading.**
  * The improved background helps where it changed the background: one-tick era A.
  * With wide bounds the agents also fix part of MSFT C and NVDA A, the two failures of increment 4. NVDA A's
    volatility deficit improves from −4.1 to −2.1 sd.
  * Era C of AMD is still the worst stock-era: its volatility is −4.5 sd. The NVDA A spread stays 0.9 sd narrow.
  * NVDA C on all 8 days is worse than Experiment 12 (2.98 vs 2.41). The mean errors are the same or better
    (volatility −0.84 → −0.11 sd; squared bias 0.93 vs 0.94 of J). The loss is in the day-to-day scatter (1.48 →
    2.04 of J): some held-out days are fitted much worse.
  * Experiment 13 is better on average but not uniformly: 5 wins, 3 losses. Losses are on era C, where the
    increment-4 background changed nothing (no refill on two-tick stocks) and the wide bounds only add freedom.

## 5. Tests

* **Rust.** Workspace: 99 passed, 2 ignored; clippy clean. New test A-5 `a05_impact_probe_pairing` checks:
  * the dry probe changes nothing;
  * the live probe completes on schedule;
  * the paired runs share the state at the start;
  * mean signed impact > 0 for buys and sells.
* **Python.** 46 passed. New test `test_sqrt_law_fit_unbiased_under_noise`: δ and Y are recovered within 0.05 and
  20 %, the decay ratio within 0.05, and the positive-only fit is shown to be biased.

## 6. Next (decisions for the user)

1. **Latent liquidity layer (L-D)?**
   * A population of slow limit orders anchored at past prices: revealed as the price approaches, cancelled as it
     moves away [donier2015fully].
   * It is the standard mechanism behind square-root impact and its decay. It is compatible with R-06 and DR-08.
   * Its parameters are not identified from public LOB data, so adopting it means tuning to the literature, which
     `price_formation.md` §5 currently forbids. Either keep the limitation, or relax §5 for this layer and validate
     it out of sample, e.g. on the CHI-X broker-ID metaorders (EV-10).
2. **Adopt the Experiment 13 configuration?** Final: it wins 5 of 8 stock-eras (all four of era A, plus MSFT C) and
   loses AMD C, NVDA C and INTC C; mean J 3.24 → 3.04. Options: adopt it everywhere; adopt it for era A only and keep
   the Experiment 12 fit for era C; or keep Experiment 12.
3. Carried over from increment 4: a joint per-level model of joiners, cancels and hits, and the excess of
   cancel-opened gaps on one-tick stocks.

## 7. Reproduce

```bash
cargo build --release --target x86_64-unknown-linux-musl -p mscl-tools --bin flow-sim   # → n65 bin/flow-sim-probe
sbatch --array=0-31%16 --export=ALL,TASKS=runs/stage7_inc5/probe_tasks.txt scripts/cluster/n65_probe.sh
P="python -m mscl_v2.exp.abm_calib"
PYTHONPATH=python $P probe-summary runs/stage7_inc5/probe_labc.json data/flow/abm/*_labc/probe/probes.json
PYTHONPATH=python $P probe-summary runs/stage7_inc5/probe_m3qdr.json data/flow/abm/*_m3qdr/probe/probes.json
PYTHONPATH=python $P impact runs/stage7_inc5/impact_population.json --configs lab labc labcd labc_m3qdrx_wide
python runs/stage7_inc4/heldout_J.py runs/stage7_inc5/heldout_J13.json m3qdr labc m3qdr_m3qdrx_wide labc_m3qdrx_wide
```
