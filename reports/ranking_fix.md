# Fixing the passive-fill bias: result

22 December 2026. Confirmatory test of `reports/ranking_fix_protocol.md`. The protocol and code were frozen at
19:49 IST (`runs/rank/FIX_FROZEN.sha256`), and the parameter files at 20:04 (`runs/rank/FIX_PARAMS.sha256`); all
hashes were re-checked before the analysis. The new stocks were run once and analysed once. Outputs:
`runs/rank/fix_ooi.json` (new stocks), `runs/rank/fix_seal.json` and `fix_bkng.json` (earlier test stocks). Steps
after the freeze are logged in `runs/rank/NOTES_AFTER_FREEZE.md`.

## 1. Answer

**The fix passes its pre-set test, but it is not a better simulator overall.** It prices the tactics more
accurately. But it leaves part of the bias, ranks the tactics worse, and makes the order book less realistic on the
new stocks. I do not recommend adopting it as the default.

* **What improved (confirmed on 20 new instruments, 380 stock-days):**
  * The fixed model removes 44 % of the error in how much more crossing costs than resting: 0.61 → 0.34 bp, smaller
    on 19 of 21 tickers.
  * It gets the cost differences between tactics more right: 0.49 → 0.36 bp, better on 21 of 21 tickers.
  * It now beats all three baseline simulators on the cost differences, which the paper model did not.
* **What did not improve:**
  * The bias is still there: resting orders remain too cheap, by 0.34 bp on average (95 % CI 0.23–0.46).
  * The order of the tactics got worse: rank agreement 0.75 → 0.68, lower on 19 of 21 tickers, and now no
    higher than the queue-reactive models'.
  * The order book got less realistic: book-realism error 3.13 → 3.90, worse on 24 of 40 stock-eras. There are too
    many market orders and the spread is too narrow. On the development stocks it had improved (3.13 → 2.95), so
    this did not carry over.

| Pre-set test (protocol §4) | Result |
|---|---|
| F1 gap error, crossing vs resting, smaller with the fix | **pass**: +0.25 bp better (CI 0.18–0.33), 19 of 21 tickers, Holm p < 0.001 |
| F2 error in cost differences smaller with the fix | **pass**: +0.13 bp better (CI 0.10–0.17), 21 of 21, Holm p < 0.001 |
| Fix confirmed (F1 and F2) | **yes** |
| Bias removed (CI of the remaining gap error contains 0) | **no** (0.34 bp, CI 0.23–0.46) |

The protocol counts FB and META as one instrument (20 stocks). The frozen code counted them as two tickers (21).
Counted as one, the result is the same: F1 18 of 20, F2 20 of 20, both pass, 44 % of the gap removed.

## 2. What was fixed and how it was chosen

* **The problem.** On the earlier test stocks, every simulator made resting orders 1–2 bp too cheap relative to
  crossing at once.
* **Cause (development stocks only).** In the simulator the price over the next seconds to a minute is too calm and
  tends to come back. A resting order is then filled by a price that returns. In the real market the price moves on
  more often, and the order has to chase or cross.
* **Candidates.** Only existing parts of the model, each estimated from order flow on the training days. None was
  fitted to fills or to tactic costs.
* **Selection rule** (development data only): book realism not worse than the paper model's, then the lowest error
  in cost differences.
* **Chosen fix:** two parts.
  * Slow memory: order arrivals remember one-sided flow for up to about 100 s instead of 1 s.
  * Refill: gaps opened by a trade or a cancellation are refilled on every stock, not only on one-tick stocks.
* **On the development stocks** it cut the gap error by a third and made the book slightly more realistic
  (book-realism score 3.13 → 2.95). It did **not** make the short-term price less calm (variance ratio at 1 s 0.60
  → 0.61; real 0.99).

## 3. Main result (new stocks)

Mean over tickers (95 % CI). Gap error = how much too cheap resting is relative to crossing (bp, 0 is right).

