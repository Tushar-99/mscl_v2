# Stage 6, increment 4: event logs and run manifests

**Date:** 2 Dec 2026.

**Scope:** the `mscl-io` crate of roadmap Stage 6, plus logging from the tools and the Python bindings.

**Delivered:**
* the ground-truth event log of a run, as Arrow IPC files;
* `manifest.json`: configuration hash, code identity, environment, outputs with SHA-256;
* readers in Rust and Python;
* `verify_log`, which replays the logged arrivals through the engine and compares with the logged events;
* the `mscl-log` tool (`summary`, `check`, `verify`);
* `mscl-sim --out` and `Simulation(out_dir=...)`.

**Not in this increment:**
* LOBSTER-format export (M-DG-02). It moves to the replay increment, where real days give a round-trip check;
* streaming metric hooks (Stage 7, with the first metrics).

## 1. What was built

| Component | Location | Content |
|---|---|---|
| Writer | `crates/mscl-io/src/write.rs` | `ArrowRecorder`, a kernel `Recorder`. Six tables, record batches of 65,536 rows, LZ4-frame compression, enum columns as dictionary strings with fixed dictionaries. Refuses a non-empty directory |
| Names | `crates/mscl-io/src/names.rs` | The string of every enum value (serde variant names) and the fixed dictionaries; a test keeps them in step |
| Manifest | `crates/mscl-io/src/manifest.rs`, `crates/mscl-io/build.rs` | `manifest.json` (below); build-time commit, dirty flag and SHA-256 over every build source file; `check_outputs` |
| Reader | `crates/mscl-io/src/read.rs` | Decoders back to the kernel's types; `verify_log` |
| Tools | `crates/mscl-tools/src/bin/mscl_log.rs`, `mscl_sim.rs` | `mscl-log summary / check / verify DIR`; `mscl-sim … --out DIR` |
| Python | `crates/mscl-py`, `python/mscl_v2/io.py` | `Simulation(out_dir=...)`: the event log, `strategy_logs.jsonl` and the manifest, written by `finish()`. `mscl_v2.io`: `load_run`, `read_table`, `check_outputs`, `config_sha256` (pyarrow) |
| Kernel | `crates/mscl-kernel` | `Recorder::reports` hook: reports as delivered, with client ids |

### 1.1 Tables

| Table | One row per | Key columns |
|---|---|---|
| `arrivals` | inbound message reaching the engine | `arrival` (0, 1, …), `t`, `src`, `type`, order fields |
| `events` | engine output, public and private, including hidden executions | `arrival` (cause), `ts`, `seq`, `kind` |
| `batches` | published feed packet | `batch_id`, `ts`, `arrival`, `n_mbo` |
| `deliveries` | packet or report bundle delivered to a strategy | `owner`, `t`, `engine_ts`, `kind`, `batch_id` |
| `actions` | strategy request | `owner`, `t_local`, `t_sent`, `t_arrive`, `kind`, client ids, order fields |
| `reports` | execution report as the strategy received it | `owner`, `t`, `engine_ts`, `seq`, `kind`, client and exchange ids |

**What the log determines:**
* the arrivals alone determine every engine event (`verify_log`);
* `deliveries` + `batches` + `events` determine exactly what each strategy saw, when;
* `actions` and `reports` are the strategy's side of the run record (`strategy_interface.md` §11).

### 1.2 Manifest (`manifest.json`)

| Field | Content |
|---|---|
| `format` | `mscl_v2.run_manifest/1` |
| `config`, `config_sha256` | The run configuration, and SHA-256 of its canonical JSON (sorted keys). Equal configurations give equal hashes: this is the **idempotency key** for merging results. Python reproduces the hash (`mscl_v2.io.config_sha256`) |
| `run_id`, `created` | Random UUID and UTC time of this execution |
| `code` | `commit`, `dirty`, `source_sha256` (every build source file), `rustc`, `target`, `profile`, `version` |
| `env` | Host, CPU model, CPU count, OS, kernel |
| `seeds`, `mode` | Master seed, run id, stream registry; mode (null until Stage 7 modes exist; `mscl-sim` writes "test traffic (not calibrated)") |
| `outputs` | Every file with rows, bytes and SHA-256 |
| `event_log_sha256` | The kernel's `HashRecorder` digest when hashing is on |
| `stats` | Kernel, engine and per-strategy counters |
| `config.components` (Python) | Each strategy's class, module, source file and **source SHA-256**, latency profile and subscription; the test background is flagged "not calibrated" |
| `config.python` | Interpreter version and `PYTHONHASHSEED` |

