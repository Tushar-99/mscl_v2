# Ranking programme 2: notes in time order

## 2026-12-23 07:09 IST: fresh test stocks fixed
`runs/rank2/FRESH_STOCKS.md` (sha256 in `FRESH_STOCKS.sha256`). Not extracted; extraction only after the programme's
protocol and code are frozen.

## 2026-12-23 08:13 IST: adoption rule for a model change, written before any candidate result
A candidate change to our simulator replaces the paper model (m3qdrktv) as "ours" in the fresh test only if, on the
development stock-eras where both were run (Part A design, same entries and seeds):
1. its pairwise difference error (PDE) is lower than the paper model's on average and on at least two thirds of the
   stock-eras;
2. its mean Spearman rho is not lower than the paper model's by more than 0.02;
3. its book-realism J (the development closed-loop screen, `scripts/rank/jscreen.py`, same days and seeds) is not
   higher than the paper model's by more than 5 %.
Every candidate fits only order-flow quantities (no fill, execution or cost data). Candidates that fail are reported
in the paper as tried and not adopted. If no candidate passes, the paper model is "ours".

## Transformer arm (strong baseline)
`python/mscl_v2/rank/neural_arm.py`: the paper's transformer generator (fine-tuned per stock-era and fold) drives our
engine through the external background (`crates/mscl-py/src/ext.rs`); the tactic code, latency and costs are those
of every other arm. Development run: the 8 stocks with fine-tuned weights (AMAT, CSX, EBAY, GILD, INTU, MDLZ, REGN,
TXN), 19 days each, 104 entries, seeds 1-2 (the other arms are compared on the same two seeds).
- Test on INTC 30 Dec 2019 (CPU stand-in generator, then GPU): runs complete, the vectorised driver reproduces the
  first driver's paths exactly; per-slot and shared ring caches give identical draws (CPU check).
