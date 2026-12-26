# Does the simulator rank execution tactics like the real market? Result

22 December 2026. Confirmatory test of `reports/ranking_protocol.md`: protocol and code were frozen at 13:12 IST
(SHA-256 in `runs/rank/FROZEN.sha256`, re-checked before the analysis), the sealed stocks were run once and analysed
once. Output: `runs/rank/seal_partA.json` (BKNG: `runs/rank/seal_partA_bkng.json`); log of steps after the freeze:
`runs/rank/NOTES_AFTER_FREEZE.md`.

## 1. Answer

**The pre-registered claim is not supported.** On 24 stocks never used to build the simulator, ours ranks ten ways
of placing a one-lot child order much like the real market (rank agreement 0.81) and the tactic it picks is close to
the real best (regret 0.32 on a scale where 1 is a random pick). It is clearly better than a Poisson simulator.
It is **not** better than the two queue-reactive simulators fitted the same way: they rank the tactics at least as
well, and the Hawkes queue-reactive model gets the cost differences between tactics more right. Real data from other
days of the same stock rank the tactics better than any simulator.

| Rule (§6 of the protocol) | Result |
|---|---|
| P1 rank agreement of ours above 0 | **pass** (0.81, CI 0.74–0.86) |
| P2 rank agreement of ours above each baseline | **fail**: passes against Poisson, fails against both queue-reactive models |
| P3 error in cost differences of ours below each baseline | **fail**: passes against Poisson, fails against both queue-reactive models |
| P4 regret of ours below 0.5 | **pass** (0.32, CI 0.24–0.41) |

## 2. Design in brief

* **Question.** If an execution tactic looks better in the simulator, is it better in the real market?
* **Tactics.** One child order of 100 shares, buy and sell, with ten placement rules: cross the spread at once, or
  rest at the best price, behind it, or inside the spread for 10 s to 2 min, then cross what is left. One variant
  crosses early when the book's imbalance turns against the order.
* **Reference.** The real Nasdaq order stream replayed with the order inserted at its exact queue position. For one
  lot the market's reaction is negligible, so the replay is the real outcome.
* **Simulators.** Ours, Hawkes queue-reactive, queue-reactive and Poisson. All are fitted on the other days of the
  same stock (the test day is never in its own fit) and started from the real book at each entry. Each runs 4
  seeds, with the same seeds for every tactic.
* **Data.** 24 sealed stocks, 19 days each in two eras (2019–21 and 2025–26): 456 stock-days, 104 entry times per
  day, 47 424 entries, all usable, none crashed. BKNG was run and is reported apart.
* **Cost.** Implementation shortfall in bp of the arrival mid, buy and sell averaged, with no fees.
* **Metrics.** Each is computed per stock-era and averaged over stocks, with a bootstrap over stocks:
  * rank agreement: Spearman ρ of the ten tactic costs, simulator against real;
  * error in cost differences: RMS error over the 45 tactic pairs, in bp;
  * regret of the tactic the simulator would pick;
  * agreement on the tactic pairs whose real difference is clear.

## 3. Main result (24 sealed stocks)

![Main metrics](figures/ranking_sealed_metrics.png)

| | Ours | Hawkes queue-reactive | Queue-reactive | Poisson |
|---|---|---|---|---|
| Rank agreement ρ | 0.81 [0.74, 0.86] | **0.85** [0.81, 0.88] | 0.84 [0.81, 0.87] | 0.66 [0.60, 0.71] |
| Error in cost differences (bp) | 0.93 [0.70, 1.18] | **0.78** [0.64, 0.94] | 0.99 [0.81, 1.20] | 2.64 [1.95, 3.32] |
| Regret (0 best, 1 random) | 0.32 [0.24, 0.41] | 0.41 [0.34, 0.47] | **0.19** [0.12, 0.28] | 0.40 [0.33, 0.47] |
| Clear pairs ordered right | 0.90 | **0.92** | **0.92** | 0.80 |

Ours minus each baseline, per stock (positive means ours is better; Holm-adjusted one-sided Wilcoxon p):

| | vs Hawkes queue-reactive | vs queue-reactive | vs Poisson |
|---|---|---|---|
| Rank agreement | −0.04 [−0.09, 0.00], 12 of 24 stocks, p 1.0 | −0.04 [−0.11, 0.02], 14/24, p 1.0 | **+0.14** [0.06, 0.23], 19/24, p 0.006 |
| Error in cost differences | −0.15 [−0.26, −0.05], 6/24, p 0.99 | +0.06 [−0.03, 0.14], 17/24, p 0.049 (CI includes 0) | **+1.70** [1.22, 2.17], 24/24, p < 0.001 |
| Regret | +0.09 [0.00, 0.16], 12/24, p 0.15 | −0.13 [−0.22, −0.03], 3/24, p 0.99 | +0.08 [−0.01, 0.16], 16/24, p 0.15 |

## 4. What the secondary analyses show (descriptive)

**All four simulators make resting orders look too cheap.** Crossing the spread costs 3.25 bp in reality; ours and
both queue-reactive simulators get it within 0.05 bp (Poisson 0.3 bp low). Resting tactics cost 2.1–3.1 bp in
reality, but the simulators charge 0.3–2.0 bp less. Ours charges 0.9–2.0 bp less for the tactics that rest 30 s or
longer; the imbalance variant, which often crosses early, is only 0.3 bp low. Poisson's improve-inside-the-spread
tactic is the one exception, 3.8 bp too dear. So either resting orders fill too easily or the price moves against them
too little after they fill. This drives most of the error in cost differences: the real gap between crossing and
resting 30 s at the best is 0.6 bp, and ours makes it 2.0 bp. Every simulator shares the bias, so a tactic or a
learned policy tuned in any of them will lean too passive. It is the clearest thing to fix next.

