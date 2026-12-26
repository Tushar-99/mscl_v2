# Does the simulator rank execution tactics like the real market? Protocol

Status: written 22 Dec 2026. Frozen before the confirmation runs; the SHA-256 of this file and of the code it names
is in `runs/rank/FROZEN.sha256`. Anything added after the freeze goes to `runs/rank/NOTES_AFTER_FREEZE.md` with its
time. The development history that led to this design is in §8.

## 1. Question and claim

A simulator is useful for designing execution algorithms only if a tactic that looks better in it is better in the
real market. Whether that can be checked on public data depends on the order size:

* **One child order of one round lot (Part A, the test).** The order can be replayed through the real order stream
  with exact queue position (`scenario.replay`, M2), and the market's reaction to one lot is negligible next to the
  cost differences between tactics. This is the accepted reference for small orders (EXP-5) and the layer of an
  execution algorithm that decides *how* each child order is placed.
* **A parent order spread over 30 minutes (Part B, development only, descriptive).** At 1 % of the window's volume
  the square-root law puts the market's reaction at 0.5–1.8 bp, the same size as the cost differences between
  schedules; the replay has no reaction and the simulator's own reaction is too strong (paper), so neither is a
  reference. No ranking claim is made at this level; §8 reports what the development data show.

Part A asks, on stocks never used to build the simulator:

1. Does the simulator order a fixed set of placement tactics the way the real replay does?
2. Does it get the cost differences between tactics right?
3. Is the tactic it picks nearly as good, in reality, as the best one?
4. Is it better at all three than Poisson, queue-reactive and Hawkes queue-reactive simulators fitted the same way?
5. (secondary) Is it as informative as real data from other days of the same stock, and does it rank right in each
   spread state?

Claim allowed if the rule of §6 is met: *for the placement of small child orders the simulator ranks execution
tactics like the real market, better than the Poisson, queue-reactive and Hawkes queue-reactive simulators.*

## 2. Data

* **Development**: AMD, INTC, MSFT, NVDA, eras 2019–21 (A) and 2025–26 (C), the 19 full days (11 + 8; the half day 28
  Nov 2025 excluded): 76 stock-days.