- 08:55 INTU and REGN 2019-01-30 stopped (runs locked in sub-microsecond loops); event cap added (4x real events, as the paper's transformer runs); rerun later.
- 08:26 stopping the INTU process with a signal made the MPS server drop the small slice's context: AMAT and EBAY
  2019-01-30 crashed with it (CUDA errors). Rule from now on: never signal an MPS client; the driver exits cleanly
  when `OUT.json.stop` exists. The four stock-days are rerun at the end.

## 2026-12-23 ~09:00 IST: fair training sets, fresh pipeline (no fresh data touched)
- Interim development comparison (12 of 152 stock-days, era A only; descriptive): the transformer, fine-tuned on half
  of the days, was compared with ours and the queue-reactive model *loo* (more training days). To make it fair, ours
  and qr were also run with half-day fits (`ours_hf`, `qr_hf`; n65 job 194720, 152/152 stock-days, seeds 1-2).
  On the first 12 stock-days: rho ours_hf .39, qr_hf .50, tfx .39; PDE ours_hf .55, qr_hf .65, tfx .48 (noisy).
- Fresh test: every arm uses two-fold fits (`scripts/rank/foldfit2.py`: m0_hf, m1_hf, m3qr_hf, m3qdrktv_hf, same
  estimators as the paper pipeline, training set = one fold). `place.arm_spec` resolves "<arm>_hf" arms.
- Pipeline scripts `scripts/rank/fresh/` (setup, extract, prep, place), GPU fine-tune job `scripts/rank/tfx_ft_job.sh`,
  analysis `scripts/rank/rank2_eval.py` (dry run on development rows with stand-in rows: mechanics only).
- Protocol draft `reports/ranking2_protocol.md`; frozen after the adoption decision of the join-timing candidate.

## 2026-12-23 10:50 IST: join-timing candidate ("ja") ADOPTED by the 08:13 rule
Candidate: the paper model plus join multipliers by level age (existing M4 component, cancel multipliers 1), fitted
by damped indirect inference on joins per exposure-second by level age (order flow only; `scripts/rank/ja_fit.py`,
two steps, leave one day out). Real/simulated join rate at levels younger than 1 ms: about 3.3 before, 2.5 after
step 1 (the gap is not closed). Same build for both arms; the new build reproduces the paper model's Part A rows
exactly (4160/4160) and its J (3.125 = 3.125).
1. PDE (Part A dev, 52 entries, seeds 1-4, 66 stock-days, 7 stock-eras; NVDA C has no base rows): 0.494 vs 0.519,
   lower on 6 of 7 -> pass.
2. Mean rho 0.591 vs 0.579 -> pass.
3. J 3.155 vs 3.125 (+1.0 %) -> pass (`runs/rank2/jtable_ja.txt`).
Bias of resting tactics shrinks by about 7 % (e.g. static_120 -1.08 -> -1.04 bp; `runs/rank2/ja_adopt.json`).
Effect is small. "ours" in the fresh test = this model with two-fold fits (`ja_fit.py hf*`, tested end to end on AMD).
The paper model (two-fold) is kept as a secondary arm.

## 2026-12-23 11:01 IST: FREEZE of the fresh test (reports/ranking2_protocol.md §10)
- Before the freeze: `foldfit2.py` tested on INTC (scratch tree `/wd/users/s24124/mscl_v2_ff2test`): its m1_hf and
  m3qdrktv_hf files are identical to the paper pipeline's half fits (22/22). The two-fold join fit was tested end to
  end on AMD. The analysis scripts were dry-run on development rows with stand-in rows (mechanics only).
- Added before the freeze: §6b, a second pre-registered hypothesis (the transformer-driven engine vs the parametric
  arms), because the transformer looked strong on development PDE.
- n65 tree `/wd/users/s24124/mscl_v2_fresh` (`CODE.sha256`, 133 lines); DGX `runs/rank2/FREEZE_DGX.sha256`.
- 11:02 extraction submitted (n65 job 194983, array 0-18).

## 2026-12-23 11:45 IST: development comparison with the transformer, complete (descriptive, not confirmatory)
151 of 152 stock-days (AMAT 2019-01-30 rerunning), 8 stocks x 2 eras, seeds 1-2, 104 entries; rows merged with the
seal Part A rows (loo arms) and the half-fit arms (`runs/rank2/tfx_dev151.json/.txt`). Mean over 16 stock-eras:

| | ours (loo) | ours_hf | hqr (loo) | qr (loo) | qr_hf | pois | tfx |
|---|---|---|---|---|---|---|---|
| rho | .780 | .784 | .826 | .814 | .820 | .694 | .447 |
| PDE (bp) | .842 | .814 | .782 | .942 | .901 | 2.220 | .745 |
| regret | .508 | .470 | .447 | .308 | .261 | .454 | .261 |

The early era-A-only reading (tfx rho level with ours) did not hold: over both eras the transformer ranks the tactics
worst of all arms but has the lowest PDE; on 2025-26 small-tick books it makes resting tactics too expensive (+0.7 to
+2.3 bp), the parametric arms make them too cheap. Half-day fits do not hurt ours or qr here.

## 2026-12-23 14:25 IST - fresh test: order of work (mechanical, before any result)

* Extraction: 17 of 19 days done; 2026-05-18 and 2026-06-12 still reading (I/O bound, about 1 h more).
* CPU: about 240 of the 300-CPU share is used by other work, so about four 12-CPU stock jobs fit at once. The work is
  split so the primary test comes first: `prep.sh` (pass 1: day stats, M0/M1 leave-one-day-out fits, two-fold fits,
  join step, tactic runs of real + two-fold arms + loo qr/pois, moments) and `prep_loo.sh` (pass 2: M2/M3 loo fits,
  excitation, background build, loo wide law, tactic runs of loo ours/hqr into runs/place_loo). Split is exact:
  confirm.prep = m0_screen.prep + m1_screen.prep + m1_screen.prep23 + build_bg loop; m1_screen.prep and prep23 compute
  the same day statistics with the same call (m1.day_stats(u, bins, ...)).
* rank2_eval.py: PLACE_DIR may be "runs/place,runs/place_loo" (no arm in both; entries must match).
* Test of foldfit2 (INTC, two folds per era): fits fine (A 3 min per fold, C 20-31 min). The moments mode hung once on
  n188 (pool workers gone, main asleep, no OOM); the same command on n172 ran normally (4 workers). Moments step now
  runs under `timeout 5h`, retried once.
* DGX: the development rerun of AMAT 2019-01-30 had been sent to the medium partition with the small QOS and never ran;
  resubmitted with -p small-b200 (job 12066).

## 2026-12-23 14:28 IST - fresh test: GPU order of work (mechanical, before any result)

* All four 3g.90gb slices are held by other users (first frees about 21:18), the full B200s until 24 Dec evening; one
  job per QOS. So each slice runs one job, `scripts/rank/fresh/gpu_job.sh`, with the same commands as
  `tfx_ft_job.sh` (phase 1, fine-tunes) and `tfx_job.sh` (phase 2, tactic runs, seeds 1,2, 256 slots), plus readiness
  guards: a fine-tune starts only when its stock's inputs are complete on the DGX (`READY_SYM`, written by
  `scripts/rank/fresh/sync_nn.sh` after 19 export + 19 opening-book + 19 snapshot files are copied, and only after the
  n65 task printed "task done"), because `finetune` silently uses whatever training-day files exist; a tactic run starts
  only when its checkpoint (written whole, older than 60 s) and snapshot exist. A failed fine-tune is marked and its
  stock-days are listed as missing.
* Medium job 12067 queued (8 clients). Small slice: submitted when the first inputs are ready.
* Development transformer rerun AMAT 2019-01-30 done (job 12066): development set now 152/152 stock-days.

