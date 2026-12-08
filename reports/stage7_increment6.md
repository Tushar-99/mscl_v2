# Stage 7, increment 6 (diagnostic): why simulated best levels are created and destroyed wrongly

Status: work in the main tree, not committed. It builds on increment 5 (4b081cb). Diagnostic only: no model change.

## 1. Question

Simulated one-tick stocks have 2–8× too many cancels of the last order at the best, and those orders are too young
(increment 4 §8, item 4). There were two candidate causes:
* a cancellation hazard that ignores being alone at the level;
* the dynamics of new levels (increment 4 §8, item 3).

## 2. Tools

* **Observer.** `Exposure.pop_best_lone`: the part of `pop_best_age` during which the order is the only visible
  order at its level. Same index; `serde(default)`, so older summaries still load. The M1 test checks that it is
  part of the at-best exposure cell by cell and occurs.
* **Estimator.**
  * `calib.m1.lone_stats(u)`: cancels and exposure at the best, lone and all, by class × age × z.
  * `calib.m1.lone_oe(stats, params)`: observed / expected under the fitted h_B(age | class) · r(z), and the ratio
    lone ÷ others, which cancels misfit common to both groups.
* **Level life.** `runs/stage7_inc6/level_life.py`: life, ending (by a better price or by depletion) and joins of
  every new best level.

## 3. Results (EV-22, `analysis/empirical_evidence.md`)

* **The estimator is exact on simulated data.** The lone O/E ratio is 0.99–1.02 (the generator has no lone effect).
* **On real data the fitted hazard does not under-predict lone cancels.** O/E ratio lone ÷ others: INTC 1.26–1.48,
  AMD 0.85–0.94. A lone covariate would at most add a modest correction (faster cancels of old lone INTC orders,
  ratio 2.5–3 at ages ≥ 1 s).
* **The excess is the creators of new levels cancelled before anyone joins.** This ends 55–56 % of simulated new
  levels against 5–10 % of real ones, at a median 3–5 ms.
* **The burst (EV-20) has the right first-millisecond intensity, but too much over a level's life.** Real levels
  collect a median 28 (INTC) / 14 (AMD) orders; with the burst, 133 / 55. Levels then live 4–12× too long, and only
  25–27 % as many form.
* **Scaled by β (0.03, 0.1, 0.3), the burst can match the joins but not the life:**
  * the tail stays too long;
  * levels are too few;
  * improvements end too few levels.

  The table is in `runs/stage7_inc6/level_life.txt`.

## 4. Next (proposed model change, M4)

A **level-age covariate** in both the add intensity at the same-side best and the cancellation hazard at the best:
* μ_ADD,best(x, a) = μ(x) · g(a), and h_B(age | class) · r(z) · k(a), with a the age of the best level, in bins from
  0 to about 10 s;
* g and k are estimated from real data like r(z): event counts and order-seconds by level-age bin, giving
  exposure-weighted multipliers. They are identified from public data;
* the EV-20 burst is replaced by g(a), which carries both the early excess and the later decline;
* adoption by the closed-loop moments plus the level-life statistics of §3 (life quantiles, ending shares, joins,
  never-joined share).

Work needed:
* an observer exposure by level age (add-at-best opportunities and best-order exposure);
* the estimator (multipliers with a capped prior);
* the generator (level-age state per side);
* recovery and closed-loop tests.

## 5. Tests

* **Rust.** 99 passed, 2 ignored; clippy clean.
* **Python.** 46 passed.

## 6. Reproduce

```bash
W=/var/tmp/s24124/store/lone
target/release/flow-extract data/nasdaq/itch/2019-12-30 INTC $W/real > $W/real/INTC.line.json      # also AMD
target/release/flow-sim data/nasdaq/itch/2019-12-30 INTC --model m3 --params data/flow/params/m3qdrc1r/INTC/loo_2019-12-30.json \
  --from 09:45 --to 15:45 --seed 3 --out $W/simr_INTC                                                 # also m3qdrc1rb → simrb_, burst × β → simbβ_
PYTHONPATH=python python runs/stage7_inc6/level_life.py INTC AMD > runs/stage7_inc6/level_life.txt
PYTHONPATH=python python runs/stage7_inc6/lone_oe.py data/flow/params/m3qdrc1/INTC/loo_2019-12-30.json $W/sim_INTC $W/real/INTC
```