| | Paper model | With the fix | Hawkes QR | QR | Poisson |
|---|---|---|---|---|---|
| Gap error (bp) | 0.61 (0.44–0.79) | **0.34** (0.23–0.46) | 0.56 | 0.80 | 0.44 |
| Error in cost differences (bp) | 0.49 (0.40–0.59) | **0.36** (0.29–0.43) | 0.54 | 0.63 | 1.08 |
| Rank agreement ρ | **0.75** (0.67–0.82) | 0.68 (0.60–0.75) | 0.72 | 0.68 | 0.69 |
| Regret (0 = real best picked, 1 = random) | 0.40 (0.29–0.52) | 0.44 (0.35–0.54) | 0.46 | 0.42 | 0.27 |
| Clear pairs ordered right | **0.90** | 0.85 | 0.89 | 0.87 | 0.84 |

![](figures/ranking_fix_metrics.png)

The ranking study's rule (P1–P4) on the new stocks:

| | P1 ρ above 0 | P2 ρ above each baseline | P3 cost error below each baseline | P4 regret below 0.5 |
|---|---|---|---|---|
| Paper model | pass | fail | fail (passes against QR and Poisson only) | fail (CI to 0.52) |
| With the fix | pass | fail | **pass** (all three) | fail (CI to 0.54) |

For the paper model this repeats the earlier result on new stocks: it is not better than the queue-reactive
models, except that regret now just misses its bound. Real data from other days of the same stock still rank
best (ρ 0.80, cost error 0.17 bp).

## 4. Where the fix helps and where it hurts (descriptive)

![](figures/ranking_fix_bias.png)

* **Bias per tactic.** The fix moves every resting tactic towards the real cost; crossing at once was right before
  and stays right.
  * On the new stocks, orders that follow the best price and orders that never move gain about equally: join 2 min
    −0.79 → −0.44 bp, static 2 min −1.01 → −0.63 bp.
  * On the earlier stocks, orders that follow the best price gain more: join 2 min −1.49 → −0.63 bp, static 2 min
    −1.96 → −1.36 bp.
* **Why the ranking gets worse.**
  * Real cost differences between the ten tactics are small: on average 0.23 bp across tactics within a stock-era.
    The paper model spreads them out to 0.49 bp, and the fix to 0.37 bp.
  * With the spread squeezed, the tactics sit closer together. Small errors that remain then swap their order more
    often.
  * Averaged over all stocks the order is still right (ρ 0.89 for the fix, 0.88 for the paper model). The losses
    are within single stocks.
  * On the earlier test stocks the fix widens an ordering error the paper model already had. In the real market
    static 2 min costs 0.34 bp more than join 2 min. Both models make it cheaper instead: by 0.14 bp without the
    fix and by 0.40 bp with it.
* **Large-tick stocks** (one-tick spread most of the time) lose most rank agreement: 0.70 → 0.62 on the new stocks,
  0.62 → 0.32 on the earlier ones. Small-tick stocks: 0.75 → 0.68 and 0.88 → 0.78.

## 5. Before and after on the earlier test stocks (not confirmatory)

These 24 stocks were analysed in the first ranking test, so this is a before/after view only. Same entries and
random numbers; only the fixed model was run.

| | Paper model | With the fix | Hawkes QR | QR | Poisson |
|---|---|---|---|---|---|
| Gap error (bp) | 1.14 | **0.69** | 0.91 | 1.24 | 0.32 |
| Error in cost differences (bp) | 0.93 | **0.67** | 0.78 | 0.99 | 2.64 |
| Rank agreement ρ | 0.81 | 0.65 | **0.85** | 0.84 | 0.66 |
| Regret | 0.32 | 0.42 | 0.41 | **0.19** | 0.40 |

The same pattern holds, more strongly: 39 % of the gap is removed and the cost error is now below all baselines. But
rank agreement drops a lot (lower on 24 of 24 stocks) and falls well below both queue-reactive models.

BKNG (spread often above 200 ticks, reported apart): gap error 2.66 → 1.32 bp and cost error 2.42 → 1.38 bp, but
regret 0.22 → 0.70.

## 6. Book realism on the new stocks (secondary)

Same screen as in development: full trading days with no strategy, 2 seeds, 13 book features, each scored in units
of the real day-to-day spread (0 = as real; lower is better). All 380 new stock-days, 40 stock-eras.

