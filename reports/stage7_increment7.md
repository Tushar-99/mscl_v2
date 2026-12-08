# Stage 7, increment 7: M4 level-age multipliers (tested, rejected)

Status: work in the main tree, not committed. It builds on increment 6 (56598de).

## 1. Summary

| Item | What | Result |
|---|---|---|
| Observer | `Exposure.la_secs` / `la_osecs`: seconds and visible-order-seconds at each side's best by level-age bin (`observe::LA_EDGES_NS`, 8 bins from < 1 ms to ≥ 10 s) | Measured identically on real and simulated streams |
| Estimator | `calib.m1.la_stats` (joins and cancels at the best by level age, from rows) and `la_ratio` (real ÷ simulated rates, one indirect-inference step) | Real levels: about 4× the joins and per-order cancels below 10 ms, 0.3–0.5× after 10 s (EV-23) |
| Generator | `M1Params.level_age` (`LevelAge { join, cancel }`, optional). A join multiplier g(a) on the ADD offset-0 mass, with the ADD rate rescaled by 1 + p₀(g − 1); a cancel multiplier k(a) on the at-best planned hazard; wakes at level-age bin edges | Draw-neutral when absent: a run without it is byte-identical to the previous build. M1-14 checks g and k |
| Closed loop, INTC and AMD on 30 Dec 2019 | Variant 1: g, k on all bins. Variant 2: g, k on ages ≥ 10 ms with damped steps, plus the burst scaled β = 0.1 / 0.3 | **Rejected.** Variant 1 kills levels within ms. Variant 2 matches the rates by level age but leaves 7–15 % (INTC) and 34 % (AMD) of the real number of levels, with too long lives |

**Verdict.** Level age is the wrong conditioning variable for the remaining level-dynamics error. M4 stays in the
code (off by default), like EV-20 and EV-21, with its tests. The background for the hybrid simulator is unchanged:
M3qdr + capped prior + refill (m3qdrx).

## 2. Results (`runs/stage7_inc7/m4_iterate.py`; real levels: INTC 3 009, median life 1.67 s; AMD 8 793, 0.49 s)

| Variant | INTC levels | INTC median life | AMD levels | AMD median life |
|---|---|---|---|---|
| m3qdrc1r (refill) | 2 363 | 0.44 s | 6 738 | 0.09 s |
| + burst × β | 1 606 | 2.9 s | 3 844 | 1.16 s |
| + M4 on all bins, 3 steps | 1 363 | 4.7 ms | 5 677 | 1.2 ms |
| + burst × β + M4 on ages ≥ 10 ms, 5 damped steps | 442 | 7.7 s | 3 018 | 0.68 s |

The fitted multipliers (variant 2, bid side): g ≈ 1.0 at 10–100 ms falling to 0.4–0.5 after 10 s; k between 1.2–1.5
at 10–100 ms and 0.5–0.7 after 10 s.

## 3. What this rules out, and where the error is

* **Ruled out.** A cancellation covariate for lone orders (increment 6), the joiner burst alone (increment 4), and
  join and cancel rates by level age (this increment).
* **How levels end** (`runs/stage7_inc7/level_death.py` → `level_death.txt`). Every change of a side's best price:

| | Better price | Depleted by a market order | Depleted by a cancel |
|---|---|---|---|
| INTC real | 50 % | **37 %** | 13 % |
| INTC sim (m3qdrc1r) | 50 % | 16 % | **34 %** |
| AMD real | 50 % | **33 %** | 17 % |
| AMD sim | 50 % | 15 % | **36 %** |

* **Why trades clear too few levels** (`mkt_vs_queue.txt`, `queue_occupation.txt`). Market orders are about as many
  (INTC 7 207 real vs 7 833 sim) and as large (median 100 shares executed). They clear the level 31–37 % of the time
  in real data against 10–11 % in simulation, for two reasons:
  1. **Real market orders hit thin queues.** The opposite queue at arrival has median 660 (INTC) and 500 (AMD)
     shares against 1 500 and 2 136 in simulation. In the thinnest queue bin the real buy rate is 0.46 /s (INTC) and
     1.31 /s (AMD), against 0.30 and 0.61 simulated, and lower than simulated in the middle bins: the simulated
     response to the queue is too flat.
  2. **Simulated queues are thicker overall**: median ask L1 1 701 vs 1 322 (INTC) and 2 422 vs 1 240 (AMD).
     This follows from (1): fewer depletions by trades.
* **A likely structural cause.** The excitation children are 65 % of generated events (INTC: 293 410 of 451 907),
  and their intensity ignores the book state. Only the baseline μ(x) is queue-reactive. Real follow-up orders chase
  thin queues.

## 4. Next (proposed)

**State-modulated excitation (M5).** The children's intensity would take the same state dependence as the
baseline, λ_e(t) = ρ_e(x_t) · (μ̃_e + Σ φ_e(t − t_i)), with ρ_e the exposure-weighted state profile (mean 1).
* Estimable by the existing EM, with ρ in the M-step.
* Checked by recovery on synthetic data and by the closed-loop statistics of this report: the depletion shares,
  the opposite queue at market-order arrival, and the clear share.

## 5. Tests

* **M1-14 `m1_14_level_age`.**
  * Validation: needs `cancel.best`; one multiplier per bin.
  * g = 4 raises joins at the best from 2.39 to 5.96 per second; the feedback through the state keeps it below 4×.
  * With an age-flat hazard, k = 3 raises cancels per order-second at the best from 0.297 to 0.933.
  * Determinism.
* **Workspace.** Rust 100 passed, 2 ignored; clippy clean. Python 46 passed.

## 6. Reproduce

```bash
W=/var/tmp/s24124/store/lone   # real flow tables and simulations of 30 Dec 2019 (see stage7_increment6.md §6)
PYTHONPATH=python python runs/stage7_inc7/m4_iterate.py INTC AMD
PYTHONPATH=python python runs/stage7_inc7/level_death.py INTC AMD > runs/stage7_inc7/level_death.txt
PYTHONPATH=python python runs/stage7_inc7/mkt_vs_queue.py INTC AMD > runs/stage7_inc7/mkt_vs_queue.txt
```
