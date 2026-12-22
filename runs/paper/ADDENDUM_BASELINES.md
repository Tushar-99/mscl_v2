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

## Part 2a (frozen 21 Dec 2026, after the development pilot and before any sealed run): ABIDES tuned by CMA-ES

Part 2 is frozen in two pieces, each before its own sealed runs: 2a (agent-based) here, 2b (transformer) below when its pilot is done.

* **Code** (hashes in `ADDENDUM.sha256`): `python/mscl_v2/baselines/abides_v3.py` (simulation), `scripts/paper/abides_cma.py`
  (search and test), `scripts/paper/ab3.sh` (job), `scripts/paper/addendum.py` (analysis).
* **Model.** ABIDES RMSC04 with the agents, oracle scaling, 13 statistics and test protocol of the random search. The pairwise
  latency matrix is replaced by the same Seattle-New York line model with one position per agent; the latency of every message
  to or from the exchange is unchanged; memory is O(n).
* **Space** (twelve parameters, log scale): noise agents 500-100,000; value agents 10-2,000; value-agent arrivals in all
  0.05-50 per second; fundamental volatility x0.1-50; value agents' mean-reversion appraisal x0.01-100; market makers'
  participation 0.002-0.5, ticks 2-40, wake-up 1-120 s, level spacing 0.5-10, spread alpha 0.05-0.95, backstop 1-50,000;
  momentum agents 1-200.
* **Search.** (mu/mu_w, lambda)-CMA-ES (Hansen 2016) on the unit cube, lambda = 12, 10 generations, sigma0 = 0.2, separately on
  the training half of each fold, started from the configuration the random search chose for that fold: 121 simulations per
  fold, 242 per stock-era (random search: 128 per stock-era). Objective: the random search's selection rule (J on the fold's
  training days of one run at the stock-era's mean price). A run that fails, exceeds 12 GB of address space or 40 minutes ranks
  last. Chosen: the lowest training J among all runs of the fold.
* **Test.** The chosen configuration at each test day's opening price, seeds 1 and 2, as the random search.
* **Development pilot** (AMD 2019-21 and NVDA 2025-26, fold 0, first generation): 22 of the 24 simulations (and both starting
  points) finished in 8 s to 5 min with 13k to 1.2M book rows; the other two, the same configuration in both units (value agents
  arriving 16 times a second, market makers waking every second), were still growing past 10 GB after 21 minutes. The pilot continues in the development tree
  and is reported, whatever it shows, but no setting above will be changed because of it.
* **Test A3** as stated in Part 2: 8 sealed stocks (CSX, EBAY, MDLZ, GILD, AMAT, TXN, REGN, INTU), unit = stock, one-sided
  Wilcoxon, Holm over A1-A3.

## Part 2b (frozen 21 Dec 2026 09:20 IST, after the development pilot and before any sealed run): pretrained transformer

* **Code** (hashes in `ADDENDUM.sha256`): `python/mscl_v2/baselines/neural_tf.py` (model, pretraining, fine-tuning, closed loop),
  `python/mscl_v2/baselines/nn_pre.py` (corpus), `data/neural/tf_worker.sh` (job); `neural.py` (book, opening, statistics) is
  the frozen file of the recurrent baseline, unchanged. Analysis: `scripts/paper/addendum.py` (frozen in Part 2a).
* **Change to the Part 2 draft**, decided on development data: ALiBi linear position biases (Press et al. 2022) instead of
  rotary positions, so that the closed loop keeps a fixed ring-buffer cache of the last 512 events without absolute positions.
* **Model.** Decoder-only, pre-norm RMSNorm, SwiGLU feed-forward, ALiBi, context 512 events. Inputs and factorised heads as the
  recurrent baseline (72 waiting-time classes, 6 types, distance, size; each head conditioned on the earlier choices).
* **Pretraining.** Corpus: every day of the 24 development stocks (FB and META as one company, 25 tickers), 64 evenly spaced
  blocks of 4096 events per day, 119.5 M events; 2 of 64 blocks per day held out. No sealed stock is read. AdamW (0.9, 0.95),
  weight decay 0.05, 12,000 steps of 96 windows, peak learning rate 6e-4 (s) / 4e-4 (l), warm-up then cosine decay to a tenth
  of the peak, gradient clipping at 1, bfloat16; evaluation every 500 steps, stop after 4 evaluations without improvement, best
  checkpoint kept. Two sizes: s (width 512, 8 layers, 8 heads, 26.0 M parameters) and l (768, 12, 12, 87.2 M). The size with
  the lower held-out loss is the baseline: **l** (held-out loss 5.0813 nats per event; s: 5.1952).
* **Fine-tuning** per sealed stock-era and fold on the fold's training days (the halves of the recurrent baseline and of our
  half fits), last 8 % of each training day for validation. The pretrained weights are evaluated first and kept if no
  fine-tuned checkpoint beats them. AdamW, learning rate 5e-5 after 50 warm-up steps, constant, batches of 64, up to 4,000
  steps, evaluation every 100 steps, stop after 6 evaluations without improvement, best checkpoint kept. (First pilot, on
  development stocks: with 2e-4 and evaluation every 200 steps the validation loss of the 2019-21 pilot units rose from the
  first evaluation on; these settings were chosen on that evidence before any sealed run.)
* **Closed loop** as the recurrent baseline: same order-level book and opening book, seeds 1 and 2, the fold's test days; a run
  that has not reached 15:45 within four times the real day's number of events is incomplete (PREREGISTRATION.md §4).
* **Development pilot** (functional check only: the corpus contains these days, so its error is optimistic). INTC 2019-21,
  fold 0: all 10 runs reached 15:45 (0.63-0.71 M events per run, 2.5 ms per step for 10 runs); J on its 5 test days 1.46 (our
  half fit 1.03, recurrent baseline 10.2). Still running: AMD 2019-21 fold 0 (one of its 10 runs at a 14-tick spread with the
  clock at 0.4 h after 400,000 events), MSFT 2019-21 fold 1, INTC 2025-26 fold 1. They are reported whatever they show; no
  setting above will be changed because of them.
* **Test A2** as stated in Part 2: 8 sealed stocks, unit = stock, one-sided Wilcoxon, Holm over A1-A3.
