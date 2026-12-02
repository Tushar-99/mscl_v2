# Stage 6 increment 5 run outputs (T-D1 ITCH pipeline, replay)

| File | Content |
|---|---|
| `itch_summary.json` | `scripts/cluster/aggregate_itch.py` over n65 `data/nasdaq/itch/`: per raw day (file, SHA-256, messages, length errors, ingest time) and per symbol-day (integrity, BRACE comparison, M2 check, FIFO, trades). Arrays 172988 (pilot), 172990 (ingest + replay + BRACE), 173082 plus one later task for 2026-06-12 (replay pass with `--m2-check`) |
| `replay_throughput.jsonl` | Kernel replay through Python on 30 Dec 2019 (PEP, INTC, AAPL): pure replay and warm start with one MBO / L1 strategy |

The derived ITCH tables themselves are licensed data: they stay on n65 (`/wd/users/s24124/mscl_v2/data/nasdaq/itch/`)
and in the git-ignored local `data/`.

Report: `../../reports/stage6_increment5.md`.
