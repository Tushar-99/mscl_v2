# Stage 7, increment 9: thin levels die by trades, not cancels; M6 hit-queue market orders (built, not adopted)

Status: work in the main tree, not committed. It builds on increment 8 (fd57bfb).

## 1. Summary

| Item | What | Result |
|---|---|---|
| Diagnostic (EV-25) | Death of thin best levels (own queue ≤ 500 shares), by cancel and by trade, per second of exposure, by own × opposite queue; market-order hit rate by the size of the queue hit (§2) | Increment 8's lead is wrong: **the cancel hazard of thin levels is about right** (same order, within ~2× either way). **Trades are missing.** Real market orders hit queues ≤ 100 shares about 3/s and queues of 1–2k about 0.1/s, a 20–40× range. The simulated rate is nearly flat (0.3–0.5/s throughout) |
| Model M6 | The whole market-order intensity (baseline and excitation) is multiplied by f_c(b), with b the bin of the queue it would hit: < 100, 100–200, 200–500, 500–1k, 1–2k, 2–5k, ≥ 5k shares (§3) | It resolves what the state cells cannot: their lowest queue bin is 0–754 shares on INTC |
| Estimator | `hawkes.em(qmod=True)`. f cancels in the branching responsibilities, so the E-step is unchanged. The M-step weights the exposures by f, and f = (N + κ)/(Λ + κ), κ = 5 | **PH-3:** f ratios and α recovered; beats plain EM; `arrival_ll` equals the fit's likelihood |
| Generator | `M1Params.mkt_queue` (optional). Baseline multiplied in the current state; excited market orders drawn at max f and thinned by f / max f when they fire | **M1-16:** f ≡ 1 equals the plain run; validation; f = 4 below 200 shares gives a 4.3× relative rate; deterministic |
| In sample, INTC and AMD, 30 Dec 2019 | Refit from the leave-one-day-out m3qdrc1r fit; three seeds per variant | Log-likelihood +1 467 (INTC) and +2 795 (AMD) for 14 multipliers. Hit rates on thin queues and trade-ended levels move about halfway to real. **The closed-loop moments get worse:** J 0.89 → 0.96 (INTC) and 1.02 → 1.29 (AMD), through the trade-sign autocorrelation. **Not adopted** (§4) |
| Experiment 13, final | NVDA C fold 0 finished (job 180123, 32 of 32) | NVDA C 2.98 against 2.41 for Experiment 12. Experiment 13 wins 5 of 8 stock-eras (all of era A, plus MSFT C) and loses 3 of era C; mean held-out J 3.24 → 3.04. `reports/stage7_increment5.md` updated |

## 2. How thin levels die (`runs/stage7_inc9/thin_level_rates.txt`, `thin_level_hits.txt`)

Real day vs the plain refit of increment 8 (`simplain`), 30 Dec 2019, 09:45–15:45. A level dies when the side's best
price moves away. The state between two rows is the state before the second row, so time weights are exact.

* **Deaths of thin levels (own queue ≤ 500 shares).**

| | Thin-level seconds | Cancel deaths | Trade deaths |
|---|---|---|---|
| INTC real | 3 144 | 782 | 1 697 |
| INTC plain | 4 626 | 1 953 | 614 |
| AMD real | 6 549 | 2 908 | 4 396 |
| AMD plain | 4 156 | 3 490 | 841 |

* **Cancel deaths per second of exposure** are comparable cell by cell. For example, own 200–500 against an opposite
  queue of 500–2 000: INTC 0.056 real vs 0.058; AMD 0.081 vs 0.140. Own ≤ 100: INTC 2.1 vs 1.4.
  * The excess cancel deaths in the simulation come mostly from **more time spent thin** (INTC), or from rates up to
    about 2× (AMD).
  * Increment 8 guessed that real traders hold back their last orders when a trade is coming. That is not needed.
* **Trade deaths per second** are 3–11× too low. Own ≤ 100 against a thick opposite queue (> 2 000): INTC 4.1/s real
  vs 0.37; AMD 5.1 vs 0.49.
* **Why: the market-order hit rate by the size of the queue hit (per second in that state).**

| Queue hit (shares) | < 100 | 100–200 | 200–500 | 500–1k | 1–2k | 2–5k | ≥ 5k |
|---|---|---|---|---|---|---|---|
| INTC real | 2.91 | 1.42 | 0.60 | 0.19 | 0.07 | 0.11 | 0.10 |
| INTC plain | 0.33 | 0.33 | 0.35 | 0.21 | 0.13 | 0.16 | 0.65 |
| AMD real | 3.31 | 1.53 | 0.79 | 0.36 | 0.15 | 0.15 | 0.43 |
| AMD plain | 0.49 | 0.47 | 0.46 | 0.38 | 0.32 | 0.39 | 0.52 |

  * Given a hit, the chance of clearing the level is right on thin queues: < 100 shares, 0.85 real vs 0.80 plain on
    INTC.
  * It is too low at 200–500 shares (0.40 vs 0.24): real orders there are larger relative to the queue (median
    size/queue 0.71 vs 0.37). That is a second, smaller error.
  * The market-order count is right (INTC 7 207 vs 7 800). They arrive in the wrong states.