**Not yet filled** (they need later stages): `parameters` (Stage 7 parameter sets), `data` (T-D1 data manifests),
`preregistration` (Stage 9). `deviations` is present and empty.

## 2. Design decisions

| Id | Decision | Reason |
|---|---|---|
| IO-D1 | **LZ4 frame compression instead of zstd** (`software_architecture.md` §5 said zstd) | zstd is a C library. LZ4 in arrow-rs is pure Rust (`lz4_flex`), so the static musl builds used on n65 need no C toolchain. Measured size: 20.9 bytes per engine event, which meets the design estimate of about 20 |
| IO-D2 | **Fixed dictionaries** for enum columns | Every record batch carries the same dictionary, which the IPC file format requires. Readers see plain strings (pandas categoricals) |
| IO-D3 | **Separate tables** rather than one wide log | Each table has its own natural row; joins use `arrival`, `batch_id` and `owner` |
| IO-D4 | **`config_sha256` (deterministic) and `run_id` (random)** | The first identifies *what* was run (idempotent merges); the second identifies *this execution* |
| IO-D5 | **Code identity from a source hash**, not only the commit | A run made from uncommitted code is still identified exactly; `dirty` says whether it differs from the commit |
| IO-D6 | **Runs are never overwritten**: the writer refuses a non-empty directory | Results stay immutable once written |
| IO-D7 | **The log has no time stamps of its own and is written deterministically** | The files are a pure function of (configuration, seed, run): byte-identical on any machine and build (§3) |

## 3. Test results

| Test | What it checks | Result |
|---|---|---|
| IO-1 Round trip | Each table, decoded, equals what the kernel reported to an in-memory tape: 6 s with 3 chaos strategies (MBO, L1, snapshot), test background and a script with every arrival type; 1,000-row batches (many per table) | **identical** (> 50,000 arrivals) |
| IO-2 Log verification | Replaying the logged arrivals through a fresh engine reproduces every logged event. Control: the same log checked against a profile with `max_order_qty` = 100 | **0 mismatches**; control **detected** |
| IO-3 Manifest | Every output's SHA-256 checks; `event_log_sha256` equals the kernel hash; `code.commit` equals `git rev-parse HEAD`; changing one byte of `events.arrow` is detected | **pass** |
| IO-4 Determinism | Same seed → byte-identical files and identical `config_sha256`, but different `run_id`; another seed → different | **pass** |
| IO-5 Compression | LZ4 and uncompressed logs decode to the same records; LZ4 is less than half the size | **pass** |
| IO-6 Immutability | Writing into a non-empty directory is refused | **pass** |
| Names | Every enum string is its serde name and is in its column's dictionary; reason names are distinct | **pass** |
| PIO-1 Python run | Manifest = `Simulation.manifest()`; 7 outputs check (6 tables + strategy logs); `event_log_sha256` = `log_hash()`; `config_sha256` recomputed in Python = Rust; commit = HEAD | **pass** |
| PIO-2 Strategy identity | Each Python strategy's `source_sha256` equals the SHA-256 of its source file | **pass** |
| PIO-3 Reports | The `reports` rows of a Python strategy equal, field by field and with delivery times, what its `on_execution_report` received | **identical** |
| PIO-4 Actions | The `actions` rows equal what the strategy sent (kinds and client ids, in order); t_arrive ≥ t_sent ≥ t_local | **identical** |
| PIO-5 Offline view check (T-19 from the log) | The public book rebuilt in Python from the logged events, up to the strategy's last delivered packet, equals that strategy's final `BookView` (every level, quantity and order count) | **identical** |
| PIO-6 Deliveries and logs | Delivered packets and messages equal the strategy's counters; `strategy_logs.jsonl` equals `ctx.log` records | **pass** |
| PIO-7 Rust tools on a Python run | `mscl-log verify` → 0 mismatches; `mscl-log check` → 7 files OK | **pass** |
| PIO-8 Python on a Rust run | A run written by `mscl-sim --out` loads with pyarrow; row counts equal the manifest | **pass** |
| PIO-9 Immutability from Python | `out_dir` not empty → `OSError` | **pass** |
| Cross-machine | `mscl-sim 2026 20 20000 4 mbo colo_typical --out`: the six Arrow files from the login node (glibc and musl builds) and from n65 node n38 (Xeon E5-2650 v4, musl) have identical SHA-256; the n38 log verifies (526,335 arrivals, 1,456,435 events, 0 mismatches) | **byte-identical** (`runs/stage6_inc4/crossmachine_*`) |
| Regression | Rust 59 tests (+ 2 long runs ignored), Python 27 tests, clippy, fmt | **pass, clean** |

