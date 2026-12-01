# Stage 6, increment 1: matching engine and core LOB

**Date:** 1 Dec 2026.

**Scope:** the first increment of roadmap Stage 6 (`implementation_roadmap.md`).

**Delivered:**
* the order book, matching engine, market profile and replay mode, in Rust;
* conformance, fuzz and determinism tests;
* a pure-Python reference engine with a differential harness;
* replay conformance against every Nasdaq ITCH rebuild on hand;
* engine throughput measurements.

**Not yet delivered:** event kernel, latency, market-data publisher, Python bindings, converter task T-D1 (§6).

## 1. What was built

| Component | Location | Content |
|---|---|---|
| `mscl-core` | `crates/mscl-core` | Integer price / qty / id / ns-time types; inbound messages, outbound events, envelopes; JSON schema (serde) |
| `mscl-profile` | `crates/mscl-profile`, `configs/profiles/nasdaq_equity.json` | Market profile as data: date-versioned tick table, max size, market collar, post-only mode, STP mode. A test keeps the JSON file and the code-defined profile identical |
| `mscl-book` | `crates/mscl-book` | MBO book: slab arena, intrusive FIFO queues per priority class (ELO-displayed, displayed, non-displayed), `BTreeMap` price levels, incremental level totals, invariant checker |
| `mscl-engine` | `crates/mscl-engine` | Deterministic matching engine (details below); replay mode M1 with pre-data seeds; random stream generator `testgen` |
| `mscl-tools` | `crates/mscl-tools` | `replay-check` (RC-1 / RC-2 + replay throughput), `mscl-run` (JSONL runner), `mscl-gen` (stream generator), `bench-engine` (matching throughput), `.npz` reader |
| Python reference engine | `python/mscl_v2/ref_engine/engine.py` | Independent implementation from the specification (oracle) |
| Differential and mutation harness | `python/tests/diff_engines.py`, `python/tests/mutation_check.py` | Rust vs Python on identical streams; injected bugs must be caught |

**Engine coverage:**
* Order types:
  * limit, market (with protection collar), IOC and FOK (FOK counts hidden interest);
  * post-only (reject or slide), non-displayed, ELO class, reserve / iceberg with refresh to the tail.
* Order actions: cancel, modify-quantity-down (keeps priority), cancel / replace (loses priority, may aggress),
  mass cancel.
* Validation, each rejection with a reason code: tick grid, size, max size, price band (LULD), session state,
  duplicate id.
* Matching rules:
  * self-trade prevention: cancel-newest, cancel-oldest or cancel-both;
  * priority: price, then class, then time;
  * hidden-only better prices are matched but never published.
* Session machine: closed / continuous / halted; close expires all resting orders.
* Reports: `TooLate` vs `Unknown` cancel rejects; finished-id tracking for strategy owners.

## 2. Test results

| Test | What it checks | Result |
|---|---|---|
| Conformance T-1…T-12, T-16, T-17 + mass cancel + replay (16 tests) | Exact event sequences for each rule (`crates/mscl-engine/tests/conformance.rs`) | **all pass** |
| T-15 (short): 7 profile variants × 25 seeds × 3,000 messages, plus a 300,000-message stream | Shadow model of every order's remaining quantity, built from events only, equals the book after **every** message; invariants INV-1…4, 10 after every message; per-trade completeness (1 public print + 1 aggressor fill + 1 resting fill) | **all pass** |
| T-15 (long): 10⁸ messages over 12 threads, all variants | Same, with full invariants every 1,000 messages | **all pass** (§2.1) |
| Fuzz coverage | Every event kind, all 9 reject reasons, 3 cancel-reject reasons, 5 expiry reasons and 3 liquidity flags occur in the random streams (no vacuous pass) | **pass** |
| T-13 determinism | Same seed → identical SHA-256 of the event log (50,000 messages); different seed → different | **pass** |
| T-13 cross-machine | 2,000,000-message stream: login node (Xeon E5-2650 v3, glibc build) and n65 node n89 (Xeon E5620 from 2010, no AVX2, static musl build) give the same SHA-256 `fe2d5111…be6c97c` | **bitwise identical** |
| JSON schema round trip | Every inbound and outbound message serialises and parses back identically | **pass** |
| Differential vs Python reference | 9 cases (default profile, post-only slide, STP cancel-oldest, STP cancel-both + background tracking, sub-dollar grid, $1 band boundary, deep book, starting closed with a 20 bps collar, 1 M-message long run) | **1,900,000 messages, 4,458,991 events identical** |
| Mutation check of the differential harness | Injected bugs (hidden before displayed; FOK ignoring hidden; reserve refresh keeping priority) must be detected | **3 / 3 detected** |
| Lint | `cargo clippy --all-targets`, `cargo fmt --check` | clean |