* **Why M3qdr cannot see it.**
  * Its baseline depends on the state cell, whose lowest queue bin is 0–754 shares on INTC. Within that bin the real
    rate varies 15×.
  * The excitation (65 % of events) does not depend on the state at all.
  * M5 (increment 8) modulated the excitation by the same coarse cells. It fixed the median queue at arrival on INTC,
    but not the rate at < 100 shares (0.55/s vs 2.91 real).

## 3. M6: market-order intensity by the queue hit

* **Model.** λ_c(t) = f_c(b_t) [μ_c(x_t) s_c(τ) + Σ α φ], c ∈ {buy, sell}. b_t is the bin of the displayed queue at
  the opposite best (`hawkes.MQ_EDGES` = 100, 200, 500, 1 000, 2 000, 5 000 shares). f ≡ 1 when that side is empty.
  ADD intensities are unchanged.
* **Estimator** (`calib/hawkes.py`).
  * `events(u, bins, mq=True)` adds the per-row bins and the tables: occupation Tq[side, cell, bin, season] on the
    convention of `m1._occupation` (checked to add up to T); excitation exposure by bin Iq (`_kernel_by_cell` on the
    bins); and market-order counts by bin.
  * Because f multiplies the whole intensity, it cancels in the branching responsibilities, and the E-step is the
    plain one.
  * M-step:
    * the IPF of μ and s on Σ_b f T;
    * α = num / Σ_b f I;
    * then f = (N_b + κ) / (Λ_b + κ), κ = `MQ_PRIOR` = 5 pseudo-orders toward 1, normalised to Σ f Λ = Σ Λ;
    * SQUAREM carries f.
  * `arrival_ll` and `add_to_params` (block `mkt_queue`) handle M6. `modulate` (M5) and `qmod` are exclusive.
* **Generator** (`crates/mscl-flow/src/m1.rs`).
  * `MktQueue { edges, mult: [buy, sell] }` with validation (ascending positive edges, one positive multiplier per bin).
  * `total()` multiplies the market-order baseline by f in the current state.
  * Excited market orders are drawn at α · max ρ · max f and kept with probability ρ f / (max ρ max f) when they fire.
    The draw comes from the existing thinning block, so a run without `mkt_queue` is unchanged.

## 4. In sample (INTC and AMD, 30 Dec 2019; `runs/stage7_inc9/`)

* **Fit** (`m6_local_fit.txt`): log-likelihood +1 467 on INTC and +2 795 on AMD over the plain refit, for 14
  multipliers (12 free).

| f (queue hit) | < 100 | 100–200 | 200–500 | 500–1k | 1–2k | 2–5k | ≥ 5k |
|---|---|---|---|---|---|---|---|
| INTC buy | 3.04 | 3.02 | 1.98 | 0.73 | 0.57 | 1.06 | 0.54 |
| INTC sell | 5.11 | 4.07 | 2.65 | 1.23 | 0.48 | 0.48 | 0.53 |
| AMD buy | 3.61 | 3.34 | 1.73 | 0.90 | 0.41 | 0.53 | 1.04 |
| AMD sell | 4.14 | 2.85 | 1.78 | 1.04 | 0.57 | 0.47 | 0.97 |

* **Level dynamics** (seed 3; `diagnostics.txt`).

| | Market orders | Queue at arrival (median) | Hit rate < 100 sh (1/s) | Orders that clear | Best changes | Ended by trade / cancel |
|---|---|---|---|---|---|---|
| INTC real | 7 207 | 660 | 2.91 | 31 % | 6 018 | 37 % / 13 % |
| INTC plain | 7 800 | 1 400 | 0.33 | 11 % | 5 707 | 15 % / 35 % |
| INTC M6 | 7 229 | 1 000 | 1.20 | 18 % | 5 678 | 23 % / 27 % |
| AMD real | 15 742 | 500 | 3.31 | 37 % | 17 552 | 33 % / 17 % |
| AMD plain | 17 639 | 2 969 | 0.49 | 8 % | 10 361 | 14 % / 36 % |
| AMD M6 | 13 456 | 2 360 | 1.54 | 15 % | 11 314 | 18 % / 32 % |