## 4. Size and cost (`runs/stage6_inc4/logging_overhead.jsonl`)

Setup: login node, 1 core, 60 simulated seconds, test background at 20,000 msg/s, latency `colo_typical`.

| Case | Wall time, no log | Wall time with log (+ close) | Log size | Bytes per engine arrival |
|---|---|---|---|---|
| Background only | 0.51 s | 2.09 s + 0.54 s | 90.5 MB | 75.5 |
| 4 chaos strategies, MBO | 5.54 s | 11.12 s + 1.56 s | 228.2 MB | 144.4 |

**Bytes per row** (4-strategy run):

| Table | Bytes per row |
|---|---|
| events | 20.9 |
| arrivals | 22.7 |
| batches | 13.9 |
| deliveries | 7.3 |
| actions | 28.9 |
| reports | 26.0 |

**Reading:**
* **Rate:** logging writes about 2 M rows per second.
* **Cost:** a logged run takes 2.3–5× as long as an unlogged one. It is still well above P-01 (≥ 100 k events/s per
  core).
* **Size:** a real stock-day of about 4 M messages would take roughly 0.3–0.6 GB of log with a few strategies.
* **Optimisation candidate:** building the fixed dictionaries from key indices instead of hashed string appends.
* **Implication for Stage 7:** calibration loops will use streaming metric hooks rather than full logs.

## 5. Updates to the design documents

* `software_architecture.md` §5: tables as implemented, LZ4 (IO-D1), sizes, export deferred.
* `reproducibility_protocol.md` §4: the manifest as implemented; idempotency key vs run id; `mscl-log`.
* `validation_checklist.md` (V-REPRO-3), `implementation_roadmap.md`, `README.md`.

## 6. Remaining Stage 6 work (gate G6)

| Item | Status |
|---|---|
| `mscl-kernel`, `mscl-md` | ✓ increment 2 |
| `mscl-py` | ✓ increment 3 |
| `mscl-io` (Arrow event logs, run manifests) | ✓ this increment |
| `mscl-replay` (M1 / M2 sources in the kernel; hypothetical-order tracker), T-D1 (converter from 04:00 with U links, C prices, MPID, NOII, LULD; data pipeline steps 1–5 with data manifests), LOBSTER export | **next** |
| Differential testing at 10⁷ messages; JSONL conformance vectors; MR-1 | open |

## 7. Reproduce

```bash
cd mscl_v2
export PATH=$HOME/.cargo/bin:$PATH
cargo test --release -p mscl-io                                   # IO-1…IO-6
cargo build --release -p mscl-tools
.venv/bin/maturin develop --release && .venv/bin/python -m pytest python/tests -v   # P-*, PIO-*
./target/release/mscl-sim 2026 20 20000 4 mbo colo_typical --out /tmp/run1
./target/release/mscl-log summary /tmp/run1
./target/release/mscl-log check /tmp/run1
./target/release/mscl-log verify /tmp/run1
```
