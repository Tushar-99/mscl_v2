# Reproducibility protocol

This covers requirements P-03…P-05 and SC-17. It keeps what worked in `mscl_lob` (SHA-256-frozen pre-registrations,
run logs, explicit deviations) and closes its gaps:
* R-3: no version control;
* R-5: distributional, not bitwise, reproducibility;
* AUD-22: no tests.

## 1. Code

* **Repository.** `mscl_v2` becomes a git repository before Stage 6 code is written. Its `.gitignore` excludes
  `data/`, `runs/`, `logs/` and any credentials.
* **No commit of secrets or licensed data.** The home directory is itself a git work tree with nothing committed.
  `mscl_v2` gets its own nested repository, so nothing outside it is ever staged.
* **Branches.** `main` holds released versions; feature branches go through CI. Tags `v2.<stage>.<n>` mark
  stage-gate releases.
* **CI.** On every push:
  * Rust unit tests;
  * T-1…T-19;
  * differential tests against the Python reference engine (reduced size);
  * determinism test T-13 on two runner images;
  * lint;
  * documentation link check.
* **Pinned toolchains.**
  * Rust: `rust-toolchain.toml`, `Cargo.lock`.
  * Python: `uv` with `uv.lock`. The interpreter is the cluster's `/usr/bin/python3` 3.12, which works on the login
    and compute nodes (memory note).
  * Numeric libraries pinned.

## 2. Data

* **Raw data are read-only** at their source (`/wd/users/s24124/BRACE/data/...` on n65; `mscl_lob/data/lobster_src`
  locally). v2 never writes there.
* **Data manifest** (`data/manifest.yaml`). For each raw file: path, size, SHA-256 (or MD5 if supplied by the
  vendor), source URL, download date, licence note. For each derived event table: input hashes, converter commit,
  integrity report hash.
* **Licensing.** Redistribution terms of the Nasdaq sample files, IEX HIST and any purchased data are recorded
  before anything is shared. Derived per-event data are treated as licensed data (`mscl_lob` R-2).

## 3. Randomness and determinism (DR-16)

* **Generator (implemented, Stage 6 increment 2).** Philox4x64-10 [salmon2011parallel], a member of the family
  DR-16 named. It was chosen over Philox-4x32 and PCG64 because NumPy implements exactly this generator, so the
  kernel has an independent known-answer oracle and Python code can reproduce any kernel draw.
  * **Key** = (master_seed, run_id). **Counter** = (n, 0, stream_id, sub_id), where n is the block index.
  * **NumPy equivalent:** `numpy.random.Philox(key=seed | run << 64, counter=((sub << 192) | (stream << 128) | n) - 1)`.
    NumPy increments the counter before each block. `python/tests/rng_crosscheck.py` checks it word for word.
  * **Addressable draws.** One Philox block per latency draw, per background wake-up (marks) and per tie key. A draw
    therefore depends only on (seed, run, stream, sub, index), never on how many draws other components made.
  * **Portable floating point.** log, exp and cos come from the pure-Rust `libm` crate, not the C library, so glibc
    and musl builds produce identical logs. The C library differs in the last bits: up to 6.7 × 10⁻¹⁶ in a
    Box–Muller normal.
