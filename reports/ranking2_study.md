# Does the simulator rank execution tactics like the real market? Second test: fresh stocks, strong baselines

24 December 2026. Confirmatory test of `reports/ranking2_protocol.md`. The protocol, the arms, the stocks and the code
were frozen on 23 December at 11:01 IST, before any data of the test stocks were extracted. Changes to the order of
work and to the GPU job settings were made after the freeze and before any result existed. Each was logged with its
time and rehashed (§10 of the protocol; `runs/rank2/NOTES.md`). The hashes were re-checked before the analysis. All
runs were made once and analysed once. Output: `runs/rank2/fresh_partA.json`; book realism: `runs/rank2/rank2_fresh_j.json`.

## 1. Answer

**The pre-registered claim is not supported.** On 32 stocks never used for anything before, our simulator does not
beat every one of four strong baselines. The result is still sharper than the first test's:

* **Order of the tactics.** Ours ranks ten ways of placing a 100-share child order much as the real market does
  (rank agreement 0.88).
  * It ranks them clearly better than the transformer (+0.12, 25 of 32 stocks) and than Poisson (+0.21, 32 of 32).
  * It ties the two queue-reactive models.
* **Size of the cost differences.** Ours gets the differences between tactics more right than queue-reactive
  (27 of 32 stocks) and Poisson (32 of 32), but less right than the Hawkes queue-reactive model and the transformer.
* **The transformer** has the most accurate cost differences of all simulators (0.74 bp), so the second hypothesis
  holds on that measure. It is the only simulator without the passive-fill bias. But it orders the tactics worse than
  every parametric model except Poisson (0.76), and worst of all when the spread is one tick.
* **The book itself.** Ours is the most realistic book on all 32 stocks: the other models' error is 2.8 to 4.7 times
  ours. That realism did not buy better decisions. The Hawkes queue-reactive model, whose book error is 2.8 times
  ours, ranks the tactics as well and sizes the cost differences better.
* **Another real day** of the same stock beats every simulator by a wide margin (rank agreement 0.94, error 0.26 bp,
  regret 0.03).

| Rule (§6 of the protocol) | Result |
|---|---|
| P1 rank agreement of ours above 0 | **pass** (0.88, CI 0.85–0.91) |
| P2 rank agreement of ours above each baseline | **fail**: passes against the transformer and Poisson, fails against both queue-reactive models |
| P3 error in cost differences of ours below each baseline | **fail**: passes against queue-reactive and Poisson, fails against the Hawkes queue-reactive model and the transformer |
| P4 regret of ours below 0.5 | **pass** (0.24, CI 0.16–0.32) |

| Second hypothesis (§6b): the transformer beats each parametric model | Result |
|---|---|
| Rank agreement | **fails**: worse than ours, Hawkes queue-reactive and queue-reactive; above Poisson but not significantly |
| Error in cost differences | **holds**: better than all four, on 25 to 32 of 32 stocks, Holm p < 0.001 |
| Regret | fails: better than Hawkes queue-reactive and Poisson only |

## 2. Design in brief

* **Question.** If an execution tactic looks better in the simulator, is it better in the real market?
* **Tactics.** As in the first test: one child order of 100 shares, buy and sell. It either crosses the spread at
  once or rests at the best, behind it or inside the spread for 10 s to 2 min, then crosses what is left. One variant
  crosses early when the book's imbalance turns against the order.
* **Reference.** The real Nasdaq order stream, replayed with the order inserted at its exact queue position.
* **Stocks.** 32 Nasdaq stocks, named before any of their data were read. None was used in development, in the
  earlier sealed tests or in pretraining the transformer. All 32 had clean data on all 19 days: 608 stock-days,
  104 entries a day, 63 232 entries in all. None was dropped and no run crashed.
* **Training.** The days of each period (2019–21 and 2025–26) are split into two fixed halves. Every arm is fitted
  on one half and tested on the other, so every arm sees the same training days.
* **Arms.**
  * **Ours:** the paper model plus one change adopted on the development stocks by a rule written in advance. The
    rate at which new orders join a price level depends on how old the level is. The change uses order flow only,
    no fill or cost data.
  * **Transformer:** an 87 M-parameter decoder over order events, pretrained on 24 other stocks and fine-tuned for
    every stock, period and half (128 fine-tunes). It drives the same matching engine and sees the strategy's own
    orders as tokens, so it can react to them.
  * **Hawkes queue-reactive**, **queue-reactive** and **Poisson.**
  * Each simulator runs 2 seeds, with common random numbers across tactics.
* **Metrics.** Each is per stock and period, averaged over stocks, with a bootstrap over stocks:
  * rank agreement (Spearman ρ of the ten tactic costs);
  * error in cost differences (RMS over the 45 tactic pairs, bp);
  * regret of the tactic the simulator would pick (0 = the real best, 1 = a random pick).
  * Comparisons use per-stock differences, a bootstrap interval and a one-sided Wilcoxon test, Holm-adjusted over the
    four baselines.

## 3. Main result (32 fresh stocks)

![Main metrics](figures/rank2_metrics.png)