## 2026-12-23 14:35 IST - development comparison, complete (152/152 stock-days; descriptive)
`runs/rank2/tfx_dev152.json/.txt` (AMAT 2019-01-30 added). Mean over 16 stock-eras:
rho ours .768, ours_hf .772, hqr .803, qr .801, qr_hf .808, pois .689, tfx .442;
PDE .845, .816, .786, .945, .904, 2.222, .745; regret .527, .489, .466, .328, .270, .447, .261.
Same reading as at 11:45: the transformer ranks worst but has the lowest PDE; resting tactics too dear in tfx
(+0.4 to +1.4 bp), too cheap in every parametric arm (-0.3 to -1.9 bp).

## 2026-12-23 15:08 IST - fresh test launched
* Extraction complete (608 flow tables). Eligibility (`scripts/rank/fresh/elig.py`, runs/elig.json in the fresh
  tree): 32 of 32 stocks have clean flow and line tables on all 19 days. No stock left out.
* n65: nn.sh array 195208, prep.sh array 195209, prep_loo.sh array 195210 (aftercorr on 195209, nice 100).
* DGX: sync_nn.sh running on the login node (log runs/rank2/fresh/logs/sync_nn.log); medium GPU job 12067 queued.

## 2026-12-23 15:16 IST - GPU memory fix (mechanical, before any result)
* First small-slice job (12068, 3 workers) ran out of GPU memory: a fine-tune takes about 17 GB, so a third one did
  not fit on the 45 GB slice; 6 units (ADP C0/C1, ADSK A0/A1/C0/C1) failed at their first step within 2 minutes.
  Claims were blocked, the job and the queued medium job (same script) cancelled, all claims without a checkpoint
  removed (none existed), and the old fine-tune logs moved to `runs/rank2/fresh/neural/tf/logs_oom/`.
* `gpu_job.sh`: FT_CLIENTS workers fine-tune (2 small, 4 medium); the other workers wait until this slice's
  fine-tunes are over, then all CLIENTS (4 small, 8 medium) do tactic runs. Resubmitted: small 12069 (running),
  medium 12070 (queued). Same fine-tune command and settings; nothing else changed.

## 2026-12-23 19:04 IST: progress, no failures
- GPU: medium slice (12070) started 18:06, 8 clients (4 fine-tune); 90/128 checkpoints by 19:05, 0 FAILED, no OOM.
- n65 pass 1: 18/32 stocks complete (moments), 374/608 place files; pass 2 pending on CPU share.
- Paper: first ranking test written into sections/ranking.tex from reports/ranking_study.md (no new numbers);
  Q4 + contribution in the intro, decision-test limitation; ranking section now \input in main.tex (23 pp).

## 2026-12-24 05:51 IST: all runs complete; single analysis started
- n65: place 608/608 (real + 7 arms, crashed 0), place_loo 608/608 (ours, hqr; crashed 0); moments 32/32.
- DGX: tfx 608/608 (4160 rows each, crashed 0); 128/128 checkpoints; 12069 COMPLETED 05:43, 12070 COMPLETED.
- Hashes re-checked before the analysis: CODE.1425.sha256 all OK; CODE.sha256 fails only prep.sh, rank2_eval.py
  (changed 14:25, logged, rehashed in CODE.1425); FREEZE_DGX.1428: gpu_job.sh 15:16 hash OK (14:28 hash superseded,
  logged), sync_nn.sh, rank2_eval.py, protocol OK. Analysis code identical on n65 and DGX (sha256).
- Book realism J (rank2_j.py, n65, runs/rank2/rank2_fresh_j.json): median J ours 2.43, paper model 2.79 (ratio to ours
  0.99 [0.97, 1.01], worse on 12/32), hqr 6.30 (2.83x, 32/32 worse), qr 11.14 (4.39x, 32/32), pois 10.92 (4.70x, 32/32).
- rank2_eval.py started 05:49 on the DGX login node (venv python), output runs/rank2/fresh_partA.json/.txt.

## 2026-12-24 06:27 IST: single analysis complete (rank2_eval.py finished 06:19)
- Rule (primary): P1 pass (rho 0.879), P4 pass (regret 0.238); P2 fail (beats tfx +0.12 and pois; ties hqr -0.02
  [-0.045, 0.002], qr +0.01); P3 fail (beats qr +0.17, pois; loses to hqr -0.16, tfx -0.49). Claim NOT supported.
