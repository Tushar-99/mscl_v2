# DGX helpers used for the confirmation study (scheduling only)

On 10 Dec 2026, some confirmation runs were moved from n65 (QOS limit: 300 CPUs per user) to `dgx-b200`. These jobs
ran on its CPU cores. The code, the Rust binary (`flow-sim-m7`, SHA-256 prefix `326b9760ee15128f`), the seeds and the
inputs were all copied unchanged from the n65 tree `/wd/users/s24124/mscl_v2_conf`. `repro.sh` reproduced an n65
simulation bit for bit. The pickled evaluation statistics differ only in the wall-clock field `summary.seconds`. Every
move is logged with its time in `runs/confirm/NOTES_AFTER_FREEZE.md`.

| Script | Purpose |
|---|---|
| `repro.sh` | reruns one n65 simulation (ADBE, 2025-12-08, seed 1) on the DGX and compares the moments exactly |
| `dgx_ootsims.sh` | `confirm oot-sims` for a list of instruments (`STOCKS`); the outputs are rsynced back by `sync_back.sh` |
| `dgx_cal.sh` | one era-C agent calibration plus its two evaluations (`abm_calib calibrate/evaluate`); same CMA-ES settings as n65 |
| `adopt.sh` | when a DGX calibration finishes: holds the dependent `oot-sims` job, moves its dependency, cancels the n65 copy, copies the result in, then releases the job |
| `handover*.sh` | submit DGX jobs once a DGX slot (QOS: one job per size) frees up |

Layout on the login node: `/home/s24124/mscl_v2_dgx` (a mirror with `python/`, `bin/`, a data subset, `check/` and
`logs/`) and `/home/s24124/mscl_v2_dgxcal` (calibration working tree whose data are symlinked to the mirror). The
binary must run from node-local `/tmp`: running it from `/home` failed with ETXTBSY.
