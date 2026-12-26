# Does the simulator rank execution tactics like the real market? Third test: the hybrid engine on new stocks

Status: FROZEN 2026-12-24 14:09 IST (§10). No data of the new stocks was extracted before the freeze.
First study: `reports/ranking_protocol.md`; second test: `reports/ranking2_protocol.md` (its §3–§5 and §8 are reused
unchanged and only referenced here).

## 1. Question and claim

The second test (claim not supported) showed a shared bias: every parametric engine, ours included, makes resting
tactics too cheap, because resting orders fill too often; the transformer arm has about the real fill shares and the
lowest cost error but ranks worse. The third test asks whether one engine that combines the two does better.

Claim under test: *on 16 stocks never used in any development step, the hybrid simulator orders the 10 execution
tactics like the real market does, better than each of the four strong baselines of the second test.*

The hybrid (hyb, `python/mscl_v2/rank/hybrid_arm.py`): our matching engine with our adopted order-flow model
(`m3qdrktv_ja_hf`, the second test's "ours") for limit orders and cancellations, its market orders switched off; the
market orders come from the transformer arm (pre-trained model fine-tuned per stock-era-fold exactly as in the second test), drawn from their cause-specific hazard given
the event history (the strategy's own orders included as tokens), and thinned with one acceptance probability a*.
a* is an order-flow setting (market-order rate), one value for all stocks, fixed on development stocks by the rule
of `runs/rank2/NOTES.md` 2026-12-24 13:27. No fill or cost data enters any fit.

Baselines (as the second test §1): tfx (transformer driving the same engine), hqr (Hawkes queue-reactive), qr
(queue-reactive), pois (zero-intelligence Poisson). Secondary arm: param, our parametric engine alone (the second
test's "ours"), for the effect of the change.

**Precondition.** The test is run only if the hybrid passes the adoption rule of `runs/rank2/NOTES.md` 2026-12-24
13:06 on the development stocks. If it does not, no hybrid run is made on the new stocks, no output of the new stocks
is read, and they stay unseen. Extraction and the CPU arms start before that decision only to save time.

## 2. Data

* Stocks: the 16 of `runs/rank2/FRESH3_STOCKS.md` (hash in `FRESH3_STOCKS.sha256`).
* Days: the 19 study days of the second test (era A 11 days 2019–21, era C 8 days 2025–26). Unit = stock-era.
* Eligibility and stress stocks as the second test §2: clean flow tables on all 19 days; stock-eras with a median real
  spread above 200 ticks are reported apart and are not in the primary analysis.
* Extraction with the second test's binaries (`scripts/rank/fresh3/extract.sh`), after the freeze.

## 3. Training

As the second test §3: every arm is estimated on one fold of each era and used on the other; the transformer is
fine-tuned on the same fold. The hybrid uses, for each held-out day, the same fold's parameters of our model and the
same fold's transformer checkpoint; it has no parameters of its own apart from a*.

## 4. Tactics and runs

As the second test §4: 10 tactics, Q = 100 shares, both sides, 104 entries per stock-day, colo_typical latency, L1
data, cost = implementation shortfall in bp of the arrival mid; seeds 1 and 2; real arm one run per entry.

The hybrid: the book at the entry from the real replay (as the CPU arms), the transformer's context = the real events
before the entry, common random numbers keyed by seed, entry and stock-day; event cap as the transformer arm
(max(2000, 4 × the day's event rate × horizon), then our model's flow only, flagged `capped`).

**Entries.** The hybrid runs every k-th entry; all arms are analysed on the hybrid's entries only. k = 1 if T4 ≤ 120 s,
else k = 2, where T4 = median wall time of the first 20 completed development stock-days of the hybrid (every 4th
entry, 256 slots, small GPU slice); a run-time quantity, read before any development metric. Reason: GPU time before
the DGX /home write deadline (28 Dec 10:37 IST).

## 5. Metrics

As the second test §5 (`python/mscl_v2/rank/analyze.py`, part A), with the arms renamed for the analysis:
hyb → ours, ours_ja_hf → param, hqr_hf → hqr, qr_hf → qr, pois_hf → pois, tfx unchanged
(`scripts/rank/rank3_eval.py`).

## 6. Decision rule

The claim of §1 holds only if all of the following hold (`analyze.rule`, baselines {tfx, hqr, qr, pois}):

* **P1** mean ρ(hyb) has a 95 % CI above 0;
* **P2** ρ(hyb) > ρ(b) for each baseline b: Holm p < 0.05 and the CI of the difference above 0;
* **P3** PDE(hyb) < PDE(b) for each baseline b: Holm p < 0.05 and the CI of the difference above 0;
* **P4** mean regret(hyb) has a 95 % CI below 0.5.

Reported whatever the outcome; a partial pass is reported as such, with the baselines and parts that failed.

### 6b. Second pre-registered hypothesis: the change helps

H3: *the hybrid's cost error is lower than that of our parametric engine alone, without a worse ranking.* Holds if
PDE(hyb) < PDE(param) with one-sided Wilcoxon p < 0.05 and the bootstrap CI of the difference above 0, and mean
ρ(hyb) − ρ(param) ≥ −0.02 (the adoption rule's tolerance). Reported beside §6; neither replaces the other.

## 7. Secondary analyses (descriptive)

1. Bias by tactic (simulated − real cost) of every arm, the passive-fill bias of the second test.
2. Fills: per arm and tactic, the share of resting orders filled fully and passively, and the cost given such a fill.
3. Another real day (`hist`) vs the hybrid.
4. Tick class: large-tick (median spread ≤ 1.5 ticks) and small-tick units apart.
5. Capped runs: share for the hybrid and the transformer, and the primary metrics without such entries.
6. Replication of the second test's claim on the new stocks (param as ours vs tfx, hqr, qr, pois), on the same
   entries.
7. Stock-eras with median spread above 200 ticks, apart.

Not run on the new stocks (cost): closed-loop book realism J of the hybrid.

## 8. Missing data

As the second test §8: an entry enters only when every arm, seed, tactic and side has a finite cost; missing
stock-days are listed with the reason; a failed run is retried once with the same code.

## 9. Run once

The code is hashed at the freeze (n65 tree `/wd/users/s24124/mscl_v2_fresh3/CODE.sha256`; DGX files in
`runs/rank2/FREEZE3_DGX.sha256`). The analysis is run once on the complete set; any later analysis is labelled post hoc.

## 10. Freeze record

* Frozen: 2026-12-24 14:09 IST, before any data of the new stocks was extracted.
* Hybrid code `python/mscl_v2/rank/hybrid_arm.py` as hashed; a* = the value written to `runs/rank2/hyb/ACCEPT` by the
  13:27 rule (`scripts/rank/hyb/calib_eval.py`) before any hybrid run on the new stocks; k by §4.
* n65: `scripts/rank/fresh3/setup.sh` (tree from the second test's frozen tree), `extract.sh` (array 0-18),
  `nn.sh` and `prep.sh` (array 0-15). DGX: `scripts/rank/fresh3/sync.sh`, `gpu_job.sh` (NNOUT=runs/rank2/fresh3/neural),
  then `scripts/rank/rank3_eval.py` once.
* Mechanical fixes after the freeze (a crash, a path) are allowed before any result is read and are listed here with
  their time; no change to models, arms, metrics or rules.