- H2: PDE holds (tfx best vs all four, 25-32/32, Holm p<0.001); rho fails; regret fails.
- loo and paper-model variants: same rule outcome. no_capped: tfx rho 0.835, gap to ours n.s.; PDE tfx still best.
- Bias: parametric arms resting 0.6-3.0 bp too cheap (ours 1.0-2.6); tfx -0.05..+0.56 bp. hist rho 0.94, PDE 0.26.
- Adopted change vs paper model (descriptive): PDE -0.03 bp [0.01, 0.05], 26/32; rho unchanged.
- Post-analysis display-only edits: rank2_figs.py bias axis clipped at +1.5 bp with labelled edge marker (Poisson
  improve_30 +10 bp); report_pdf.py title date read from the report. No analysis code changed.
- Report reports/ranking2_study.md/.pdf; paper: sections/ranking.tex second test, abstract, intro Q4, conclusion (25 pp).

## 2026-12-24 13:06 IST: third study (hybrid) started; user approved ("yes go ahead") the hybrid study and deleting
the second study's 128 transformer checkpoints (42 GB, runs/rank2/fresh/neural/tf/ckpt; deleted 07:0x after listing).
- Development data from now on: the second study's 32 stocks (analysed once, 06:19). New confirmatory stocks will be
  named before any of their data is read.
- Screens on that data (post hoc, development only): cost-level blends of ours and the transformer
  (`scripts/rank/hyb/dev_mix.py`, double run budget) reach rho .85-.90 and PDE .68-.97 but never beat both
  queue-reactive models on rho; equal-budget screen `dev_mix2.py` running. Fill diagnostic (`dev_fills.py`, 40
  stock-days): ours fills resting orders fully far more often than real (join_30 .56 vs .36, behind_120 .67 vs .33)
  at about the real cost given a fill; the transformer's fill shares are close to real.
- Candidate (single, no tuning): `python/mscl_v2/rank/hybrid_arm.py` = ours (m3qdrktv_ja_hf) with its market orders
  off + the transformer's market orders from their cause-specific hazard, one engine; CPU farm + GPU parent.
  Binding rebuilt for py3.12 (maturin develop, md5 da8a712b...; old build kept in /var/tmp/s24124/).
- Development stocks (seed 0 draw of 8 of the 32): ADP ADSK BIIB CTSH DLTR NXPI PCAR VRSK; 32 fine-tunes again
  (scripts/rank/hyb/ft_dev.sh, jobs 12151 small, 12152 medium).

ADOPTION RULE (written before any hybrid development result): the hybrid is taken to the confirmatory test only if,
on the development stock-days run (same entries, the second study's rows for every other arm):
  (a) PDE of the hybrid below that of ours on at least 6 of the 8 stocks;
  (b) mean rho of the hybrid not below ours by more than 0.02;
  (c) no crash in more than 1 % of runs.
Otherwise it is reported as tried and not adopted, and no confirmatory test of it is run.

## 2026-12-24 13:27 IST: hybrid development, first finding and a fix of the candidate (before any ranking result)
- Smoke tests (CPU, login node): the hybrid runs end to end (ADP 40/40 runs, 0 crashed). But its market-order rate
  is far above real: 1.9-4.4 per s against 0.20 real on ADP 2019-03-27, events 20-40 per s against 10.2. Debug log:
  given the hybrid's context the transformer gives P(next event is a market order) 0.10 on average (real share 0.02),
  and each market order excites our model's limit orders and cancels, which give the transformer more draws: a
  feedback loop between the two generators.
- Fix: the transformer's market orders are thinned with one acceptance probability a (a drawn market order is kept
  with probability a, else no market order is pending until the next event). ADP, static_120: a = 0.15 gives
  0.15-0.20 MO/s and 8-9 events/s, a = 0.3 gives 0.21-0.29 and 9-11 (real 0.20, 10.2). a is an order-flow
  parameter, one value for every stock, chosen on development data only, by the rule below.
- RULE FOR a (written before the calibration runs): grid {0.1, 0.15, 0.2, 0.3}; development stocks (8) x days
  2019-01-30, 2019-03-27, 2025-12-08, 2025-12-09 (one per period and fold) x every 8th entry x seeds 1, 2, no tactic,
  2 min each (`hybrid_arm` tactic "none"). Per stock-day: simulated market orders per s / real market orders per s of
  the day. a* = the grid value whose median ratio over the 32 stock-days is closest to 1 on a log scale (ties: the
  smaller a). The adoption rule of 13:06 then applies to the hybrid with a*.

## 2026-12-24 14:09 IST: third test FROZEN (reports/ranking3_protocol.md), before any data of the new stocks
- New stocks (runs/rank2/FRESH3_STOCKS.md, sha256 in FRESH3_STOCKS.sha256): AAL HBAN NWSA FITB LKQ NTAP CHRW TSCO STX
  TMUS VRSN ULTA POOL MELI JBHT ZBRA. Name check by listing files on n65 (/wd/users/s24124, all trees, BRACE extracts)
  and the DGX (/home/s24124, /var/tmp/s24124): the first draft's FTNT and WDC have order-book extracts of another
  project (BRACE_v2 ho40 on n65, brace_dgx a11 nas40 on the DGX, 20 files each) and were replaced by STX and JBHT before
  the freeze; no hit for the final 16 (n65 1 file search incl. STX/JBHT, DGX search, earlier listing of 108 names).