![Tactic costs](figures/ranking_sealed_tactics.png)

**Where ours loses is the large-tick stocks.** These are 13 stock-eras whose spread is almost always one tick: XEL,
EXC, CSX, FAST and MDLZ in both eras, and AMAT, EBAY and GILD in 2019–21.

| Stock group | Measure | Ours | Hawkes queue-reactive | Queue-reactive |
|---|---|---|---|---|
| Large-tick | Rank agreement | 0.62 | 0.72 | 0.79 |
| Large-tick | Error in cost differences (bp) | **0.23** | 0.43 | 0.48 |
| Other 35 stock-eras | Rank agreement | 0.88 | 0.89 | 0.85 |
| Other 35 stock-eras | Error in cost differences (bp) | 1.19 | **0.92** | 1.20 |

On the large-tick stocks the real tactic costs are close together. Ours gets the sizes of the differences most
nearly right there but orders the near-ties worse. Its worst stock-eras are XEL 2019–21 (ρ −0.22) and EXC 2025–26
(0.20), where the queue-reactive model reaches 0.89 and 0.99. Split by the spread at entry, the pattern is the same:
* one-tick entries: ours 0.41, Hawkes queue-reactive 0.55, queue-reactive 0.55, Poisson 0.20 (16 stocks);
* wider spreads: 0.76, 0.82, 0.79, 0.67.

**The simulators know little about which moments are costly for a resting order.** Entry by entry, the correlation
between simulated and real cost is 0.94 for crossing in every simulator, since the spread at entry is known. For
resting tactics it is low. The median over tactics is ours 0.24, Hawkes queue-reactive 0.35, queue-reactive 0.35
and Poisson 0.05. The ranking holds on average, not entry by entry.

**Real data from other days beat every simulator.** The days of each stock-era were split into two halves. Ranking
one half's tactics from the other half's real replays gives ρ 0.88, an error of 0.21 bp and regret 0.09. Ours on
the same halves gives 0.79, 0.94 bp and 0.35. The difference in ρ is −0.10 [−0.15, −0.04], so ours does not meet
the pre-stated margin of "as informative as real data from other days" (CI above −0.10).

**BKNG** (spread often above 200 ticks; reported apart): ρ ours 0.84, Hawkes queue-reactive 0.90, queue-reactive
0.90, Poisson −0.28.

**Development stocks** (AMD, INTC, MSFT, NVDA; before the freeze, not evidence): the same picture with more noise:
* ρ 0.60, 0.62, 0.58 and 0.55;
* ours had the smallest error in cost differences;
* real data from other days were best (ρ 0.76).

## 5. Whole-order schedules (development only, not tested)

The study first tried to rank schedules for a parent order: TWAP, Almgren–Chriss, POV, passive and hybrid, at 1 % of
30 minutes' volume. At that size the square-root law puts the market's true reaction at 0.5–1.8 bp, as large as the
differences between schedules. The replay has no reaction at all, and ours reacts too strongly: it charged 3–5 bp
more than the replay to schedules that slice market orders. The queue-reactive and Poisson models matched the replay
only because they barely move the price (their 30-minute moves are about a fifth of real). Neither the replay nor any
simulator is a valid reference at this level. Public data hold no record of large orders, so **no ranking claim can
be made for whole-order schedules**. Details are in §8 of the protocol and in `runs/rank/dev_partB_*`.

## 6. What this means for the aim

The aim was to claim the simulator as realistic as possible for designing, training and stress-testing execution
algorithms. On this evidence:

* **Can be said:**
  * For how a single child order is placed, the simulator orders tactics much like the real market on unseen
    stocks (ρ 0.81, 90 % of clear pairs right).
  * The tactic it picks is close to the real best.
  * It is far better than a Poisson simulator.
* **Cannot be said:**
  * It is not better at this than queue-reactive simulators. It is worse on large-tick stocks and ties elsewhere.
  * It is not as informative as a desk's own replay of other days of the same stock.
  * Nothing is shown for whole-order schedules or for orders large enough to move the price.
* **What to fix first:** the shared passive-fill bias (resting orders too cheap by 1–2 bp), and the ordering of
  near-tied tactics when the spread is one tick. Until the first is fixed, a policy trained in the simulator should
  be expected to rest too much.

## 7. Limits

* One lot only.
* The reference has no reaction (exact for one lot).
* No fees or rebates. They would move all resting tactics against crossing by the same amount in every arm, but
  could change which tactic is best.
* L1 data, one latency profile, Nasdaq only, horizons up to 2 minutes.
* The ten tactics are representative, not a desk's router.
* The sealed stocks had been read before for the paper's and the live twin's sealed tests (book statistics, single
  passive orders, one TWAP's crossing cost), but no placement tactic had been run on them.
* The real ranking itself is noisy within a stock-era: random-half agreement was 0.37–0.88 on the development set,
  which caps every simulator's rank agreement below 1.

## 8. Reproduce

```bash
# cluster tree with data/ linked read-only to the sealed data and the frozen code
sbatch -c 16 --array=0-11 --output=logs/placeA_seal/place_%A_%a.log scripts/rank/place_job.sh res/place_tasks_seal.txt res/placeA_seal 12
PYTHONPATH=python python -m mscl_v2.rank.analyze res/placeA_seal runs/rank/seal_partA.json --part A
python scripts/rank/figures.py runs/rank/seal_partA.json reports/figures/ranking_sealed "24 sealed stocks, 456 stock-days, 47 424 entries."
```