### 2.1 Long fuzz run (10⁸ messages)

`MSCL_FUZZ_MSGS=100000000 MSCL_FUZZ_THREADS=12`:
* **result:** 100,000,000 messages, **all checks passed**, in 19 s wall time on the login node
  (`runs/stage6/fuzz_1e8.log`);
* **coverage:** 100 chunks of 10⁶ messages cycling through the 7 profile / price-grid variants;
* **checks:** the shadow model and per-trade completeness after every message, full invariants every 1,000
  messages and at the end of each chunk.

## 3. Replay conformance on real data (RC-1, RC-2)

* **Method** (`crates/mscl-tools/src/bin/replay_check.rs`):
  * Every message of every LOBSTER-format rebuild (BRACE converter, order-level Nasdaq TotalView-ITCH) is applied in
    replay mode.
  * After every message, the engine's top 10 displayed levels per side are compared with the converter's published
    10-level snapshot.
* **Pre-09:30 orders.** The files start at 09:30, so orders resting earlier are unknown.
  * Their volume is *discovered* only the first time a price enters the published window.
  * Any later shortfall, any excess, or any price disagreement counts as a mismatch.
  * Messages for unknown ids at already-seen prices must find enough seed volume ("late seeds" must be 0).

| Run | Stock-days | Messages | Mismatched rows | Late seeds | Replay anomalies | Discovery rows (pre-09:30 volume) |
|---|---|---|---|---|---|---|
| Local (`mscl_lob/data/lobster_src`, 5 symbols × 20 days) | 100 | 325,805,124 | **0** | **0** | **0** | 5,582 (2.41 M shares) |
| n65, every rebuild (23 days 2019–2026 × 25 symbols; SLURM array 172184) | 530 | 915,597,437 | **0** | **0** | **0** | 19,912 (6.98 M shares) |

**RC-2 cross-check.** The engine recomputes EV-07 (the probe in `analysis/empirical_probe.py`, an independent
Python implementation) exactly on all four 8 Dec 2025 stock-days:

| Stock-day | Executions at the oldest known order | Not at the oldest | Unknown order |
|---|---|---|---|
| AMD | 32,081 | 48 | 20 |
| INTC | 42,004 | 3,658 | 24 |
| NVDA | 280,373 | 10,909 | 362 |
| MSFT | 42,302 | 320 | 9 |

**EV-07 extended to all 530 stock-days** (executions 10:00–15:30). Strict FIFO explains **98.2 %** of visible
executions overall (16.09 M of 16.39 M).

| Symbol | FIFO-consistent | Symbol | FIFO-consistent |
|---|---|---|---|
| PFE | 94.1 % | AAPL | 98.9 % |
| VZ | 94.5 % | MSFT | 99.0 % |
| NFLX | 95.4 % | AMZN | 99.1 % |
| T | 95.9 % | GOOG | 99.3 % |
| INTC | 96.7 % | TSLA | 99.6 % |
| NVDA | 97.5 % | ADBE | 99.85 % |

The lowest values are low-priced, large-tick, retail-heavy names (PFE, VZ, T, INTC), consistent with Nasdaq's
Extended Life Priority. NFLX is an exception to the low-price pattern. Diagnosis remains task T-M2.
Full table: `runs/stage6/rc1_summary_n65.json`.