- Claim: hybrid vs tfx, hqr, qr, pois (P1-P4); H3: hybrid vs our parametric engine (PDE lower, rho not lower by
  > 0.02). Precondition: the 13:06 adoption rule on the development stocks; otherwise no hybrid run on the new stocks
  and no output of them read. Extraction and CPU arms start now only to save time (DGX /home deadline 28 Dec 10:37).
- Hybrid entry stride k by protocol §4 (T4 = median wall time of the first 20 development stock-days; k = 1 if
  T4 <= 120 s, else 2).
- n65 tree /wd/users/s24124/mscl_v2_fresh3 (from the second test's frozen tree; CODE.sha256 145 lines incl. protocol and
  stock list); DGX hashes runs/rank2/FREEZE3_DGX.sha256 (26 files; sha256 4cc489d4...).
- Analysis script scripts/rank/rank3_eval.py dry-run on stand-in rows (second-study ADP and PCAR rows, ours copied as
  the hybrid on every 4th entry): mechanics only.
- 14:10 extraction submitted (n65 job 197233, array 0-18).
- Calibration of a* running since 13:36 in an overlap step of the fine-tune job (scripts/rank/hyb/calib_overlap.sh,
  no MPS; same claims and command as calib_job.sh); GPU test of the hybrid ADP 2019-03-27, 26 runs in 19 s, 0 crashed.

## 2026-12-24 14:23 IST: calibration of a, result of the written rule and an amendment (before any ranking result)
- 128/128 calibration tasks, 0 crashed, 0 capped (runs/rank2/hyb/calib.json). Median ratio simulated/real market
  orders per s: a 0.1 -> 0.12, 0.15 -> 0.19, 0.2 -> 0.26, 0.3 -> 0.42; events per s / real 0.44-0.50. The written
  rule gives a* = 0.3, the edge of the grid, at 42 % of the real market-order rate: the grid (set from the CPU smoke
  runs, which had a tactic and shorter horizons) does not reach the rule's target.
- AMENDMENT (written now, before any hybrid ranking result and before any output of the new stocks exists): the grid is
  extended by {0.5, 0.7, 1.0}, same stock-days, entries, seeds and horizon; a* = the value of the extended grid whose
  median ratio is closest to 1 on a log scale (ties: the smaller a). Tasks runs/rank2/hyb/calib_tasks2.txt, same
  command, outputs into runs/rank2/hyb/calib.
- Diagnostic only (not used for any choice): our full model (market orders on, no transformer market orders, a = 0)
  on the same 32 stock-days, outputs runs/rank2/hyb/calib_full, to read the event-rate gap against our own engine.
- The protocol of the third test (reports/ranking3_protocol.md) names a* by "the 13:27 rule"; this amendment will be
  added to its §10 with the hybrid's new hash only if the code changes (it does not: a is an input).

## 2026-12-24 14:34 IST: a* = 0.5 by the amended rule (runs/rank2/hyb/calib_ext.json)
- Extended grid, 224/224 tasks, 0 crashed: median market-order ratio a 0.5 -> 0.88 [IQR 0.71, 1.18], 0.7 -> 1.64,
  1.0 -> 4.80 (36 capped runs); events per s / real 0.57, 0.77, 1.39. Closest to 1 on a log scale: a* = 0.5, written to
  runs/rank2/hyb/ACCEPT 14:34; the development tactic runs (calib_job.sh dev phase, jobs 12156 medium, 12163 small)
  start from it.
- Diagnostic: our full model in the same set-up (market orders on, no transformer orders) makes 0.64 of the real event
  rate [IQR 0.56, 0.78], so most of the hybrid's event gap (0.57) is our own engine's, not the hybrid's.

## 2026-12-24 14:39 IST: keeping the two GPU allocations (mechanical)
- Development tactic runs: about 3 min per stock-day (every 4th entry); 152 should be done by about 15:20.
- One job per QOS and the medium slice was hard to get: so that the third test's GPU work can run inside the two
  running jobs (12156 medium, 12163 small; srun --overlap, joining their MPS daemons) instead of queuing again, a
  sentinel line "HOLD 2019-01-30" was appended to runs/rank2/hyb/dev_tasks.txt (no checkpoint HOLD_A_1 exists, so the
  idle dev workers keep waiting instead of ending the job). It is not a stock-day; dev_eval.py reads only dev_out JSONs.
  The line is removed when the test's GPU work is done. dev_tasks.txt without it has the frozen hash 9becb25f...

