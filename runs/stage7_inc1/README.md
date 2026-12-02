# Stage 7 increment 1: run outputs

Small summaries only. The flow tables, fitted parameters and per-unit statistics they come from are derived from
licensed ITCH data and stay in `data/` (gitignored) here and on n65 (`/wd/users/s24124/mscl_v2/data/flow/`).

| File | Content | Produced by |
|---|---|---|
| `flow_extract_summary.json` | Totals and per symbol-day counts of the flow tables of all 491 real symbol-days (clean flags, rows by kind, replaces, hidden-only and unknown-side groups, input SHA-256, time) | `scripts/cluster/aggregate_flow.py` on n65 after `n65_flow_extract.sh` (array 173543) |
| `m0_screen_tasks.txt` | The 160 closed-loop runs of the M0 screen (stock, day, seed) | generated on n65 |
| `m0_screen.json` | M0 development screen: per stock and era, the R2R bands of 12 metrics, the per-day distances, pass counts, binomial p-values, median ρ, and diagnostics (pooled sweep, cancel-position, inter-arrival and lifetime summaries) | `python -m mscl_v2.exp.m0_screen report` after arrays 173633 (prep) and 173634 (runs) |
| `m0_recovery.json` | M0 synthetic recovery: per stock and parameter group, coverage of the 90 % bootstrap intervals, relative bias, RMSE | `python -m mscl_v2.exp.m0_recovery analyze` after array 173635 |
| `tick_check.txt` | Share of ADD prices off the $0.01 and $0.005 grids per symbol-day (T-M1 spot check) | `scripts/cluster/tick_check.py` (job 173640) |

Code identity: the uncommitted Stage 7 increment 1 working tree on top of `bc918f2`; the binaries on n65 were built
from it (static musl `flow-extract`, `flow-sim`).
