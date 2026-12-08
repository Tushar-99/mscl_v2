# Stage 7 increment 3: run outputs

Small summaries only. The flow tables, fitted parameters, per-day statistics and simulated tables they come from are
derived from licensed ITCH data and stay in `data/` (gitignored) here and on n65 (`/wd/users/s24124/mscl_v2/data/flow/`).
The increment ran in two rounds; the first round's outputs are kept with the suffix `_v1` (`reports/stage7_increment3.md`
§2 says why there was a second).

| File | Content | Produced by |
|---|---|---|
| `m2_ablation.json`, `.log` | In-sample ablation of the planned M2 marks on INTC and AMD, 30 Dec 2019 (era and day bins, two seeds): the 13 screen distances to the real day and event counts relative to it, for M1, M2 (stratified at-best hazard, no shrinkage), M2 + conditional offsets, M2 + MKT templates, both (`m2m`), M3 | `python -m mscl_v2.exp.m2_ablation run … --set marks` (local) |
| `m2q_ablation.json`, `.log` | The same for the cancellation variants: M1, M2, M2q, M2qd, M3, M3q, M3qd, M3qr, M3qdr (shrinkage, SQUAREM) | `… --set cancel` (local) |
| `screen_tasks.txt` | First round: the 304 closed-loop runs of M3 and M2 ("MODEL SYM DATE SEED"; the early-close 28 Nov 2025 excluded) | generated locally |
| `m3_screen_v1.json`, `.log` | First round screen: R2R bands, M0 … M3 per-day distances, pass counts, p-values, diagnostics; held-out ladder M1 − M0, M2 − M1, M3 − M2; excitation summary | `python -m mscl_v2.exp.m1_screen report` after arrays 175445/175451 (prep), 175450 + 175962 (runs; 175962 reran the 37 tasks that failed on the overflow, §9 of the report) |
| `m3_recovery_v1.json`, `.log` | First round recovery (truth M3 of INTC and AMD, era A; 10 sets × 10 days): coverage and bias of the at-best hazard and multipliers (raw normalisation), bias and RMSE of the excitation | `python -m mscl_v2.exp.m3_recovery analyze` after array 175453 |
| `screen_tasks_v2.txt` | Second round: the 760 runs of M3qdr, M3qr, M3qd, M3q, M3 | generated locally |
| `m3_screen.json`, `.log` | Second round screen (M0 and M1 from increment 2; M3, M3q, M3qd, M3qr, M3qdr): as above, plus the ladder M2q − M2 and M2qd − M2q | re-extraction on n65 (array 176170); `prep23` for AMD and MSFT on n65 (array 176181), for INTC and NVDA on the workstation; the 760 runs on the workstation (`scripts/local_screen_sims.sh`); `m1_screen report` on the workstation with the M0/M1 statistics of increment 2 copied from n65 |
| `m3_recovery.json`, `.log` | Second round recovery (truth M3qdr, the INTC and AMD folds leaving out 30 Jan 2019; truth files from n65 job 176226): coverage, bias and RMSE of the at-best hazard, its position × imbalance and size factors, the distance factor (fixed normalisation) and the replace probabilities by location; bias and RMSE of the excitation (SQUAREM) | the 20 sets on the workstation (`m3_recovery set`), then `m3_recovery analyze` |
| `flow_extract_summary.json` | Totals and per symbol-day counts of the re-extracted flow tables (all 491 real symbol-days) | `scripts/cluster/aggregate_flow.py` after array 176170 |

Code identity: the uncommitted Stage 7 increment 3 working tree on top of `55bcf74`. Static musl binaries on n65:

| Binary (SHA-256 prefix) | Used for |
|---|---|
| `flow-sim` `752b8993` | first-round M2/M3 runs and recovery (kept as `bin/flow-sim-752b8993`) |
| `flow-sim` `f30bc915` | the 37 reruns after the overflow fix (identical to `752b8993` wherever no planned cancel exceeds the horizon, which holds for all first-round fits but the 9 AMD era-A folds; kept as `bin/flow-sim-f30bc915`) |
| `flow-extract` `70564a19` | first-round re-extraction (kept as `bin/flow-extract-70564a19`) |
| `flow-extract` `560477fc` | second-round re-extraction (observer identical to the final source) |
| `flow-sim` `d2b6de3e` (glibc, workstation), `c348d088` (musl, n65) | the 760 second-round runs and the recovery (final source, with the hidden-only parents of §9 of the report); earlier second-round builds (`2204d693`, `fcc31a47`) produced only discarded runs |