| | Ours | Transformer | Hawkes queue-reactive | Queue-reactive | Poisson |
|---|---|---|---|---|---|
| Rank agreement ρ | 0.88 [0.85, 0.91] | 0.76 [0.70, 0.82] | **0.90** [0.87, 0.92] | 0.87 [0.85, 0.89] | 0.67 [0.59, 0.73] |
| Error in cost differences (bp) | 1.24 [1.01, 1.47] | **0.74** [0.61, 0.87] | 1.07 [0.93, 1.23] | 1.41 [1.21, 1.62] | 5.73 [4.39, 7.10] |
| Regret | 0.24 [0.16, 0.32] | 0.19 [0.10, 0.29] | 0.37 [0.31, 0.44] | **0.09** [0.03, 0.17] | 0.51 [0.42, 0.61] |
| Clear pairs ordered right | 0.93 | 0.86 | **0.93** | 0.92 | 0.79 |

Ours minus each baseline, per stock. Positive means ours is better; stocks where ours is strictly better; Holm p:

| | vs transformer | vs Hawkes queue-reactive | vs queue-reactive | vs Poisson |
|---|---|---|---|---|
| Rank agreement | **+0.12** [0.06, 0.19], 25/32, p 0.001 | −0.02 [−0.05, 0.00], 11/32, p 0.96 | +0.01 [−0.02, 0.03], 21/32, p 0.17 | **+0.21** [0.15, 0.29], 32/32, p < 0.001 |
| Error in cost differences | −0.49 [−0.68, −0.31], 7/32, p 1.0 | −0.16 [−0.26, −0.07], 7/32, p 1.0 | **+0.17** [0.10, 0.23], 27/32, p < 0.001 | **+4.50** [3.36, 5.65], 32/32, p < 0.001 |
| Regret | −0.05 [−0.15, 0.05], 8/32, p 1.0 | **+0.13** [0.06, 0.21], 13/32, p 0.013 | −0.15 [−0.23, −0.06], 2/32, p 1.0 | **+0.27** [0.18, 0.36], 26/32, p < 0.001 |

Regret is often 0 for both arms of a pair (both pick the real best), so the counts of strict wins are low for it.

## 4. What the secondary analyses show (descriptive)

**The passive-fill bias is back, in every parametric simulator, and only the transformer avoids it.** Crossing the
spread costs 4.77 bp in reality; ours and both queue-reactive models get it within 0.06 bp. Resting tactics cost
3.1–4.7 bp in reality. Ours charges 1.0–2.6 bp less for them (0.5 bp less for the imbalance variant, which often
crosses early). The Hawkes queue-reactive model is 0.9–2.4 bp low and queue-reactive 1.0–3.0 bp low. Poisson is
0.6–2.9 bp low, and 10 bp too dear for improving inside the spread. The transformer is within −0.05 to +0.56 bp on
every tactic, slightly too dear rather than too cheap. This bias is most of the error in cost differences of the
parametric models. It was found in the first test on other stocks (0.9–2.0 bp in ours), and it is slightly larger
here.

![Bias by tactic](figures/rank2_bias.png)

**Why the transformer orders worse though its costs are closer.** Its errors are not a shared shift, so they move the
near-ties between tactics around. When the spread at entry is one tick, its rank agreement is 0.17 against 0.56–0.57
for ours and both queue-reactive models (16 stocks). On large-tick periods (median spread at most 1.5 ticks; 11
periods of 8 stocks) the order is: queue-reactive 0.87, Hawkes queue-reactive 0.84, ours 0.76, Poisson 0.71,
transformer 0.59. On the same periods ours has the smallest error in cost differences (0.25 bp against 0.28 for the
transformer and 0.66–1.53 for the others), as in the first test.

**Capped transformer runs.** 1.1 % of transformer runs hit the event limit set in the protocol. They fall on 17 % of
the entries, because an entry counts as capped if any of its 40 runs is. Without those entries the transformer's rank
agreement rises from 0.76 to 0.84 and the gap to ours (0.87) is no longer significant (+0.03 [−0.00, 0.07]). Its
error in cost differences is still the lowest (0.65 bp). The other conclusions do not change.

**The simulators know little about which moments are costly for a resting order.** Entry by entry, simulated and real
cost correlate at 0.97 for crossing in ours and both queue-reactive models (0.83 for the transformer). For resting
tactics the median is ours 0.28, Hawkes queue-reactive 0.37, queue-reactive 0.41, transformer 0.22 and Poisson 0.06.
As in the first test, the ranking holds on average, not entry by entry.

**Another real day beats every simulator.** The real costs of one half of a stock's days rank the other half's
tactics with ρ 0.94, an error of 0.26 bp and regret 0.03. Ours on the same halves gets 0.85, 1.26 bp and 0.27. The
gap in ρ is −0.08 [−0.11, −0.06].

**Leave-one-day-out fits** (every simulator fitted on all other days, not on one half) give the same rule outcome:
P1 and P4 pass, P2 fails against both queue-reactive models, P3 against the Hawkes queue-reactive model and the
transformer.

