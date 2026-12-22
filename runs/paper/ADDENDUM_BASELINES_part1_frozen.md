# Addendum: stronger baselines (written 21 Dec 2026, after the sealed analysis)

The sealed analysis (PREREGISTRATION.md) ran once on 21 Dec 2026 06:28 IST. Reviewers of a simulator paper will ask whether the
baselines were strong enough. This addendum adds stronger ones. **Our model is not changed.** Stronger baselines can only reduce
its margin, so running them on the sealed stocks after the sealed analysis cannot favour it. All results below are reported as
post-hoc, whatever they are. Each part is frozen (hash in `ADDENDUM.sha256`) before any of its runs on a sealed stock.

## Part 1 (frozen before its sealed runs): Hawkes queue-reactive model

* **Model** (`m3`): queue-reactive intensities by book state, the same multi-scale excitation as ours (six kernels, 10 µs to 1 s), and
  order-level cancellation by age with a separate hazard at the best. It is the state-dependent Hawkes family of Wu et al. (2019) and
  Morariu-Patrichi and Pakkanen (2022), with a stronger cancellation model than the published ones. It lacks our queue-sized market
  orders, cancellation multipliers by queue position, distance and price moves, refill and the wide-spread law.
* Same estimator (EM), same leave-one-day-out fits, same days, seeds 1 and 2, same 13 statistics, all 24 sealed stocks and the 24
  development stocks.
* **Test A1:** ours has lower J than the Hawkes queue-reactive model (24 sealed stocks; unit = stock; one-sided Wilcoxon).

## Part 2 (to be frozen after development pilots, before any sealed run): pretrained transformer and optimised agent-based market

* **Transformer event generator.** Decoder-only transformer (rotary positions, context 512 events) with the factorised event heads of
  the recurrent baseline, pretrained on all days of the 24 development stocks, then fine-tuned per sealed stock-era and fold on the
  fold's training days, with early stopping on the last 8 % of each training day. Closed loop as the recurrent baseline.
  Architecture size and training budget are fixed on development data (pretraining validation loss) and recorded in Part 2.
* **Agent-based market, optimised.** ABIDES RMSC04 with an O(n) latency model (one latency per agent instead of a pairwise matrix),
  so that agent counts large enough to reach real order rates fit in memory; a parameter space widened accordingly; and CMA-ES
  instead of random search, run separately on the training half of each fold. Budget, bounds and limits are fixed on development
  pilots and recorded in Part 2.
* **Tests A2, A3:** ours (half fits) has lower J than the transformer (A2) and than the optimised agent-based market (A3), 8 sealed stocks.

Holm's correction over A1–A3. A comparison with fewer than 6 stocks is not confirmed. Missing test runs: as in PREREGISTRATION.md §4.