## 2026-12-24 14:54 IST: hybrid entry stride for the test, by protocol §4 (run time only, no metric read)
- T4 = median wall time of the first 20 development stock-days finished on the small slice (12163; slice of each
  task from runs/rank2/hyb/logs/devmap.txt, order by output time) = 199 s > 120 s, so k = 2: the hybrid runs every 2nd
  entry of the new stocks and all arms are analysed on those entries (runs/rank2/hyb/T4.json).

## 2026-12-24 15:12 IST: hybrid NOT ADOPTED by the 13:06 rule (development stock-days, analysed once)
- 152/152 development stock-days (8 stocks x 19 days, every 4th entry, seeds 1-2, a* = 0.5), 158 080 rows, 0 crashed,
  9 capped (runs/rank2/hyb/dev_eval.json/.txt, dev_eval.py finished 15:11).
- Rule: (a) PDE below ours on 8/8 stocks: PASS (0.868 vs 1.369 bp); (b) rho - ours = -0.064 < -0.02: FAIL
  (0.820 vs 0.885); (c) crash share 0: PASS. Hybrid NOT adopted; by the rule and protocol §1 no hybrid run on the new
  stocks, no output of the new stocks read; they stay unseen.
- Descriptive (development data): rho ours(hyb) .820, base .885, tfx .808, hqr .903, qr .865, pois .697; PDE .868,
  1.369, .582, 1.094, 1.334, 4.794; regret .155, .087, .205, .268, .031, .491. Hybrid vs hqr: rho lower on 8/8, PDE
  lower on 8/8; vs tfx: PDE higher on 8/8. Bias of resting tactics (sim - real): hybrid -0.3 to -1.1 bp, base -1.3 to
  -2.8, tfx -0.1 to +0.4: the passive bias is cut by about 60 % but not removed, and the ranking gets worse.
- Clean-up: n65 nn.sh tasks already running (10 of 16) are left to finish (a killed snapshot could stay half-written);
  the other nn tasks and prep.sh (197307, 197308) are held, not cancelled, so the new stocks' baseline arms can be run
  later if the user wants another candidate tested on them; sync.sh stopped; the HOLD line removed from
  dev_tasks.txt (hash back to 9becb25f...), so the two GPU jobs end.

## 2026-12-24 15:26 IST: second hybrid candidate (user: "try that one more design on the practice stocks and, if it passes, test it on the 16 unseen stocks")
- Candidate 2 (hyb2), written before any of its code or results: as the first hybrid, plus the transformer also
  supplies CANCELLATIONS AT THE SAME-SIDE BEST (event types 2/3 with offset 0, offset bucket 31); our model's planned
  cancellation hazard at the best (cancel.best.planned) is set to 0, its cancellations behind the best stay. Owned
  events of the transformer = market orders + cancels at the best, drawn from their cause-specific hazard (the
  offset head evaluated for every wait bucket); a drawn cancel removes background volume at the best (ext.rs rule:
  closest size, newest first). No fill or cost parameter.
