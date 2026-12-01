# Stage 6 run outputs

| File | Content |
|---|---|
| `replay_check_local.jsonl` / `.log` | RC-1 / RC-2 on the 100 local stock-days (`mscl_lob/data/lobster_src`), login node |
| `n65/part_*.jsonl` | RC-1 / RC-2 on all 530 ITCH rebuilds (n65 SLURM array 172184, 24 tasks, 1 CPU each) |
| `rc1_summary_n65.json` | Totals and FIFO consistency by symbol over the 530 stock-days |
| `fuzz_1e8.log` | Long fuzz run (T-15, 10^8 messages) |

n65 run: static binary (`cargo build --release --target x86_64-unknown-linux-musl -p mscl-tools --bin replay-check`)
copied to `/wd/users/s24124/mscl_v2/bin/`; file list = every `*_lob10.npz` in `/wd/users/s24124/BRACE/data/itch/lobster`,
`/wd/users/s24124/mscl/data/itch_extra` and `/wd/users/s24124/mscl/data/itch_fresh` (read-only); array script
`scripts/cluster/n65_rc1_array.sh` (`sbatch` from `/wd/users/s24124/mscl_v2`). Cross-machine determinism:
`mscl-gen 2026 2000000 | mscl-run | sha256sum` gave `fe2d5111b3a9211c754032fe5568538724d521e1aa7a18abffc0c2c1abe6c97c`
on the login node (glibc build) and on n89 (musl build, Xeon E5620).
