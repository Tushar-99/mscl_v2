# Confirmation study: notes after the freeze (written before any result was read)

The pre-registration (`PREREGISTRATION.md`, sha256 in `prereg.sha256`) is unchanged. Everything below was added
after it was frozen and before any confirmation result existed; none of it changes the primary analysis
(`confirm.analyze`, unchanged).

* **2026-12-10 13:23 IST, known caveat of the OOI agent test (J-agents).** The agents of a fold are calibrated
  on its calibration days with each day's leave-one-day-out background, and those backgrounds were fitted on the other
  days of the stock-era, test days included. This mild second-order leak was found in the development audit and is
  inherited unchanged by the frozen recipe. The out-of-time test is free of it (16–18 Dec 2025 were never in any
  fit), so the OOT J-agents test is the clean one; the report states this.
* **2026-12-10 13:23 IST, secondary EXP-5 on the OOT days (named in §4, "if compute allows").**
  `exp/exp5.py` gained the OOT days (EXP5_DAYS=oot) and EXP5_OOT_FOLD (which era-C agent fold to use; neither
  contains the OOT days). Both folds are run and reported separately; the background-only arm is shared. Same
  binary (exp5_m7) and selection as Stage 8 increment 8. Analysis: `exp5 analyze` unchanged, per fold. With only 3
  days per stock, each cell needs all 3 days evaluated (MIN_DAYS = 3), as written.
* **2026-12-10 13:23 IST, exploratory out-of-venue summary.** `exp/venues.py` (new) summarises the
  integrity reports of the BX/PSX replays (`scripts/cluster/n65_venues.sh`): clean replays, FIFO share, next to
  Nasdaq's on the same symbol-days.
* **2026-12-10 13:23 IST, sensitivity (exploratory).** `exp/confirm_extra.py` (new): per-moment errors,
  leave-one-moment-out J, a robust J (median |z|) and one unit per instrument. Not used to confirm any claim.
* **2026-12-10 13:45 IST, prediction for the venue check (written while the BX/PSX replays run, before any
  venue result was read).** PSX allocated executions among same-price displayed orders pro rata by size
  ("Price Setter Pro Rata") until 1 Nov 2019 and by price/time from then on (Nasdaq, "TradeTalks: Nasdaq PSX is the
  most unique equity exchange", editor's note of 6 Nov 2019; Federal Register 2020-07653, Nasdaq PHLX filing:
  "Prior to November 1, 2019, the Exchange executed Orders in accordance with the Pro Rata Execution algorithm").
  Our venue days straddle the change: six PSX days before it (30 Jan, 27 Mar, 30 May, 30 Jul, 30 Aug, 30 Oct 2019)
  and two after (30 Dec 2019, 30 Jan 2020). Prediction: the FIFO share of PSX is clearly lower than BX's and Nasdaq's
  on the six pro-rata days and close to them on the two price/time days; BX (price/time throughout) is close to
  Nasdaq on all eight. If so, the FIFO-share check detects an allocation rule it was not told about, and it shows
  that our FIFO engine is the right one for Nasdaq and BX but would have been wrong for PSX before Nov 2019.
* **2026-12-10 13:50 IST, environment fix (analysis only).** The frozen `confirm.analyze` imports scipy
  (Wilcoxon, binomial tests), which was not installed in the project environment on n65 (nor locally), so the
  analysis would have crashed. Fixed without touching the code: `pip install --no-deps scipy` (1.18.1) into
  `/wd/users/s24124/mscl_v2/.venv`; numpy stays 2.5.5 and nothing used by fits or simulations changed (the package
  list before is in `logs/pip_freeze_before_scipy.txt` on n65).
* **2026-12-10 15:28 IST, blind smoke test of the analysis code.** `confirm analyze` and
  `confirm_extra` were run once on the partial results (prep of 16 of 21 instruments, 12 of 78 calibrations) only to
  check that they run end to end: stdout to /dev/null, outputs written to a temporary directory and deleted unread;
  only the exit codes (0, 0) were looked at. No code was changed.

## 10 Dec 2026, 17:16 IST: scheduling only

The pending tasks of the secondary EXP-5 OOT arrays (183411, 183412) were put on hold (`scontrol hold`) so that the
remaining calibration tasks of the primary analysis get the user's 300-CPU quota first; running EXP-5 tasks were not
touched. They are released automatically once no calibration task is pending. No setting, input or seed changes.

## 10 Dec 2026, 17:40–18:00 IST: scheduling only (user asked to use the DGX as well)

No setting, input, seed, code or analysis changes; only where and with how many CPUs the frozen commands run.

- **DGX (dgx-b200, Intel Xeon Platinum 8570).** A tree `/home/s24124/mscl_v2_dgx` holds byte-identical copies of the n65
  code (`python/`, MD5 of confirm.py / abm_calib.py / common.py checked), the same static binary `bin/flow-sim-m7`
  (SHA-256 326b9760…; run from a node-local copy because exec from the NFS-written /home copy failed with ETXTBSY) and
  only the input files the runs read (explicit file lists; same numpy 2.5.5 / numba 0.68.1 / pyarrow 26.0.1, Python
  3.12 vs 3.13 on n65). **Reproduction check:** the n65 simulation m3qdrkt, ADBE, 2025-12-08, seed 1 rerun on the DGX
  gives identical moments (all 13 equal as floats), 11 s vs 44 s on n65.
