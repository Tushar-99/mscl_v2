# Computational requirements

This document estimates the compute, memory and storage that the programme needs, and maps them onto the resources
available to the account. These are planning estimates from stated assumptions. Experiment 13 replaces them with
measurements.

## 1. Assumptions

| Quantity | Value | Source |
|---|---|---|
| Events per liquid stock-day (09:30–16:00) | 1.4–8.4 M; planning value 4 M | EV-01 |
| Event rate | 170–360 events/s (planning: 200) | EV-01 / 23,400 s |
| Engine-only replay throughput | ≥ 1 M msg/s/core | P-01 target |
| Full simulation throughput (flow sampler + engine + logging) | Planning: 300 k events/s/core (target ≥ 100 k) | P-01 target; Rust order-book precedents |
| One simulated full day | 4 M events / 300 k/s ≈ 13 s/core (40 s at 100 k/s) | Derived |
| One 30-min warm-start window | ≈ 1 s/core | Derived |
| Runs per unit | 32 seeds × 8 parameter draws = 256 (D-W); 8 × 8 = 64 (D-D) | `benchmark_design.md` §2 |
| Stocks × confirmation days (development plan) | 4 stocks × 40 days = 160 stock-days | `statistical_fidelity.md` §4 |

## 2. Calibration

| Item | Estimate (per stock) | Notes |
|---|---|---|
| EM fit (QR + Hawkes + memory), 40 days | ≈ 0.5–1 CPU-h | ~1.6 × 10⁸ events × 5 decays × active parents × ≤ 300 iterations, numba / Rust |
| Cox / competing-risks cancel models | ≈ 0.5 CPU-h | With risk-set subsampling |
| Day-block bootstrap of S1 (B = 200) | ≈ 100–200 CPU-h | Embarrassingly parallel |
| Indirect inference (S3) + simulated moments (S4) | ≈ 300–500 CPU-h | 200 evaluations × 32 seeds × 260 tuning windows × ~1 s |
| Bootstrap of S3–S4 (warm-started, reduced budget) | ≈ 200–400 CPU-h | |
| **Total per stock** | **≈ 0.6–1.1 k CPU-h** | |
| EXP-2a synthetic recovery (20 datasets × 2 regimes, B = 50, 20 days) | ≈ 0.7 k CPU-h | Once |

## 3. Experiments (development plan: 4 stocks, 160 confirmation stock-days)

| Experiment | Design | Estimate |
|---|---|---|
| EXP-1 | Replay of 23 days × 20 symbols (engine-only) + fuzzing + differential tests | < 50 CPU-h |
| EXP-2 / 3 / 4 (selected model) | 13 windows × 256 runs × 1 s per stock-day ⇒ 0.9 CPU-h × 160 | ≈ 150 CPU-h |
| EXP-2 selection (M0–M4, tuning block, 64 runs) | 5 models × 4 stocks × 20 days × 13 × 64 × 1 s | ≈ 100 CPU-h |
| EXP-5 | Stratified sub-design ≈ 1–2 CPU-h per stock-day | ≈ 160–320 CPU-h |
| EXP-6 | 3 sizes × 2 schedules × 3 durations × 64 CRN pairs × 2 arms, ≤ 2 h of simulated time; 80 stock-days | ≈ 200 CPU-h |
| EXP-7 | Full days, 64 runs × 13 s × 160 | ≈ 40 CPU-h |
| EXP-8 | 15 scenarios × 4 stocks × 50 windows × 256 runs × 10 min | ≈ 60 CPU-h |
| EXP-9 | 8 strategies × 160 stock-days × 32 runs × 13 s (+ cheap M2 runs) | ≈ 150 CPU-h |
| EXP-10 | 2,000 grid points × 4 seeds × 1 day × 13 s, per strategy | ≈ 30 CPU-h per strategy |
| EXP-11 | Baselines through the engine; ABIDES as CPU arrays; LOBS5 / TRADES short horizons on GPU | ≈ 100 CPU-h + 50–200 GPU-h (cost-limited, as in `mscl_lob`) |
| EXP-12 | 22 ablations × reduced EXP-2 / 3 / 5 designs on the tuning block | ≈ 800–1,200 CPU-h |
| EXP-13 | Timing runs | < 20 CPU-h |
| **Total (excluding calibration)** | | **≈ 2–2.5 k CPU-h** |

**Overall development programme.** Calibration (4 stocks ≈ 2.4–4.4 k) + EXP-2a (0.7 k) + experiments (2–2.5 k) gives
≈ **5–8 k CPU-h**. A 20-stock production programme scales the per-stock items roughly linearly: ≈ 20–30 k CPU-h.

## 4. Memory and storage

| Item | Estimate |
|---|---|
| One simulation process | < 1 GB (book ≤ 10⁵ live orders, ring buffers, flow state) |
| Python strategy process overhead | 0.2–0.5 GB |
| Engine event log per simulated day | ≈ 4 M × 20 B ≈ 80 MB (compressed) |
| Storage policy | Full logs only for a 1 % sample of runs + all confirmation-run strategy logs. Every other run stores streaming metric summaries (KB) |
| Derived real event tables | ≈ 50–150 MB per liquid stock-day ⇒ 160 stock-days ≈ 10–25 GB; 20 stocks × 250 days ≈ 0.3–0.8 TB |
| Location | n65 `/wd` for data and logs; DGX `/home` (200 GiB soft quota) only for code, configs and summaries |

## 5. Resources available (memory notes, 1 Dec 2026)

| Resource | Capacity | Use in v2 |
|---|---|---|
| n65 CPU cluster (QOS normal) | 300 CPUs and 50 running jobs per user, **shared with the user's other projects**; cap v2 arrays at about 20 concurrent tasks (more when other projects are idle) | Main compute: calibration, experiments. 5–8 k CPU-h ≈ 10–17 days at 20 cores, 4–7 days at 50 |
| n65 node caveats | Some nodes are pre-AVX2 (SIGILL for some wheels); `--exclude` slow / failing nodes; no `--mem`; per-task `NUMBA_CACHE_DIR` | Build Rust binaries for a baseline x86-64 target (or `x86-64-v2`) so that every node can run them |
| Login node | 40 CPUs, 125 GB, no GPU | Development, small tests, CI-like runs. Not for heavy arrays |
| DGX B200 node (SLURM) | One job per QOS (full / medium / small); CPU caps 24 / 12 / 6 per job | Only deep baselines (EXP-11) and optional neural ablations; release jobs when done |

## 6. Scaling and time-to-result

* **Parallel structure.** Every experiment is a set of independent runs, so wall time ≈ CPU-h / concurrent cores.
* **Critical path** after the data arrive: calibration (with bootstrap) for the development stocks takes about 1 week
  on 20–40 cores; then the confirmation experiments take about 1 week.
* **Throughput risk.** If EXP-13 measures 100 k rather than 300 k events/s/core, simulation-heavy items (EXP-5, 6,
  12, S3–S4) triple. Mitigations, in order:
  1. Optimise the sampler;
  2. reduce seeds adaptively (`statistical_fidelity.md` §7);
  3. reduce parameter draws from 8 to 4 for the Tier B metrics only.