* **Book-realism error:** paper model 3.13 (median 2.28), with the fix 3.90 (median 3.22).
* **The fix is better on 16 of 40 stock-eras** and worse on 24.

By feature (mean signed error, real-spread units, paper model → fix):

* **Better:** order and cancellation rates (about −1.2 → −0.4), one-minute realised variance (−1.57 → −1.40) and
  trade-sign persistence at lag 10 (−0.87 → −0.72).
* **Worse:**
  * market orders, too many (+0.3 → +1.2);
  * best-queue sizes, too large (+0.55 → +0.82);
  * spread, too narrow (+0.37 → −0.73);
  * sign persistence of consecutive trades, too low (−1.04 → −1.29);
  * mid-price changes, too frequent (+0.62 → +0.84).

Likely causes, not tested one by one: the slower memory raises the level of self-excited market orders, and refill
keeps the spread closed more of the time. On the four development stocks the better order rates outweighed this; on
the new stocks they do not. This
was a stated secondary check with no rule. It argues against using the fix as the default model.

## 7. What this means for the aim

The aim is a simulator realistic enough to design, train and stress-test execution algorithms.

* **Keep the paper model as the default.** The fix does better on one measure and worse on two:
  * Better: the size of cost differences between tactics, the closest of all five simulators to the real market.
  * Worse: the order of the tactics, and the realism of the book itself, on stocks it was not chosen on.
  * For training or stress-testing, a book that drifts from reality in market-order volume and spread is a bigger
    risk than cost gaps that are 0.1–0.3 bp more accurate. Neither model passes the full ranking claim.
* **What the fix shows.** Slower flow memory and refill do shrink the passive bias on unseen stocks, so the
  direction is right, but this implementation costs too much realism elsewhere.
* **The bias remains.** A policy trained in the paper model will rest too much: resting looks about 0.6 bp too
  cheap relative to crossing on new stocks (0.3 bp with the fix).
* **The root cause is untouched.** The fix did not make the short-term price less calm or less mean-reverting.
  It reduces the symptom through the book's refill and slower memory of one-sided flow.
* **Two ways to go further:**
  * Fit the passive-fill behaviour directly to real fills. This would likely remove most of the remaining bias, but
    it breaks the rule of no fill-specific parameters, so it is your decision.
  * Model the price's short-term persistence itself. This is a longer research step with no guarantee.

## 8. Limits

* The fix was chosen from existing model parts on 4 development stocks; it was not designed for the bias.
* The new stocks had been read once before, by the 10 December confirmation study (book statistics, likelihoods,
  book moments). No execution tactic or fill test had been run on them.
* Bookkeeping, found at the analysis and not changed:
  * The protocol says 39 stock-eras; there are 40 (19 instruments × 2 eras, plus FB in 2019–21 and META in 2025–26).
  * The frozen code grouped FB and META as two tickers. Grouped as one, the verdict is unchanged (§1).
* The slow-memory fit starts each held-out day's estimation from a fit on all days of that era, as the paper model's
  recipe does. Each day's own estimation uses only its training days.
* All limits of the ranking study apply: one lot, no market reaction in the reference, no fees, L1 data, one latency
  profile, Nasdaq only, horizons up to 2 minutes.

## 9. Reproduce

```bash
# fit and build the fixed model (cluster tree, data linked read-only)
sbatch -c 16 scripts/rank/slow_job.sh SYM                                   # per stock
RANK_SYMS=... sbatch -c 16 scripts/rank/var_job.sh build m3qdrktv_s r       # params m3qdrktv_s_r
# Part A with the extra arm
RANK_EXTRA=ours_sr=m3qdrktv_s_r RANK_ARMS=real,ours,ours_sr,hqr,qr,pois RANK_SEEDS=1,2,3,4 \
  sbatch --export=ALL -c 16 --array=0-10 scripts/rank/diag_job.sh runs/fix/tasks_ooi.txt res/placeA_ooi 11 place
python scripts/rank/fixtest.py res/placeA_ooi runs/rank/fix_ooi.json ours_sr --exclude BKNG
python scripts/rank/fix_figures.py runs/rank/fix_ooi.json runs/rank/fix_seal.json reports/figures/ranking_fix
```