## 4. Throughput (EXP-13, engine only)

| Mode | Hardware | Result | Target (P-01) |
|---|---|---|---|
| Replay of real days (100 local files) | Login node, Xeon E5-2650 v3 (2014), 1 core | 5.4–10.5 M msg/s (median 7.3); largest day NVDA 2025-12-12, 15.9 M messages at 5.8 M msg/s | ≥ 1 M msg/s ✓ |
| Replay of real days (530 files on n65 nodes, mixed 2010–2017 CPUs) | 1 core | 1.7–9.5 M msg/s (median 5.0) | ✓ |
| Matching, random streams (5 M messages, books of 60–230 resting orders) | Login node, 1 core | 2.8–4.2 M inbound msg/s; 7.6–9.5 M events/s | ✓ |

**Caveat.** The matching benchmark uses thin synthetic books. Realistic depth is exercised by the replay figures
(books of thousands of orders), but the matching path on deep books will be re-measured once the background flow
(Stage 7) generates realistic books.

## 5. Deviations from the specification (recorded in `matching_engine_specification.md` §11)

1. **Price levels.** `BTreeMap` instead of the dense ladder. Measured throughput is 3–10× above target, so the ladder
   stays an optional optimisation.
2. **Replace publication.** Published as `MdDelete(old)` + the new order's events (LOBSTER / ITCH-compatible) rather
   than a separate public `Replace` message.
3. **Reserve refresh.** Keeps the order id. The refreshed tranche joins the tail of the displayed class, and its
   hidden remainder is reachable only through refreshes (AS-17, unverified Nasdaq semantics).
4. **Profiles.** Profiles are JSON (`serde_yaml` is deprecated). The fields are the same as the YAML sketch.
5. **Engine start state.** The engine starts in continuous trading unless the profile sets `start_open: false`.
6. **Replace inheritance.** A replace inherits the class, STP group and display tranche, but not post-only.

## 6. Remaining Stage 6 work (gate G6)

| Item | Status |
|---|---|
| T-1…T-17 engine conformance | ✓ (T-18 accounting and T-19 information firewall belong to the Stage 8 strategy API) |
| Fuzzing at 10⁸ messages | ✓ (§2.1) |
| Differential testing at 10⁷ messages | 1.9 × 10⁶ done; extend in CI-nightly |
| Replay conformance RC-1 / RC-2 on all ITCH days | ✓ (530 stock-days) |
| Cross-machine determinism | ✓ (2 machines, 2 build targets) |
| Engine throughput ≥ 1 M msg/s | ✓ |
| `mscl-kernel` (event queue, latency layers, RNG streams), `mscl-md` (MBO / MBP / L1 publisher, per-subscriber delivery) | **next increment** |
| `mscl-io` (Arrow event logs, run manifests), `mscl-py` (PyO3 bindings) | next increment |
| T-D1 converter extension (U linkage, C price, MPID, NOII, LULD) and data pipeline steps 1–5 | next increment |
| Matching-mode replay of real flow (MR-1: real aggressors re-matched by the engine vs real executions) | proposed addition to EXP-1 |
| Version control | `git init` done; nothing committed (awaiting your go-ahead) |

## 7. Reproduce

```bash
cd mscl_v2
export PATH=$HOME/.cargo/bin:$PATH                       # Rust 1.100.1 (rust-toolchain.toml)
cargo test --release                                     # unit, conformance, fuzz, determinism
MSCL_FUZZ_MSGS=100000000 cargo test --release -p mscl-engine --test fuzz -- --ignored t15_long_fuzz
cargo build --release -p mscl-tools
python3 python/tests/diff_engines.py                     # Rust vs Python reference
python3 python/tests/mutation_check.py                   # the harness catches injected bugs
./target/release/replay-check /home/s24124/mscl_lob/data/lobster_src/*.npz > runs/stage6/replay_check_local.jsonl
./target/release/bench-engine 5000000 10
# n65: static build + array (530 files): see runs/stage6/README.md
```
