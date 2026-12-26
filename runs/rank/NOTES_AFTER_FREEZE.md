# Notes after the freeze of the ranking study

Anything written here was added after `runs/rank/FROZEN.sha256` (times IST).

* 2026-12-22 13:14 — confirmation runs launched from the sealed tree n65:/wd/users/s24124/mscl_v2_ranktest (code
  hashes checked against FROZEN.sha256): job 193487 (24 stocks, 456 stock-days, 12 × 16 cores) and job 193488 (BKNG,
  19 stock-days). Outputs res/placeA_seal and res/placeA_bkng. To be analysed once, with
  `python -m mscl_v2.rank.analyze res/placeA_seal OUT --part A`.
* 2026-12-22 15:44 — runs complete (456/456, 19/19, no crash); frozen hashes re-checked OK; single analysis run.
* 2026-12-22 15:51 — result written: reports/ranking_study.md/.pdf, figures reports/figures/ranking_sealed_*. Rule: P1 pass, P2 fail, P3 fail, P4 pass (claim not supported). Figure and report scripts (scripts/rank/figures.py, report_pdf.py) written after the freeze; they only draw and typeset.

## Fix (passive-fill bias; reports/ranking_fix_protocol.md, frozen 2026-12-22 19:49 IST, runs/rank/FIX_FROZEN.sha256)

* 19:49 Protocol and code frozen. Slow-memory fits of the 20 new stocks and the 25 earlier test stocks were
  submitted at about 19:38 with the same code (fits only; nothing reads a tactic cost). Selection made on the
  development data only: `s_r` (J 2.945, PDE 0.37 bp, gap error +0.50 bp).
* 19:55–20:04 Slow-memory fits complete (46 jobs, no errors); `variants.py build m3qdrktv_s r` built 380 + 475
  parameter files; hashes in runs/rank/FIX_PARAMS.sha256 (20:04:52).
* 20:05 Launched: new stocks, job 193932 (11 tasks × 16 cores, arms real, ours, ours_sr, hqr, qr, pois →
  mscl_v2_fix/res/placeA_ooi); earlier test stocks, job 193933 (3 tasks, arm ours_sr → mscl_v2_fixseal/res/placeA_sr).
* 20:12 Book-realism simulations of the new stocks (secondary), jobs 193946–193949, four stock groups
  (`JS_SET=_ooi_g1..4`, merged into `_ooi` before the table).
* 21:49 Runs complete (380/380, 475/475, no failures); code and parameter hashes re-checked OK. Single analysis of the new stocks: scripts/rank/fixtest.py → runs/rank/fix_ooi.json.
* 21:58 Before/after on the earlier test stocks: sealed runs pooled with ours_sr (456 + 19 stock-days); analysed once with fixtest.py → runs/rank/fix_seal.json, fix_bkng.json.
* 21:5x Result (new stocks, single analysis): F1 pass (+0.25 bp, 19/21), F2 pass (+0.13 bp, 21/21), fix confirmed;
  44 % of the gap removed, remaining gap 0.34 bp (CI 0.23–0.46, bias not removed); rank agreement 0.75 → 0.68.
* Bookkeeping found at the analysis (not changed): the protocol says 39 stock-eras, there are 40; the frozen code
  groups FB and META as two tickers (21) where the protocol says 20 instruments. Re-run with FB and META as one
  instrument (scratch script, same functions): F1 18/20, F2 20/20, both pass, 44 % removed. Verdict unchanged.
* The original rule for the paper model on the new stocks, Holm over the three baselines only (the frozen fixtest
  output also counts the fixed model as a baseline): P1 pass, P2 fail, P3 fail (passes vs QR and Poisson), P4 fail
  (regret CI upper 0.516).
* Descriptive, after the result: within-unit spread of tactic costs real 0.23, paper 0.49, fix 0.37 bp; ρ of the
  pooled per-tactic means 0.88 (paper) and 0.89 (fix). Figures (scripts/rank/fix_figures.py) and the report
  (reports/ranking_fix.md) written after the result.
* 22:2x Secondary, book realism on the new stocks (jscreen table, JS_SET=_ooi, 380 stock-days, 40 stock-eras): J paper
  3.132, fix 3.899 (median 2.28 vs 3.22); fix better on 16 of 40. Worse: market-order rates, best sizes, spread
  (too narrow), lag-1 sign ACF, mid changes; better: add/cancel rates, rv, lag-10 ACF. Output
  /var/tmp/s24124/fix/jtable_ooi.txt (copied to runs/rank/fix_jtable_ooi.txt). Report recommendation changed to
  "keep the paper model as default".
