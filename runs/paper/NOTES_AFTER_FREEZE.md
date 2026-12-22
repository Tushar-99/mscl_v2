# Changes after the freeze (19 Dec 2026, 16:49:46 IST)

1. 19 Dec, ~17:19. The fits were allowed to start before the extraction of 16–18 Dec had finished (a job dependency was lifted). All 19 study days
   of every sealed stock were complete at that time. No code changed.
2. 20 Dec, 22:40. **Defect in the agent-based baseline, repaired.** ABIDES names its log directory after the current second. Two runs that ended in the
   same second collided and the second one crashed (`FileExistsError`). 42 of 608 test runs and a few search configurations were lost this way.
   Every run now has its own temporary directory (`abides_v2.py`, function `run`). Only missing runs are repeated, with identical settings and seeds;
   finished files are kept. Configurations that exceed 9 GB stay unusable, as frozen. Found from the job logs, before the sealed analysis was run and
   before any comparison on the sealed stocks was looked at. Our model is not affected.
3. 21 Dec, 06:30. Two rerun tasks (TXN 2025–26, REGN 2025–26) landed on nodes with 22 GB free, so they ran one process and spent 7.7 h retrying
   configurations that exceed 9 GB. They were stopped and only the test step was run (`abs_testonly.sh`). Their missing configurations are the same
   33 that exceed 9 GB in every other stock-era, so the search result is unchanged.

## 4. Stronger baselines after the sealed analysis (21 Dec 2026)
After the sealed analysis, three stronger baselines were added under `ADDENDUM_BASELINES.md` (Part 1 frozen 06:48, Part 2a 07:50,
Part 2b before the transformer's sealed runs). Our model is unchanged; all comparisons are post hoc.
* The shared file system of the cluster stopped responding for some minutes at about 07:10. Tasks that read files at that moment
  failed with "Transport endpoint is not connected" or "No module named encodings": five exports of the transformer's pretraining
  corpus (NVDA, FB, GOOG, MU, NFLX) and five development runs of the Hawkes queue-reactive baseline (CSCO, GOOG, MU, NFLX, PEP).
  They were resubmitted unchanged. No sealed run was affected (all 25 sealed Hawkes tasks completed).
* Hawkes queue-reactive, sealed (test A1, analysis run at about 07:37): ours better on 23 of 24 stocks, error ratio 2.3 [1.9, 3.1], p < 0.001.
* Agent-based searches (Part 2a), scheduling only: the cluster allows 50 running jobs per user and another session held 37, so at
  08:09 the 20 sealed folds that had not started (GILD, AMAT, TXN, REGN, INTU) were cancelled while pending and resubmitted as
  10 jobs of two folds each (`scripts/paper/ab3pair.sh`), each fold running the frozen `abides_cma.py` with the same settings.
  A submission error briefly queued MDLZ 2025-26 a second time; it was cancelled before it started.
* Development Hawkes reruns: the first resubmission (07:31) lacked the simulator path that the original submission had set and
  failed at once (file not found); resubmitted at 08:00 with the binary of the original submission (`bin/flow-sim-a`, identical
  hash to the frozen sealed binary).
* Transformer (Part 2b frozen 09:20; 32 sealed units queued 09:21 behind the development pilot). At 09:23 two pilot units were
  stopped to free the GPU for the sealed units, and moved to the end of the queue: AMD 2019-21 fold 0 (after 800,000 events
  nine of its ten runs were at about 3.5 h of the 6 h day; the tenth was at 0.5 h with a 35-tick spread, which would keep the
  batch running to the cap of four times the real events, about 6 h more) and INTC 2025-26 fold 1 (after 200,000 events its
  eight runs were at 0.07-0.10 h, i.e. events about eight times too frequent for the real day's 1.8 M). Scheduling only: no
  setting changed. They will be rerun after the sealed units and reported in full.
* Transformer, sealed (test A2): all 32 units finished at 12:04 (31 with every run complete; INTU 2019-21 fold 1 left 6 of 12
  runs incomplete, so INTU 2019-21 is dropped from A2 as frozen). The frozen analysis (`addendum.py seal`, hashes checked in the
  sealed tree) was run at 12:05, while 7 of the 32 agent-based folds were still searching; A3 in that output is partial and is
  not reported. The final output is the run after the last agent-based fold, with Holm over A1-A3.
* Development pilots, reported as frozen: transformer INTC 2019-21 fold 0 J 1.46 (ours 1.03, recurrent 10.2) and MSFT 2019-21
  fold 1 J 3.80 (ours 1.17, recurrent 4.31), all runs complete; AMD 2019-21 fold 0 and INTC 2025-26 fold 1 rerun after the
  sealed units (below). ABIDES-CMA AMD 2019-21 fold 0: training J 2.91 (random search 3.43), test J 11.2 (random search 4.45);
  NVDA 2025-26 fold 0: training 12.63 (12.64), test 12.0 (18.2).
* Agent-based searches, scheduling only: the paired jobs ran two simulations per fold at a time (memory split between the two
  folds), so a generation of the slow AMAT folds took up to two hours. At 12:37 the three pair jobs still running (GILD 2025-26,
  AMAT 2019-21, AMAT 2025-26) were cancelled and their four unfinished folds (GILD 2025-26 fold 0, AMAT 2019-21 fold 0, AMAT
  2025-26 folds 0 and 1) resubmitted one per job with the frozen `ab3.sh` on idle nodes with more memory (12 simulations at a
  time). The frozen `abides_cma.py` resumes from the state saved after the last finished generation: the same candidates and
  seeds are drawn, finished simulations are kept, and only the simulations that had not finished are run again. No
  simulation was marked failed by the cancellation. Settings unchanged.
* Error in the 12:37 rescheduling: AMAT 2019-21 fold 1 had finished its search and was in its test step when its pair job was
  cancelled; it was not resubmitted, so 2 of its 12 test runs (2020-01-30 and 2021-08-13, seed 2) were missing. The final
  analysis run at 15:13 therefore lacked AMAT 2019-21 for A3. The two runs were made at 15:15 with the frozen test step
  (`MODE=test`, same chosen configuration, same seeds; finished runs kept), and the analysis was run again; the 15:13 output
  is superseded and not reported. No setting changed.
* Final analysis of the added baselines (`addendum.py seal`, 15:20, all runs present; `paper/data/addendum_seal.json`):
  A1 Hawkes queue-reactive: ours better on 23 of 24 stocks, ratio 2.3 [1.9, 3.1], Holm p < 0.001.
  A2 pretrained transformer: 8 of 8, ratio 2.4 [1.7, 3.4], Holm p 0.008 (INTU 2019-21 dropped: incomplete runs).
  A3 ABIDES tuned by CMA-ES: 8 of 8, ratio 12.6 [4.0, 20.1], Holm p 0.008 (all 16 stock-eras).
* The two transformer pilot units rerun after the sealed units (AMD 2019-21 fold 0, INTC 2025-26 fold 1) repeat what was seen
  before they were stopped: at 3.2 M events one AMD run had a 1,238-tick spread at 1.4 h while the other nine had finished, and
  the INTC runs were at about 1.9 h of the 6 h day. Both will end at the cap as incomplete. The GPU workers stop after them.