* **The 13 closed-loop moments** (`m6_moments.txt`; z in units of the real across-day sd over the 16 era-A days,
  J = mean z², background only, 3 seeds).

| | J (3 seeds) | Mean J | Sign C(1) z | Sign C(10) z | Volatility z |
|---|---|---|---|---|---|
| INTC plain | 0.77, 0.79, 1.12 | 0.89 | −0.13 | +0.50 | −2.92 |
| INTC M6 | 0.80, 1.16, 0.91 | 0.96 | −0.91 | −0.69 | −3.04 |
| AMD plain | 1.09, 0.96, 1.02 | 1.02 | −1.04 | +0.56 | −3.19 |
| AMD M6 | 1.38, 1.28, 1.22 | 1.29 | −2.16 | +0.27 | −3.23 |

* **Reading.**
  * M6 fits the real arrival times much better. In closed loop it moves the thin-level statistics about halfway to
    real, but it makes the lag-1 trade-sign autocorrelation worse on both stocks and leaves the volatility deficit untouched.
  * The fit shows why. With f, part of the same-side clustering of market orders is attributed to the queue state
    instead of to self-excitation: same-side market-order children per market order fall from 0.44 to 0.36 (INTC) and
    0.41 to 0.32 (AMD), while opposite-side children rise.
  * **Interpretation (not tested directly):** on the real path, thin queues are mostly made by trades of the same side,
    so "thin queue" and "a trade just happened here" coincide. In the simulation, more thin queues are made by
    cancels (INTC 1 457 cancel deaths vs 782 real). The multiplier then fires on thin queues that no trade made, on
    either side, and sign clustering weakens.
* **Verdict.** Not adopted. M6 stays in the code, off by default, with its tests. Like M5, it shows that a better
  likelihood on the real path is not a better closed loop when the covariate is itself produced by the flow.

## 5. What increments 6–9 established, and next

* **Four refinements of level dynamics, none adopted.**
  * EV-22: lone-order hazard (no error).
  * M4: level-age multipliers (rejected).
  * M5: state-modulated excitation (partial, not adopted).
  * M6: hit-queue market orders (worse closed loop).
* **Remaining level-dynamics errors.**
  * Real thin levels die by trades; simulated ones die by cancels.
  * Best-price changes are too few on AMD.
  * These are second order for the closed-loop moments. The largest background error, volatility (−3 sd), is
    removed by the agents on most stock-eras (Experiment 13: within ±1 sd on 5 of 8).
* **Recommendation.** Stop refining the background here and close Stage 7. The open items:
  1. **User decision:** adopt the Experiment 13 configuration everywhere, for era A only, or keep Experiment 12
     (`reports/stage7_increment5.md` §6).
  2. **User decision:** the latent-liquidity layer L-D for impact, or keep impact as a stated limitation.
  3. **G7 closing increment:**
     * EXP-2a recovery in full for the selected background (20 datasets × 2 regimes with bootstrap; the M3qdr
       recovery ran 20 sets locally);
     * the final development screen of the selected hybrid on the Tier A metrics;
     * the model-selection write-up;
     * the G7 verdict.

## 6. Tests

* **Rust.** Workspace: 102 passed, 2 ignored (new: M1-16 `m1_16_hit_queue_market_orders`); clippy clean.
* **Python.** 48 passed (new: PH-3 `test_ph3_hit_queue_market_orders_recovered`).

## 7. Reproduce

```bash
cargo build --release --workspace
export PYTHONPATH=python; P=.venv/bin/python; W=/var/tmp/s24124/store/lone
$P runs/stage7_inc9/thin_level_rates.py INTC,AMD simplain       # §2 deaths of thin levels
$P runs/stage7_inc9/thin_level_hits.py INTC,AMD simplain,simm6  # §2 / §4 hit rates by queue hit
$P runs/stage7_inc9/m6_local.py INTC AMD                        # M6 refit + simulation (seed 3)
for S in INTC AMD; do for c in plain m6; do for sd in 4 5; do
  target/release/flow-sim data/nasdaq/itch/2019-12-30 $S --model m3 --params $W/${c}_$S.json \
    --from 09:45 --to 15:45 --seed $sd --out $W/sim${c}s${sd}_$S; done; done; done
$P runs/stage7_inc7/level_death.py INTC,AMD simplain,simm6
$P runs/stage7_inc7/mkt_vs_queue.py INTC,AMD simplain,simm6
$P runs/stage7_inc9/m6_moments.py INTC,AMD simplain,simplains4,simplains5,simm6,simm6s4,simm6s5
```

W holds the real extractions and the simulations (not in the repository).
`real_sd_eraA.json` was computed on n65 from the 16 era-A days with `abm_calib.real_moments`.
