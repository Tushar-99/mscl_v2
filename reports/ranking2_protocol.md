# Does the simulator rank execution tactics like the real market? Second test, fresh stocks, strong baselines

Status: FROZEN 2026-12-23 11:01 IST (§10). No fresh-stock data was extracted before the freeze.
First study: `reports/ranking_protocol.md` (its §3–§5 are reused unchanged and only referenced here).

## 1. Question and claim

Claim under test: *on stocks never used in any development step, the simulator orders the 10 execution tactics of
the first study like the real market does, better than each of four strong baselines trained on the same days.*

The baselines are chosen to be the strongest available alternatives of each kind, not straw men:

Our arm (ours) is the model adopted on the development stocks by the rule written before any candidate result
(`runs/rank2/NOTES.md`, 08:13 and 10:50 IST): the paper model plus join multipliers by level age (joins at a new best
are concentrated in its first milliseconds in real order flow), fitted on order flow only, with no fill or cost data.
The paper model itself is a secondary arm.

| Arm | What it is | Why it is a strong baseline |
|---|---|---|
| tfx | Decoder-only transformer over order events (87 M parameters, ALiBi, context 512), pre-trained on 24 other stocks, fine-tuned on the training half of each stock-era; it drives the same matching engine as every other arm and sees the strategy's own orders as tokens, so it reacts to them | the deep generative model family; best size chosen on validation likelihood; fine-tuning improves held-out likelihood on every checked unit |
| hqr | Hawkes queue-reactive: queue-reactive intensities with Hawkes excitation, fitted by EM | the strongest stochastic order-flow model of the first study |
| qr | Queue-reactive (Huang, Lehalle, Rosenbaum 2015) | the standard state-dependent model |
| pois | Zero-intelligence Poisson (Cont, Stoikov, Talreja 2010) | the classic reference |

Practitioner reference (secondary, not a gate): *another real day*, the real ranking of the other half of the stock's
days (`hist`, first study §7 S1).

## 2. Data

* Stocks: the 32 of `runs/rank2/FRESH_STOCKS.md` (fixed 2026-12-23 07:09 IST, hash in `FRESH_STOCKS.sha256`):
  none was used in development, in the paper's sealed test, in the first ranking study or in pre-training the
  transformer.
* Days: the 19 study days of the paper (`days.txt` of the sealed tree): era A 11 days (2019–21), era C 8 days
  (2025–26). Unit = stock-era.
* Eligibility (from `FRESH_STOCKS.md`): a stock enters if it has clean flow tables on all 19 days; stock-eras with a
  median real spread above 200 ticks are reported apart and are not in the primary analysis.
* Extraction with the seal's binaries (`scripts/rank/fresh/extract.sh`), after the freeze.

## 3. Training: two folds for every arm

Each era's days are split into the two fixed folds of the transformer (`abm_calib.folds` = `neural.FOLDS`, alternate
days). Every stochastic arm is estimated on one fold and used on the other (`scripts/rank/foldfit2.py`; same
estimators as the paper pipeline, only the training set differs); the join multipliers of ours are fitted by two
damped indirect-inference steps on simulations of the training days only (`ja_fit.py hfsim/hffit/hfparams`); the
transformer is fine-tuned on the same fold.
So all arms of the primary test see exactly the same training days. Leave-one-day-out fits of the paper model, hqr, qr
and pois (more training data than the transformer gets) are run as a secondary analysis only.

## 4. Tactics and runs

As the first study §3–§4: 10 tactics (cross, join 10/30/120 s, static 30/120 s, behind 30/120 s, improve 30 s,
imbalance 30 s), Q = 100 shares, both sides, 104 entries per stock-day (13 strata, 09:45–15:43, seeded by stock and
day), latency colo_typical, L1 market data, cost = implementation shortfall in bp of the arrival mid. Each run forks
from the real book at the entry time. Seeds 1 and 2 for every simulated arm; the real arm (replay of the actual day
with the strategy injected) has one run per entry.