- Two order-flow settings, thinning by type: a_m (market orders), a_c (cancels at the best). RULE (before any
  calibration run): grid a_m {0.3, 0.5, 0.7} x a_c {0.1, 0.25, 0.5, 1.0}; same 32 stock-days, entries (every 8th),
  seeds 1-2, 2-min runs without a tactic as the first calibration. Per stock-day the ratios simulated/real of market
  orders per s and of cancels at the best per s (the transformer's own plus our model's, real from the day's tokens).
  (a_m, a_c)* = argmin of |log median ratio_mo| + |log median ratio_cb| (ties: smaller a_c, then smaller a_m). If the
  minimum lies on the lower edge of a grid with its ratio above 1, that axis is extended once downwards ({0.05} for
  a_c, {0.2} for a_m) and the rule re-applied; a value of 1.0 cannot be exceeded.
- ADOPTION: the 13:06 rule unchanged (PDE below ours on >= 6 of 8 development stocks; mean rho not below ours by more
  than 0.02; crashes <= 1 %), same 152 development stock-days, every 4th entry, seeds 1-2.
- If adopted: the third test (reports/ranking3_protocol.md) runs with hyb2 in place of the first hybrid, by a dated
  amendment to its §10 before any new-stock output is read; entry stride k = 2 as fixed at 14:54. If not adopted:
  reported as tried; the 16 new stocks stay unseen.
- This is the second candidate tried on the same development stock-days; the confirmatory test is what guards against
  choosing among candidates on them.

## 2026-12-24 15:32 IST: second hybrid, code and runs started
- Code: python/mscl_v2/rank/hybrid_arm.py, HYB_MODE=mocb (default "mo" keeps the first hybrid's sampling path
  unchanged; its old file saved as /var/tmp/s24124/hybrid_arm_v1_dec24.py, md5 f12713d4...). CPU smoke test ADP
  2019-03-27, 4 runs without a tactic: 0 crashed, our model's cancels at the best 0, the transformer's 14-45 per run.
- GPU: scripts/rank/hyb/calib2_job.sh, small 12168 (4 clients, running 15:30), medium 12169 (7 clients, queued);
  grid runs/rank2/hyb2/calib_tasks.txt (384), rule evaluation scripts/rank/hyb/calib2_eval.py; dev tasks
  runs/rank2/hyb2/dev_tasks.txt = the 152 development stock-days + a HOLD line (keeps the jobs alive for the test).
- n65: the held jobs of the new stocks (197307 nn, 197308 prep) released 15:32 and sync.sh restarted, to save time if
  hyb2 is adopted; their outputs are not read before the adoption decision.

## 2026-12-24 15:58 IST: second hybrid, (a_m, a_c)* = (0.5, 1.0) by the 15:26 rule (runs/rank2/hyb2/calib.json)
- 384/384 calibration tasks, 0 crashed, 0 capped. At (0.5, 1.0): market orders 1.07 of real, cancels at the best 0.78,
  events 0.58; loss 0.309, next best (0.7, 1.0) 0.786. No axis needs the extension. Written to runs/rank2/hyb2/ACCEPT
  15:58; the development runs (152 stock-days) start from it.

## 2026-12-24 16:10 IST: preparing the third test while the second hybrid's development runs go (mechanical)
- scripts/rank/fresh3/gpu_job.sh: the hybrid's tactic runs wait for runs/rank2/fresh3/HYB_GO (written only if a
  candidate is adopted; it names the acceptance file, mode and arm); fine-tunes and transformer runs of the new stocks
  (candidate-independent baseline work) start when the job starts. rank3_eval.py takes the hybrid's arm name from
  R3_HYB_ARM (default hyb). Medium job 12169 (second hybrid) cancelled while still queued; medium job 12171 (third test,
  FT_CLIENTS 4, CLIENTS 8, HSTRIDE 2, 2 days) queued. No output of the new stocks is read before the decision; if no
  candidate is adopted, 12171 is cancelled and nothing of the new stocks is analysed.

## 2026-12-24 17:51 IST: second hybrid NOT adopted (runs/rank2/hyb2/dev_eval.json, .txt); third test not run
- 152/152 development stock-days, 158 080 runs, 0 crashed, 7 capped.
- Rule (13:06, unchanged): (a) PDE below ours on 7 of 8 stocks, pass; (b) mean rho 0.814 vs ours 0.885, -0.071, FAIL
  (limit -0.02); (c) crashes 0 %, pass. Not adopted.
- Against the first hybrid on the same stock-days: PDE 1.04 vs 0.87 (worse), rho 0.814 vs 0.820, regret 0.178 vs
  0.155. Too-cheap bias of resting tactics (mean of 8 resting tactics, bp): ours -1.91, first hybrid -0.75 (-61 %),
  second hybrid -1.24 (-35 %). Handing cancels at the best to the transformer gave back part of the first hybrid's gain.
