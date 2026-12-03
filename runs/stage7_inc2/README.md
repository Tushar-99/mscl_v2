# Stage 7 increment 2: run outputs

Small summaries only. The flow tables, fitted parameters and per-day statistics they come from are derived from
licensed ITCH data and stay in `data/` (gitignored) here and on n65 (`/wd/users/s24124/mscl_v2/data/flow/`).

| File | Content | Produced by |
|---|---|---|
| `flow_extract_summary.json` | Totals and per symbol-day counts of the re-extracted flow tables (all 491 real symbol-days; identical counts to increment 1) | `scripts/cluster/aggregate_flow.py` after `n65_flow_extract.sh` (array 174385) and the redo of 58 symbol-days lost on node n76 (`n65_flow_extract_list.sh` with `scripts/cluster/flowx_redo.txt`, array 174437) |
| `screen_tasks.txt` | The 320 closed-loop runs of the screen ("MODEL SYM DATE SEED"; the 16 runs of the early-close 28 Nov 2025 are not used: M1 has no fit for it) | generated locally |
| `m1_screen.json`, `m1_screen.log` | Per stock and era: R2R bands of 13 metrics; for M0 and M1 the per-day distances, pass counts, binomial p-values, median ρ and diagnostics; M1's closed-loop diagnostics per day (state occupation, generated vs expected counts, hidden shares); real-day counts; the held-out likelihood M1 vs M0 per component (mean, day-bootstrap 95 % interval); fit diagnostics | `python -m mscl_v2.exp.m1_screen report` after arrays 174529 (prep), 174530 + 174878 (M0 runs), 174873 (M1 runs) |
| `m1_recovery.json`, `m1_recovery.log` | M1 synthetic recovery: per truth (INTC fit, AMD fit, INTC react) and parameter group, coverage of the 90 % bootstrap intervals (also per parameter), relative bias, RMSE | `python -m mscl_v2.exp.m1_recovery analyze` after array 174874 |

Code identity: the uncommitted Stage 7 increment 2 working tree on top of `3a05400`. Binaries on n65 built from it:
`bin/flow-extract` (SHA-256 `1d066ff0…`), `bin/flow-sim` (`5c9c4f28…`, used for the M0 runs) and `bin/flow-sim-inc2`
(`c90909cd…`, with the replace-size fix; used for the M1 runs and the recovery; identical M0 code). After the runs,
`bin/flow-sim-inc2` replaced `bin/flow-sim`, so n65 holds the build of the final source.
