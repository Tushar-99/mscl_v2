# Stage 6 increment 2 run outputs (kernel and market data)

| File | Content |
|---|---|
| `throughput_login.jsonl` | `mscl-sim 2026 60 20000 {0,1,4,4,4,16} {none,mbo,mbo,mbp10,l1,l1} colo_typical --no-hash` on the login node (EXP-13 kernel) |
| `determinism_login_glibc.json` | `mscl-sim 2026 30 20000 4 mbo colo_typical`, glibc build, login node (hash of 6,256,001 records) |
| `determinism_n89_musl.out` | Same command, static musl build, n65 node n89 (Xeon E5620), SLURM job 172490: identical hash |
| `rng_crosscheck.log` | `python/tests/rng_crosscheck.py`: kernel Philox streams vs NumPy 1.26.4 |
| `soak.log` | `k05_soak_many_seeds`, 32 seeds × 60 s, 16 threads |

Report: `../../reports/stage6_increment2.md`.