* **Fixed stream registry:**

  | stream_id | Purpose | sub_id |
  |---|---|---|
  | 1 | L-A arrivals | component |
  | 2 | L-A marks (one block per wake-up) | component |
  | 3 | cancels | component |
  | 4 | L-B | component |
  | 5 | L-C | component |
  | 6 | tie keys (one block per message, counter = the source's message index) | source id |
  | 7 | order-entry latency | 2·owner (new / replace), 2·owner + 1 (cancel / modify / mass cancel) |
  | 8 | execution-report (ack) latency | owner |
  | 9 | market-data feed latency | owner |
  | 10 | strategy computation delay (added in Stage 6) | owner |
  | 100 + k | strategy k's own stream (`Ctx::rng`) | 0 |

* **Common random numbers.** The background draws are independent of strategy actions, which makes CRN pairs valid
  (Experiment 6).
  * **Rule for Stage 7 flow components:** draw candidate times from a bound that does not depend on the state, and
    take the marks of wake-up k from block k. Then only the state-dependent acceptance and mapping differ between
    the arms of a pair.
  * **Test.** Kernel test K-3 checks this with the test background (`reports/stage6_increment2.md`).
* **Determinism target: bitwise** for the engine and simulation on the same build, across machines (integer engine;
  floating point only in intensity evaluation, compiled without fast-math, with a fixed reduction order). T-13
  checks SHA-256 equality of event logs.
* **Python environment.** `.venv` (not committed), recreated from `python/requirements-dev.lock` (Python 3.12.3,
  maturin 1.16.0, numpy 2.5.5, pytest 9.2.0). The compiled core is built with `maturin develop --release`.
* **Python strategies** are deterministic when they draw only from `ctx.rng` and read time only from `ctx.now_ns`.
  * They must not iterate over sets of strings unless `PYTHONHASHSEED` is fixed; `Simulation.config()` records the
    interpreter version and the hash seed.
  * Test P-13 checks that a run gives the same event-log hash in fresh processes.
* **Parallelism.** Never inside one simulation. Independent simulations are distributed by (run_id) keys, so results
  do not depend on scheduling.

## 4. Run manifest (written with every result)

```yaml
run_id: <uuid>
created: <ISO time>
code: {commit: <sha>, dirty: false, engine_build: <hash>}
env: {python: 3.12.x, uv_lock: <sha256>, rust: <toolchain>, host: <hostname>, cpu: <model>}
profile: {name: nasdaq_equity, version: 2025-12-08, file_sha256: <…>}
parameters: {set: <frozen set id>, sha256: <…>, draw: <k>}
data: {manifest_sha256: <…>, stock: AMD, date: 2025-12-10, block: confirmation}
mode: M4
seeds: {master: <…>, streams: default}
strategy: {id: <…>, manifest_sha256: <…>, latency_profile: <…>, fees: <…>}
benchmark_version: <…>
outputs: {event_log: <path, sha256>, metrics: <path, sha256>}
preregistration: <doc path, sha256>   # if confirmatory
deviations: []
```

**As implemented** (Stage 6 increment 4, `crates/mscl-io/src/manifest.rs`; `reports/stage6_increment4.md` §1.2).
* **Format.** The manifest is JSON (`manifest.json`, format `mscl_v2.run_manifest/1`).
* **Two identifiers.**
  * `config_sha256`, the SHA-256 of the canonical configuration JSON, is the idempotency key for merging results.
    Python recomputes it with `mscl_v2.io.config_sha256`.
  * `run_id` is a random UUID for the execution.
* **`code`.** It holds the commit, the dirty flag and `source_sha256` (every build source file, from `build.rs`), so
  runs from uncommitted code are still identified.
* **Python strategies.** The configuration records each strategy's source file and its SHA-256.
* **Not yet filled.** `parameters`, `data` and `preregistration` wait for Stage 7, T-D1 and Stage 9.
* **Verification.**
  * `mscl-log check DIR` re-hashes every output.
  * `mscl-log verify DIR` replays the arrivals through the engine.
  * Results are never overwritten: the writer refuses a non-empty directory.

## 5. Pre-registration

* **Before any confirmatory run** (Experiments 2–11 on confirmation data), freeze the following as a markdown file
  with a SHA-256 written next to it (as in `mscl_lob/docs/*_preregistration.md`):
  * the frozen simulator version;
  * the parameter-set hashes;
  * the data blocks;
  * the metric list and benchmark version;
  * R2R settings;
  * the pass rules;
  * the test families and their feasibility (`statistical_fidelity.md` §5);
  * seeds and draws.
* **After the run.** Results are reported against the frozen plan. Deviations are logged with reasons. Anything
  decided afterwards is labelled exploratory.
* **Confirmation days are used once per frozen version.** A new version needs new confirmation data, or an explicit
  "re-use" label (`mscl_lob` lesson: §6.16 "held-out days used twice").

## 6. Storage layout

```
mscl_v2/
  analysis/            exploratory probes (EV-xx), with their outputs
  data/<venue>/...     derived event tables (gitignored), manifest.yaml (committed)
  params/<set_id>/     frozen parameter sets + calibration records (committed if small; else hashed + archived)
  runs/<run_id>/       manifests, metrics (committed summaries), event logs (archived, not committed)
  prereg/              pre-registration documents + .sha256
  reports/             benchmark and strategy reports
```

* **Event logs.** Arrow IPC with zstd compression. Large logs live on n65 `/wd` (no home-quota pressure; the DGX
  `/home` soft quota of 200 GiB with a 7-day grace was breached once before, memory note).

## 7. Cluster execution

* **CPU arrays** on n65 for estimation and simulation (`computational_requirements.md`):
  * cap concurrent tasks at ~20 (shared 300-CPU / 50-job quota with the user's other projects);
  * use `NUMBA_CACHE_DIR` per task;
  * pin long jobs to AVX2 nodes;
  * never `scancel --state=PENDING` an array (it cancels the whole array);
  * use `ssh -n` inside loops.

  These are lessons recorded in the memory notes.
* **GPU (DGX)** only for optional learned components and the deep baselines. One job per QOS. Release allocations
  when done.
* **Recovery.** Every task writes its manifest first and its outputs atomically (temp + rename), so interrupted
  arrays resume by skipping completed run_ids.

## 8. Independent replication

* **Two engines.** The Python reference engine replays any event log and recomputes every trade and book state
  (slow but independent).
* **Reproduction recipe.** A reviewer can reproduce any reported number from the run manifest, the frozen parameters
  and the data manifest. The `reports/` README lists the commands.
* **Results that cannot be reproduced bitwise** (e.g. GPU-based baselines) are labelled "distributional
  reproducibility", with the number of seeds used.
