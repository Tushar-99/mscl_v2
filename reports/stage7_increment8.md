# Stage 7, increment 8: M5 state-modulated excitation (built, recovered; partial in closed loop, not adopted)

Status: work in the main tree, not committed. It builds on increment 7 (e437e92).

## 1. Summary

| Item | What | Result |
|---|---|---|
| Model | Child intensity λ_c = μ_c(x) s_c(τ) + ρ_c(x) Σ α φ: the excitation takes a state profile ρ_c over the state cells (exposure-weighted mean 1) | Motivated by increment 7: real market orders hit thin queues; the state-blind excitation children are 65 % of events |
| Estimator | `hawkes.em(modulate=True)`: the E-step also returns the excitation-attributed children per cell; `_kernel_by_cell` gives the excitation exposure I_pm(x). M-step α = num / Σ_x ρ I, ρ = (exc + κρ) / (K + κ), κ = 5, then normalised. `arrival_ll` uses ρ when present | **PH-2**: an exogenous two-cell state, ρ ratios 4 and 9: ratios and α recovered; the likelihood beats plain EM; ρ ≡ 1 reproduces the plain E-step bit for bit |
| Generator | `Hawkes.rho` [child][cell] (optional). Exact thinning: children drawn with α · max ρ, kept with probability ρ(x)/max ρ when they fire, from their own random block | Byte-identical without ρ. **M1-15**: ρ ≡ 1 equals the plain run; validation; fired + thinned = spawned; deterministic |
| Real data, INTC and AMD on 30 Dec 2019 (in-sample) | Refit from the leave-one-day-out m3qdrc1r excitation, plainly and with ρ | INTC log-likelihood +9 928 for 75 × 4 extra parameters. Unconstrained, the fitted ρ makes some states locally supercritical (branching radius 1.26 INTC, 1.47 AMD): **AMD explodes in simulation** |
| Stabilised variants | (a) cap: ρ scaled so each cell's branching radius ≤ 0.9; (b) the cap with ρ on market-order children only | (b) is the best: market orders hit thin queues again on INTC; partly on AMD. Levels cancelled away and best-price changes still too many. **Not adopted** (§3) |

## 2. Why the unconstrained fit explodes

The real data have states with locally supercritical excitation: for example, thin bid with thick ask, where sell
orders excite sell orders. In real markets these states end within milliseconds: a depleted level is replaced by a
thicker one. In simulation the next level can be thin again and the cascade continues. A per-cell radius cap
(0.9) is a stability constraint, not an estimate. It changed 17 (INTC) and 8 (AMD) of 75 cells for all children,
and 4 and 8 for market-order children only.

## 3. Closed loop (`runs/stage7_inc8/diagnostics.txt`, 30 Dec 2019, seed 3)

| | Market orders | Opposite queue at arrival (median) | Market orders that clear the level | Best changes | Ended by trade / cancel |
|---|---|---|---|---|---|
| INTC real | 7 207 | 660 | 31 % | 6 018 | 37 % / 13 % |
| INTC plain refit | 7 800 | 1 400 | 11 % | 5 707 | 15 % / 35 % |
| INTC M5, unconstrained | 11 555 | 636 | 20 % | 9 492 | 25 % / 25 % |
| INTC M5, cap 0.9 | 8 415 | 600 | 22 % | 10 706 | 17 % / 33 % |
| INTC M5, cap 0.9, market orders only | **7 147** | **700** | 19 % | 9 026 | 15 % / 35 % |
| AMD real | 15 742 | 500 | 37 % | 17 552 | 33 % / 17 % |
| AMD plain refit | 17 639 | 2 969 | 8 % | 10 361 | 14 % / 36 % |
| AMD M5, unconstrained | runaway | | | | |
| AMD M5, cap 0.9 | 34 330 | 3 950 | 11 % | 23 154 | 16 % / 34 % |
| AMD M5, cap 0.9, market orders only | 19 584 | 2 000 | 15 % | 23 479 | 13 % / 37 % |

* **What M5 fixes.** Market orders aim at thin queues. On INTC the opposite queue at arrival is now real (700 vs 660)
  at the real market-order count, and the clear share doubles (11 → 19 %). On AMD it moves a third of the way.
* **What it does not fix.** Levels still end by cancellation two to three times too often. Best-price changes become
  34–50 % too many: the faster depletion of thin levels is followed by more re-formation.
* **Verdict.** M5 removes one of the two causes found in increment 7, but not the larger one, cancellation-driven
  level death. An in-sample gain on one day does not justify the 4–6 h cluster refit of all stock-eras. M5 stays in the
  code, off by default, with its tests. Before any further fit, the constraint belongs in the EM (a projected M-step),
  not after it.

## 4. Next

1. **Cancellation-driven level death** is the largest remaining level-dynamics error. Real levels lose their last
   orders to trades. Simulated levels lose them to cancels of small residual queues: median 100 shares in both,
   but 2–3× as often. The next diagnostic is the cancel hazard of the *last* orders of a level conditioned on the
   opposite side's state. Real traders may cancel the last orders less when a trade is about to take them.
2. **If M5 is pursued:** a projected M-step with the radius constraint, ρ on market orders only, a coarser state
   (opposite-queue bin × spread); then the leave-one-day-out cluster fit and the closed-loop J (4–6 h on n65).

## 5. Tests

* **Rust.** 101 passed, 2 ignored (new: M1-15); clippy clean.
* **Python.** 47 passed (new: PH-2).

## 6. Reproduce

```bash
PYTHONPATH=python python runs/stage7_inc8/m5_local.py INTC AMD           # plain and M5 refits + simulations
PYTHONPATH=python python runs/stage7_inc8/m5_cap.py INTC,AMD 0.9         # cap, all children
PYTHONPATH=python python runs/stage7_inc8/m5_cap.py INTC,AMD 0.9 mkt     # cap, market-order children only
PYTHONPATH=python python runs/stage7_inc7/level_death.py INTC simplain,simm5,simm5c90,simm5c90m
PYTHONPATH=python python runs/stage7_inc7/mkt_vs_queue.py AMD simplain,simm5c90,simm5c90m
```