The transformer arm (`python/mscl_v2/rank/neural_arm.py`, DGX): book at the entry rebuilt from the replay snapshot,
context = the real events before the entry, common random numbers keyed by seed, entry and stock-day, a run that
exceeds max(2000, 4 × the day's event rate × horizon) events stops drawing background flow and is flagged (`capped`).

## 5. Metrics

As the first study §5 (`python/mscl_v2/rank/analyze.py`, part A): per unit ρ (Spearman over the 10 tactics), PDE (bp),
regret, decisive pairs; stock = mean of its units; mean over stocks with a 95 % bootstrap CI (2 000 resamples, seed
0); ours − baseline per stock with a bootstrap CI and a one-sided Wilcoxon signed-rank test, Holm-adjusted over the
four baselines within each metric. Arms are renamed for the analysis: ours_ja_hf → ours, hqr_hf → hqr, qr_hf → qr,
pois_hf → pois; tfx unchanged (`scripts/rank/rank2_eval.py`).

## 6. Decision rule

The claim of §1 holds only if all of the following hold (`analyze.rule` with baselines {tfx, hqr, qr, pois}):

* **P1** mean ρ(ours) has a 95 % CI above 0;
* **P2** ρ(ours) > ρ(b) for each baseline b: Holm p < 0.05 and the CI of the difference above 0;
* **P3** PDE(ours) < PDE(b) for each baseline b: Holm p < 0.05 and the CI of the difference above 0;
* **P4** mean regret(ours) has a 95 % CI below 0.5.

Reported whatever the outcome; a partial pass is reported as such, with the baselines and parts that failed.

### 6b. Second pre-registered hypothesis: learned order flow in the same engine

Written before any fresh-stock data exist, because on the development stocks the transformer arm looked strong on
PDE. H2: *the transformer-driven engine (tfx) orders the tactics better than each parametric arm (ours, hqr, qr,
pois)*. Tested exactly as §6 with tfx in the place of ours: H2 holds on a metric if, for every parametric arm,
Holm p < 0.05 (over the four arms, within the metric) and the bootstrap CI of the difference is above 0; reported
for ρ, PDE and regret (P1-P4 with tfx as the reference). §6 and §6b are reported side by side; neither is
replaced by the other.

## 7. Secondary analyses (descriptive)

1. Another real day (`hist`) vs ours: ρ, PDE, regret differences with CIs.
2. Bias by tactic (simulated − real cost) for every arm; the passive-fill bias of the first study.
3. Tick class: large-tick (median spread ≤ 1.5 ticks) and small-tick units apart.
4. Leave-one-day-out arms (paper model, hqr, qr, pois) against the same real rows; the paper model with two-fold
   fits in the place of ours (the effect of the adopted change).
5. Transformer: share of capped runs, and the primary metrics without capped entries.
6. Book realism J (closed loop, paper definition) of the five two-fold stochastic arms; the transformer's own
   closed-loop J is not run on the fresh stocks (cost), its development-stock J is cited from the paper.
7. Stock-eras with median spread above 200 ticks, apart.

## 8. Missing data

An entry enters only when every arm, seed, tactic and side has a finite cost (first study §5). Missing stock-days
(failed extraction, fit or run) are listed with the reason; a failed run is retried once with the same code.

## 9. Run once

The code tree is hashed at the freeze (`/wd/users/s24124/mscl_v2_fresh/CODE.sha256`, and the DGX files of §10).
The analysis is run once on the complete set; any later analysis is labelled post hoc.

## 10. Freeze record

* Frozen: 2026-12-23 11:01 IST, before any fresh-stock data was extracted.
* Model under test (ours): the paper model plus join multipliers by level age (adopted by the rule of
  `runs/rank2/NOTES.md`, 10:50 IST), two-fold fits; params tag `m3qdrktv_ja_hf`, arm `ours_ja_hf`.
* n65 tree `/wd/users/s24124/mscl_v2_fresh` (code, binaries, day list; hashes in its `CODE.sha256`); DGX side
  (transformer arm, analysis) in `runs/rank2/FREEZE_DGX.sha256`; this file is hashed in both.
* Pipeline: `scripts/rank/fresh/extract.sh` (array 0-18), `nn.sh` and `prep.sh` (array 0-31), DGX
  `tfx_ft_job.sh` (fine-tunes, `runs/rank2/fresh/units.txt`) and `tfx_job.sh` (NNOUT=runs/rank2/fresh/neural,
  SNAP=runs/rank2/fresh/snap, OUT=runs/rank2/fresh/tfx), then `rank2_eval.py` and `rank2_j.py` once.
* Mechanical fixes after the freeze (a crash, a path) are allowed before any result is read and are listed here with
  their time; no change to models, arms, metrics or rules.
* 2026-12-23 14:25 IST (no fresh result produced yet): order of work only. `prep.sh` now runs the arms of the primary
  test first (the cheap part of `confirm prep` = M0 and M1 leave-one-day-out fits and day statistics, two-fold fits,
  join step, tactic runs of real, the two-fold arms and leave-one-day-out qr/pois, moments); the costly rest of
  `confirm prep` (M2/M3 leave-one-day-out fits, excitation, background build), the leave-one-day-out wide law and the
  tactic runs of the leave-one-day-out ours and hqr follow in `prep_loo.sh` into `runs/place_loo`, which
  `rank2_eval.py` merges with `runs/place` (an arm's rows do not depend on the other arms of its call). Reason: the
  account's CPU share on n65 is mostly taken by other work. The moments step is time-limited and retried once (a process
  pool hung once in testing).
* 2026-12-23 14:28 IST (no fresh result yet): the transformer's fine-tunes and tactic runs run inside one job per GPU
  slice (`scripts/rank/fresh/gpu_job.sh`, the same commands as `tfx_ft_job.sh` and `tfx_job.sh`) with readiness guards
  (inputs complete before a fine-tune, checkpoint complete before a run); reason: one job per QOS and no free large
  slice until the evening.