* **Confirmation**: the 24 stocks sealed for the paper (ADI, AMAT, AMGN, CSX, EBAY, EXC, FAST, GILD, IDXX, INTU,
  ISRG, KLAC, LRCX, MAR, MCHP, MDLZ, MNST, ORLY, PAYX, REGN, ROST, TXN, VRTX, XEL), both eras, the same 19 days: 456
  stock-days. BKNG (real spread often above 200 ticks; the paper's stability failure) is run and reported apart.
  These stocks were read for the paper's sealed test and the live twin's sealed test (book statistics, single passive
  orders that never cancel, one TWAP's crossing cost); no placement tactic has been run on them.
* **Models**: the frozen leave-one-day-out fits of each test day (the day is never in its own fit): ours (`m3qdrktv`,
  the paper's model), Hawkes queue-reactive (`m3qr`), queue-reactive (`m1`), Poisson (`m0`).

## 3. Tactics (fixed; `python/mscl_v2/rank/place.py`)

One child order of 100 shares, buy and sell both run. `cross` (marketable at once); `join_10`, `join_30`, `join_120`
(rest at the same-side best, repriced when it moves, cross at 10 / 30 / 120 s); `static_30`, `static_120` (rest at
the best at entry, never repriced); `behind_30`, `behind_120` (one tick behind the best, repriced); `improve_30` (one
tick inside the spread when it is at least two ticks); `imb_30` (as `join_30`, crossing at once when the L1 imbalance
points against the order, |signed imbalance| > 0.5). At its deadline every tactic cancels and crosses what is left.
L1 data, latency profile `colo_typical`, no fees (the engine's fee schedule is empty).

## 4. Runs (`python -m mscl_v2.rank.place`, `scripts/rank/place_job.sh`)

* 104 entry times per stock-day (8 in each of 13 equal time-of-day strata of [09:45, 15:43)), uniform, from a
  generator seeded by stock and day; the same entries in every arm.
* Arms: `real` (replay with injection, seed 1); `ours`, `hqr`, `qr`, `pois` warm-started from the real book at the
  entry, seeds 1–4, run key (seed, entry), shared by every tactic and both sides (common random numbers). One warm
  pass per arm and stock-day, forked at each entry (`Simulation.warm_advance` / `fork_start`; a copy equals a fresh
  run, `python/tests/test_fork.py`).
* The strategy's market orders draw no market-order children in the self-exciting arms (`agent_mkt_no_mkt_kids`, the
  live twin's setting: the model's market-order self-excitation stands for other traders splitting their orders, and
  a strategy schedules its own continuation). Chosen during development (§8); for one lot the effect is small.
* Cost: implementation shortfall in bp of the arrival mid, executed part plus the opportunity cost of what is left
  at the deadline mid.

## 5. Metrics (`python -m mscl_v2.rank.analyze RUN_DIR OUT --part A`)

Entry cost c[e, a, s] = mean over seeds of (IS_buy + IS_sell) / 2. An entry enters only when every arm, seed,
tactic and side has a finite cost. Unit = stock-era, C[u, a, s] = mean over its entries; units with fewer than 10
entries are dropped. Per unit and simulator arm:

* **ρ**: Spearman correlation of C[u, a, ·] with C[u, real, ·] over the 10 tactics.
* **PDE**: pairwise difference error, RMS over the 45 tactic pairs of (C_a[s] − C_a[s′]) − (C_real[s] − C_real[s′])
  (bp). A level shift common to all tactics does not count; wrong trade-offs do.
* **Regret**: (C_real[argmin_s C_a] − min C_real) / (mean_s C_real − min C_real): 0 = the real best is picked, 1 = no
  better than random.
* **Decisive pairs**: of the tactic pairs whose real difference has |paired t| > 2 over the unit's entries, the
  share ordered the same way.

Stock = mean of its two units. Summary = mean over stocks, 95 % percentile bootstrap over stocks (2 000 resamples,
seed 0). Comparisons: ours − baseline per stock, bootstrap CI and one-sided Wilcoxon signed-rank test, Holm-adjusted
over the three baselines within each metric.

## 6. Decision rule (confirmation set, BKNG excluded)

The claim of §1 holds only if all of the following hold (computed by `analyze.rule`, printed as `rule` and stored
under `"rule"` in the output):

* **P1** mean ρ(ours) has a 95 % CI above 0;
* **P2** ρ(ours) > ρ(b) for each b in {hqr, qr, pois}: Holm p < 0.05 and the CI of the difference above 0;
* **P3** PDE(ours) < PDE(b) for each b: Holm p < 0.05 and the CI of PDE(b) − PDE(ours) above 0;
* **P4** mean regret(ours) has a 95 % CI below 0.5.

Reported whatever the outcome; a partial pass is reported as such, with the parts that failed.

## 7. Secondary analyses (descriptive unless stated)

* **S1 Another real day.** Days of a unit split alternately into two halves; each half's real ranking predicted by
  ours on the same half's entries, or by the real replay of the other half (a desk's historical back-test). Ours
  ranks "as well as real data from other days" if the CI of ρ(ours) − ρ(hist) lies above −0.10 (stated before the
  runs).
* **S2 Bias per tactic**: mean of c_a − c_real per tactic (bp), stock-clustered CI.
* **S3** decisive-pair agreement by arm.
* **S4** tick class: large-tick units (median real spread at entry ≤ 1.5 ticks) vs small-tick.
* **S5** entry-level correlation of c_a with c_real per tactic (does the simulator know which moments are costly?).
* **S6** BKNG separately.
* **S9** spread state: ρ and PDE on the entries with a one-tick spread and on those with two ticks or more (units
  with at least 30 such entries).

## 8. Development history (before the freeze)

1. **Parent schedules (first design).** 13 strategies (TWAP, Almgren–Chriss, POV, passive and hybrid), 1 % of the
   window's volume over 30 minutes, ranked against the replay. Three hybrid variants differing only in catch-up lag
   behaved identically on the first smoke windows and were replaced before any analysis.
2. **Pilot, paper setting** (89 of 456 development windows, 2 seeds; stopped to free the cluster for step 3). On INTC
   2019–21 ours ranked the strategies worse than the queue-reactive and Poisson models (ρ −0.23 against 0.80 and
   0.79): ours charged 3–5 bp more than the replay to strategies that trade many market orders and 2–3 bp more to
   passive ones; the queue-reactive and Poisson models track the replay because, like it, they barely react (their
   30-minute price moves are about a fifth of real).
3. **Excitation diagnostic** (48 windows of INTC 2019–21 and AMD 2025–26, 4 seeds, three settings of how the
   strategy's events reach the self-exciting background). Removing the strategy's market-order children lowers ours'
   pairwise error (AMD 3.32 → 2.24 bp, INTC 1.60 → 1.12 bp) but not its rank agreement; the passive bias remains in
   every setting (`/var/tmp/s24124/rank_diag/summary.txt`, copied to `runs/rank/dev_partB_diag.txt`).
4. **Mechanism** (INTC 30 Dec 2019, 6 windows, 6 seeds): 1-s mid volatility real 0.50, ours 0.58, queue-reactive 0.26
   bp; 30-minute moves real 17, ours 22, queue-reactive 3 bp; markouts of passive fills not more adverse in ours than
   real. A 30-slice TWAP costs real 0.86, ours 2.78, queue-reactive 0.88 bp; the square-root law puts the true
   reaction to this order at about 1.5 bp. Conclusion: at this size the replay is not a reference; the parent level is
   reported descriptively (step 2–4) and the test moves to single child orders (Part A).
5. **Tooling for Part A.** `Simulation.warm_advance` / `fork_start` and `M0::reseed` added (fork drivers); a forked
   copy equals a fresh run for the replay and the three background families (8 tests). The quote recorder now records
   the best quotes at a warm start, so a forked copy has its arrival quotes (a no-op for fresh runs).
6. **Part A development pilot** (76 development stock-days, 52 entries each, all arms, seeds 1–4): results in §8a,
   written before the freeze. The pilot was run to check the mechanics; its metrics were also read (development data).

### 8a. Part A development pilot (development stocks only; not evidence for the claim)

*Mechanics.* 76 of 76 stock-days ran; no run crashed; 3 952 of 3 952 entries had a finite cost in every arm, seed,
tactic and side. A stock-day took 161 s on average with 16 cores (up to about 10 min for NVDA 2025–26).
Output: `runs/rank/dev_partA_pilot.json`.

*Metrics* (mean over the 4 stocks, 95 % bootstrap CI over stocks):

| | ours | Hawkes QR | QR | Poisson |
|---|---|---|---|---|
| ρ | 0.60 [0.40, 0.81] | 0.62 [0.48, 0.78] | 0.58 [0.47, 0.69] | 0.55 [0.38, 0.73] |
| PDE (bp) | 0.49 [0.31, 0.66] | 0.54 [0.30, 0.79] | 0.56 [0.35, 0.77] | 0.76 [0.51, 0.93] |
| regret | 0.65 [0.48, 0.82] | 0.63 [0.46, 0.79] | 0.77 [0.72, 0.84] | 0.53 [0.35, 0.79] |
| decisive pairs | 0.88 | 0.84 | 0.87 | 0.81 |

Ours has the smallest pairwise error (lower than queue-reactive and Poisson on 4 of 4 stocks, than Hawkes QR on 3 of
4) but does not rank better than the baselines. Real data from other days of the same stock (S1, days split
alternately) rank better than every simulator: ρ 0.76, PDE 0.15 bp. With 4 stocks the smallest Holm-adjusted
Wilcoxon p is 0.19, so the rule cannot pass on the development set whatever the effect; the confirmation set has 24.
On these numbers P1 would pass and P2–P4 would fail.

*Change made after the pilot.* The real ranking's stability within a unit was measured from the real arm alone
(`scripts/rank/reliability.py`: Spearman between random halves of a unit's entries, 200 splits): 0.37–0.88 per
unit, 0.54–0.94 for a whole unit by Spearman–Brown. The entries per stock-day were doubled from 52 to 104 (projected
whole-unit stability 0.70–0.97). This reads no simulator arm and applies to every arm alike. Nothing else changed:
tactics, arms, agent setting, metrics and rule are as in the pilot. Also before the freeze: the rule of §6 is now
computed by the code (`analyze.rule`), the Part A analysis uses seeds 1–4 by default, and the confirmation count was
corrected to 456 stock-days (24 stocks × 19 days; an earlier draft said 912).

## 9. Known limits

One lot only; the reference has no reaction (exact for one lot); no fees or rebates (they would shift passive against
aggressive tactics equally in the replay and the simulators, but change which is best); L1 data and one latency
profile; Nasdaq only; horizons up to 2 minutes; the tactics are representative, not a desk's router. The parent
(schedule) level is not tested: public data hold no record of large orders.