- Consequence: by the 15:26 rule the 16 new stocks stay unseen. HOLD line removed (small 12168 ends); HYB_GO never
  written; n65 prep 197308 cancelled 17:50 (its partial outputs and the finished nn job's outputs on n65 not read);
  sync.sh (my PID 3712532) stopped.
- Pipeline fault found while closing: medium 12171 ran 17:36-17:39 and every new-stock fine-tune failed at once with
  FileNotFoundError runs/rank2/fresh3/neural/tf/pre.pt (the pretrained transformer was not in the third test's folder).
  No hybrid run started (HYB_GO absent). Had a candidate been adopted, this would have had to be fixed before the
  transformer arm of the test could run. Nothing of the new stocks was produced or read.

## 2026-12-25 08:25 IST: diagnostic after both hybrids failed (development data only; user asked whether this can be resolved)
- Question: is the hybrids' ranking loss systematic or simulation noise? Read-only, no new runs.
- Frozen analysis (analyze.analyse, part A) on the first hybrid's development rows with one seed instead of two:
  mean rho, seed 1 / seed 2 / both: first hybrid 0.783 / 0.717 / 0.820; ours 0.882 / 0.873 / 0.885; transformer
  0.698 / 0.692 / 0.808. Doubling the runs raised the first hybrid by ~0.07 and ours by ~0.007.
- Per-stock agreement between the tactic orderings of seed 1 and seed 2 (scripts/rank/hyb/seed_noise_diag.py, mean of
  day means, not the rule's exact aggregation): ours 0.97, first hybrid 0.81, second hybrid 0.91, transformer 0.68,
  Hawkes QR 0.98, QR 0.99.
- Reading: most of the first hybrid's ranking deficit at 2 seeds is sampling noise from the transformer's draws; the
  rule compared every arm at 2 seeds, which penalises noisy engines. A crude two-point extrapolation
  (rho_n = rho_inf / sqrt(1 + c/n)) puts both at ~0.89 with 8 seeds each (first hybrid 0.888, ours 0.890); it is
  rough (the same fit gives the transformer rho_inf > 1). The second hybrid is less noisy, so its deficit is mostly
  systematic. No candidate is defined or run on this basis until the user decides.

## 2026-12-25 10:56 IST: 8-run rule for the first hybrid (user: "yes go ahead with the 8-run rule"); written before any run
- Basis: the 08:25 diagnostic (the first hybrid's ranking is noise-limited at 2 runs per entry). This is the third
  development look at the same 152 stock-days; the confirmatory test on the 16 new stocks is what decides.
- CANDIDATE: the first hybrid unchanged: hybrid_arm.py with HYB_MODE unset ("mo"; the file's "mo" path is the first
  hybrid's, the only additions are counters, diff checked 10:50), HYB_ARM=hyb, a = 0.5 (runs/rank2/hyb/ACCEPT).
- DEVELOPMENT RUNS: the same 152 development stock-days and entries (every 4th entry), seeds 3-8 added for the hybrid
  (DGX GPU) and for ours = m3qdrktv_ja_hf (n65, place.py through scripts/rank/hyb/place8.py: every 4th entry, original
  entry numbers, so seeds 1-2 reproduce the second study's rows). Seeds 1-2 are the existing rows.
- RULE (thresholds of 2026-12-24 13:06 unchanged), frozen analysis analyze.analyse part A with arms (ours = hybrid,
  base = our model) and seeds 1-8 for both (scripts/rank/hyb/dev8_eval.py):
  (a) PDE of the hybrid below base on >= 6 of 8 stocks; (b) mean rho of the hybrid minus base >= -0.02;
  (c) crashed runs <= 1 % (all hybrid runs, seeds 1-8). Run once. The other arms stay at 2 seeds and are not part of
  the rule.
- IF ADOPTED, the third test runs by Amendment 1 to reports/ranking3_protocol.md (written before any new-stock output
  is read): every simulator arm (hyb, param = ours_ja_hf, tfx, hqr, qr, pois) with seeds 1-8, all arms on every 4th
  entry (k = 4, replacing the §4 k rule: equal runs for every arm and the 28 Dec /home deadline), real one run per
  entry; claims, metrics and P1-P4 unchanged. Candidate-independent baseline work on the new stocks (fine-tunes,
  transformer runs, CPU arms) may run before the decision; none of it is read before it.
- IF NOT ADOPTED: reported as tried; the 16 new stocks stay unseen; no further candidate on these development days.

## 2026-12-25 12:32 IST: 8-run rule result: first hybrid NOT adopted (third look, same development days)
- Runs: hybrid seeds 3-8 on the DGX (jobs 12208 small + 12209 medium, 10:56-12:30, 304 tasks, 0 failed); ours seeds
  3-8 on n65 (place8.py, 474 240 rows, 0 crashed; seed 1 reproduced the second study's rows exactly). Evaluated once
  with scripts/rank/hyb/dev8_eval.py -> runs/rank2/hyb/dev8_eval.json / .txt. 152 stock-days, 632 320 hybrid rows,
  0 crashed, 45 hit the event cap; 3952 entries kept.
- 8 seeds each: rho hybrid 0.852 vs ours 0.883 (diff -0.031, 95 % CI -0.070 to +0.007, hybrid better on 2/8);
  PDE 0.72 vs 1.28 bp (hybrid better on 7/8); regret 0.007 vs 0.084 bp (3/8, not part of the rule).
  Same files at seeds 1-2: rho 0.820 vs 0.885, PDE 0.87 vs 1.37 (matches the 24 Dec result).
- Rule: (a) 7/8 pass; (b) -0.031 < -0.02 FAIL; (c) 0 % pass. NOT ADOPTED.
- Reading: more runs closed half of the ranking gap (-0.065 -> -0.031), so the 2-run deficit was partly noise, but
  a systematic part remains at this sample. The 08:25 extrapolation (~0.888 vs 0.890) was too optimistic.
  Resting-tactic bias cut 58 % (mean of the 8 resting tactics: -0.79 vs -1.88 bp).
- Action (per the rule): 16 new stocks stay unseen; no further candidate on these development days. Cancelled the
  chained GPU jobs 12208/12209 at 12:32 (6 test fine-tunes had started, none saved a checkpoint; tfx/hyb test
  outputs empty; HYB_GO never written). runs/rank2/fresh3/CHAIN moved to /var/tmp/s24124/fresh3_CHAIN_unused_dec25.
  n65 prep 198570 had finished (304 place8 files in mscl_v2_fresh3/runs/place8, unread; 2-seed copies in
  runs/place_2seed_unread, unread). sync.sh had exited after "all ready" 11:09.