**The adopted change** (join rates by level age) against the unchanged paper model, both fitted on the same halves:
the error in cost differences is 0.03 bp lower [0.01, 0.05], on 26 of 32 stocks, which repeats the small
development effect. Rank agreement does not change (−0.002 [−0.016, 0.011]). With the paper model in place of ours,
the rule outcome is the same.

**Book realism** (the paper's score J, median over the 64 stock-periods; 2 is about the gap between two real days):

| | Ours | Paper model | Hawkes queue-reactive | Queue-reactive | Poisson |
|---|---|---|---|---|---|
| Median J | **2.43** | 2.79 | 6.30 | 11.14 | 10.92 |
| Error relative to ours, median per stock | 1 | 0.99 [0.97, 1.01] | 2.83 [2.34, 4.77] | 4.39 [4.04, 5.04] | 4.70 [3.15, 5.59] |
| Stocks where worse than ours | | 12 of 32 | 32 of 32 | 32 of 32 | 32 of 32 |

The transformer's own closed-loop J was not run on these stocks (cost, as set in the protocol). On the development
stocks its error was 2.4 times ours.

**Wide spreads.** No stock-period had a median spread above 200 ticks (the largest was 64), so that report is empty.

## 5. What the two tests together show

| | First test (24 stocks) | Second test (32 fresh stocks) |
|---|---|---|
| Rank agreement: ours / best queue-reactive | 0.81 / 0.85 | 0.88 / 0.90 |
| Error in cost differences: ours / best other | 0.93 / 0.78 bp | 1.24 / 0.74 bp |
| Resting orders too cheap in ours | 0.9–2.0 bp | 1.0–2.6 bp |
| Another real day, rank agreement | 0.88 | 0.94 |
| Pre-registered claim | not supported | not supported |

* **Book realism is not decision realism.** The simulator with the most realistic book is not the one that ranks
  tactics best or sizes their cost gaps best. Matching thirteen book statistics does not pin down what happens to a
  single resting order in its queue.
* **The passive-fill bias is structural.** It appears in every parametric model in both tests, and a targeted
  repair removed only part of it. A learned model of the event stream, trained on order events only, avoids it. So
  the information is in public order flow, but none of the parametric models tested captures it.
* **There is a trade-off.** The transformer gets the levels right and the order wrong; the queue models get the
  order right and the levels wrong. None does both, and history does both better than any simulator.

## 6. What this means for the aim

The aim was to claim the simulator as realistic as possible for designing, training and stress-testing execution
algorithms.

* **Can be said:**
  * It produces the most realistic order book of all models tested, on every fresh stock.
  * It orders single-order placement tactics much like the real market (ρ 0.88, 93 % of clear pairs right), as well
    as the best queue-reactive model.
  * It orders them better than a pretrained transformer that drives the same engine.
* **Cannot be said:**
  * It is not better than queue-reactive models at ranking tactics.
  * It makes resting orders 1–2.6 bp too cheap, so a policy trained in it will rest too much. The same holds for every
    parametric simulator tested.
  * It is not as informative as replays of other days of the same stock.
  * Nothing is shown for larger orders or schedules.
* **What to do next:** combine the two strengths. Use the transformer's event model, or what it learns about fills,
  to correct resting-order outcomes, inside the engine whose book is realistic. Test the combination with the same
  frozen protocol on new stocks.

## 7. Limits

* One 100-share order, ten simple tactics, top-of-book data, one latency profile, Nasdaq only, horizons up to 2 min.
* The reference replays the order in the recorded queues and has no market reaction. That is close to exact for 100
  shares, but these are not live fills.
* No fees or rebates.
* Calendar days are shared with the development data. The stocks are new; the days are not.
* Every baseline is our implementation. The transformer's size and fine-tuning budget were set on development data
  and capped by one GPU slice; a larger model or corpus may do better.
* Two seeds per simulated arm. The real ranking is itself noisy within a stock-period, which caps every simulator's
  rank agreement below 1.

## 8. Reproduce

```bash
# n65 fresh tree (/wd/users/s24124/mscl_v2_fresh), frozen code (CODE.sha256, CODE.1425.sha256)
sbatch --array=0-31 scripts/rank/fresh/nn.sh         # transformer data, per stock
sbatch --array=0-31 scripts/rank/fresh/prep.sh       # fits (two halves), adopted change, tactic runs, book moments
sbatch --array=0-31 scripts/rank/fresh/prep_loo.sh   # leave-one-day-out arms
# DGX (FREEZE_DGX.1428.sha256): fine-tunes and transformer tactic runs, one job per GPU slice
sbatch -p small-b200 --qos=qos_small ... scripts/rank/fresh/gpu_job.sh
# analysis, once
python scripts/rank/rank2_eval.py runs/rank2/fresh_partA.json WORK place,place_loo runs/rank2/fresh/tfx
PYTHONPATH=python python scripts/rank/rank2_j.py runs/rank2/rank2_fresh_j.json SYM,...   # on n65
python scripts/rank/rank2_figs.py runs/rank2/fresh_partA.json reports/figures
```