- `confirm oot-sims` for NVDA (DGX job 11244, 12 CPUs) and ADBE, CMCSA, COST, CSCO, EA, META, PEP (11245, 6 CPUs);
  their n65 array tasks 183322_{3,5,8,9,10,11,13,17} are held and are run (they skip existing outputs) only if the DGX
  jobs fail. Outputs are copied into the n65 tree with `rsync --ignore-existing` (nothing on n65 is overwritten).
- n65: the not-yet-started `oot-sims` tasks were cancelled and resubmitted with 24 instead of 8 CPUs (same script,
  same array index; `--jobs` only sets the process-pool width and results are collected in task order), each with a
  dependency on its own era-C calibrations instead of on all calibrations: 183452–183467.
- The held secondary EXP-5 OOT tasks stay held until the primary `oot-sims` have started (released by hand).
- A DGX rerun of the n65 calibration EA era C fold 0 is compared byte-for-byte with the n65 result; only if identical
  is the DGX calibration of TSLA era C fold 0 (n65 task 183237_19 on a slow node: 13 min per generation) used, with
  the n65 task cancelled before the copy. Otherwise the DGX result is discarded.

## 10 Dec 2026, 18:15 IST: DGX calibration check passed; AVGO moved instead of TSLA (scheduling only)

- **Check:** the n65 calibration EA era C fold 0 (labc, m3qdrkt, wide bounds, pop 8, gens 16) rerun on the DGX
  (6 CPUs instead of 16) gives an identical `calibration.json` (whole file equal, including the history of every
  generation; objective 10.71629461965708 on both). Its evaluation statistics (16 pickles, FULL and BG, 4 test days x 2
  seeds) are identical in content; the only field that differs is `summary.seconds`, the simulator's wall-clock time.
  DGX calibrations therefore give the results n65 gives.
- Projections at 18:12 put AVGO era C (both folds, ~11 min per generation on n65) last, not TSLA (fold 0 now
  12 min per generation, ~20:15). AVGO fold 1 goes to the DGX medium slot after NVDA's `oot-sims` (job submitted by
  `handover2.sh`), AVGO fold 0 to the DGX full slot (job 11253, starts when the partition frees, ~19:20). The n65
  tasks 183238_3 / 183237_3 keep running until a DGX result is complete; then the n65 task is cancelled before its
  outputs (calibration.json + evaluation statistics) are copied in, so nothing is written twice.
- 18:17: the idle DGX small slot (6 CPUs) also runs TSLA era C fold 0 (n65 task 183237_19 stays the fallback until the
  DGX result is complete; same cancel-then-copy rule).
- 18:30: measured DGX speed for these calibrations is ~2x n65 per core (AVGO fold 0: ~5 min per generation on 24
  CPUs), not ~4x as for the single simulations. Kept: AVGO fold 0 on the DGX full slot (job 11253, ~19:45 vs ~20:25 on
  n65). Cancelled, never used: TSLA fold 0 on 6 CPUs (11254, no generation finished in 10 min) and AVGO fold 1 on 12
  CPUs (11257, still pending; n65's task is faster). TSLA fold 0, AVGO fold 1 and all other calibrations finish on n65.
- 20:00: DGX job 11253 (AVGO era C fold 0) completed in 1 h 41 min; `adopt.sh` held AVGO's `oot-sims` (183457),
  cancelled the n65 task 183237_3 (at generation 15 of 16) at 20:00:31, copied the DGX calibration.json and its 16
  evaluation statistics in at 20:00:48 and released 183457 (running from 20:01). Scheduling only; same code and seeds.

## 10 Dec 2026, 21:00 IST: every primary task has finished; the primary analysis runs now

- 20:46 n65 task 183237_19 (TSLA era C fold 0) completed; 20:58 its `oot-sims` 183466_23 completed. Every primary task
  (fits, background simulations, calibrations, evaluations, later-day ingest, fits and closed-loop moments) has
  finished: 148 completed, plus 183237_3 cancelled when the identical-procedure DGX result for AVGO was adopted (20:00).
  Check before the analysis: all 24 later-day instruments have 48 of 48 later-day moment files (8 arms x 3 days x 2
  seeds). The 8 held fallback tasks 183322_{3,5,8,9,10,11,13,17} are no longer needed (their DGX outputs are complete)
  and were cancelled without running.
- As pre-registered ("on 11 Dec 2026 at 12:00 IST, or earlier if every task has finished"), the primary analysis
  `python -m mscl_v2.exp.confirm analyze runs/confirm/results` runs now, once, with the frozen code; then the
  exploratory sensitivity `confirm_extra`. No result of either had been read before this entry.
- The secondary fills on the later days (183411, 183412) are still running; they are analysed and reported separately
  when they finish and do not enter the primary tests.
