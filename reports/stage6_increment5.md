# Stage 6, increment 5: real-data pipeline (T-D1), replay with injection, LOBSTER export

**Date:** 2 Dec 2026.

**Scope:** the replay part of roadmap Stage 6:
* data pipeline steps 1–5 for Nasdaq TotalView-ITCH 5.0 (task T-D1);
* replay of real days in the kernel, modes M1 and M2, with a warm start;
* the LOBSTER export.

**Delivered:**
* the `mscl-data` crate and the `itch-ingest` / `itch-replay` tools;
* `Engine::replay_m2`;
* kernel replay sources with warm start and a book snapshot for joining strategies (Glimpse);
* `Simulation.add_itch_replay` in Python;
* every raw ITCH day on n65 ingested, replayed from the start of the feed and checked row for row against the
  independent BRACE rebuild.

## 1. What was built

| Component | Location | Content |
|---|---|---|
| ITCH decoder | `crates/mscl-data/src/itch.rs` | Length-prefixed framing; every ITCH 5.0 message type with its specified length; typed field access; builders of synthetic messages for tests |
| Ingestion (step 1) | `ingest.rs`, tool `itch-ingest` | One pass over a raw `.gz` day (pure-Rust gzip; SHA-256 of the file while reading). One Arrow table per symbol with **every** message from the start of the feed, all decoded fields (`schema` doc table). `ingest.json` records the raw file hash, counts by type, length errors, stock-directory facts (round lot, LULD tier, …) and output hashes |
| Replay (steps 2–5) | `replay.rs`, `export.rs`, tool `itch-replay` | Replays a symbol-day from the feed start through the engine, never seeding. Writes the integrity report (quarantine rule `Integrity::clean`), the trades table (aggressor groups with pre- and post-trade quotes) and LOBSTER rows with 10-level books. Optional outputs: LOBSTER CSV, a row-by-row comparison with a BRACE `.npz`, and `--m2-check` |
| Replay source | `source.rs` | Kernel `ReplaySource` over an ingested table, read lazily. ITCH messages become replay messages; trading-state changes become halt / resume |
| M2 engine | `crates/mscl-engine` `replay_m2` | Replay with injection (§2). The resting-fill code of the matching path is split into `exec_begin` / `exec_end` and shared |
| Kernel | `crates/mscl-kernel` | `add_replay`, `set_warm_start`. `Publisher::glimpse` builds the snapshot a joining subscriber receives, delivered as `DeliveryKind::Glimpse`. Recorder hooks `replay` and `warm_end`. Kernel order ids start at 2⁴⁰ in replay runs |
| Logs | `crates/mscl-io` | Replay rows in `arrivals` (`ReplayAdd` …); `verify_log` replays them through `replay_m2` |
| Python | `Simulation.add_itch_replay(path, warm_until_ns, end_ns)` | The configuration records the table's SHA-256, the warm start and the mode |
| Cluster | `scripts/cluster/n65_itch_array.sh`, `n65_itch_m2check.sh`, `itch_days.txt`, `aggregate_itch.py` | One SLURM task per raw day |

## 2. Replay with injection (M2)

The rules follow `simulator_architecture.md` §3, with two additions marked *new*. They are recorded as AS-28.

| Real message | M2 handling |
|---|---|
| Execution of order R at price p, side s | **(new) Redirect:** first fills simulated orders with priority over R, either at a better price on s (the sweep traded through them) or at p ahead of R. Then R, exactly as in pure replay. Volume R no longer has (consumed by a simulated aggressor) moves to the next order in the queue, or is dropped if the level is empty |
| Cancel / partial cancel / delete of R | Applied to what is left of R; cancels of consumed volume are dropped |
| End of R's life in the real stream | **(new)** Simulated volume still on R (left by a redirect) is removed with it, so no phantom liquidity persists |
| Add crossing resting simulated liquidity | Trades against it first; the rest rests (rule (c)) |
| Hidden trade | As in pure replay |

**Properties checked:**
* **Equivalence.** Without simulated orders, M2 gives exactly pure replay's output, so M1 is M2 without strategies.
* **Fill rule.** A single resting simulated order receives exactly the fills of the exact-queue reference (variant
  *exact*, rules (a)–(c)). M2 therefore *is* the EXP-5 reference, made available to any strategy.
* **What M2 is not.** The real flow does not react to strategy orders, so M2 is a mechanical lower bound on impact.
  Test PR-2 shows the extreme: a taker buying 100 shares every 100 ms empties PEP's whole ask side within minutes,
  up to market makers' stub quotes at $199,999.99. Large orders need M3.

**Warm start.**
* The real stream builds the book silently until t₀; nothing is delivered and the background does not run.
* Strategies then start at t₀ and each receives a Glimpse of its view (MBO: every visible order in queue order;
  MBP-N: the levels; L1: the BBO) after its own feed latency, like a participant joining mid-day.

## 3. Results on all raw ITCH days (n65; `runs/stage6_inc5/itch_summary.json`)

**Coverage:** 20 raw days from Jan 2019 to Jun 2026; 25 symbols, with FB before its 2022 rename to META.

| Check | Result |
|---|---|
| Ingestion: raw messages decoded | **11,412,450,574**; length errors 0; unknown types 0; time-stamp decreases 0 |
| Symbol-days replayed from the feed start | **491** |
| Integrity: unknown references, seeds, engine anomalies | **0 / 0 / 0** |
| Crossed or locked visible book (before 09:30 / 09:30–16:00 / after 16:00) | **0 / 0 / 0** |
| LOBSTER rows and 10-level books (09:30–16:00) compared with BRACE `itch_to_lobster.py` rebuilds of the same raw files | **751,788,788 rows on 491 symbol-days: 0 differences** |
| M2 vs pure replay (`--m2-check`), every message of every symbol-day | **623,093,536 messages: 0 differences** |
| Visible executions at 09:30–16:00 not at the best price | 38 in total |
| Trades table (aggressor groups and crosses) | 17,375,819 rows |
| Strict FIFO (10:00–15:30; EV-07) | **98.17 %** (13.49 M of 13.74 M). PFE 94.1 %, VZ 94.7 %, NFLX 95.4 %, T 95.9 %, CMCSA 96.2 %, INTC 97.0 % … TSLA 99.65 %, ADBE 99.77 % |

**Two independent implementations agree.** Two decoders of the same raw files are compared:
* BRACE: a C filter plus a Python book;
* T-D1: Rust ITCH parsing plus the v2 engine.

Their outputs are identical on every row and every book level of every symbol-day. That validates the new
pipeline, the LOBSTER export conventions and the engine's replay mode at once.

**New finding (EV-07, T-M2).**
* With complete data from the feed start, strict FIFO still explains only 98.17 % of executions, the same as with
  partial data.
* The gap is therefore **not** an artefact of unknown pre-09:30 orders.
* T-M2 narrows to priority classes (ELO) or reserve-refresh semantics.

**38 executions off the best.** These 38 visible executions in 09:30–16:00 are not at their side's best price. They
are very likely the opening and closing crosses (09:30:00 and 16:00:00 are inside the window). They are not
quarantined because they are not book errors; they are left for the T-M2 / auction study.

**Ingestion speed** (one core per raw day):
* **Recent nodes** (Xeon E5-2650 v4): 1.4–2.5 M messages/s, including gzip.
* **Old nodes** (n91, Xeon E5620, five tasks at once): 0.15–0.5 M/s.
* **Largest day:** 17.9 GB compressed, 1.3 billion messages, in 46 min on n91.
* **Replay of a symbol-day:** median 2.3 s.

**Three extra December 2025 days** (16–18 Dec, 48 symbol-days) have BRACE rebuilds but no raw file on n65, so T-D1
does not cover them.

## 4. Test results

| Test | What it checks | Result |
|---|---|---|
| D-1 Ingestion | Synthetic feed with two symbols: only the requested symbol's messages plus system events; global file sequence numbers; decoded U link, C price and printable flag, Q cross, F MPID; directory facts | **pass** |
| D-2 Replay rows | Synthetic day covering every message type and the 16:00 boundary: every LOBSTER row and 10-level book against hand-computed values; trades (aggressor side, VWAP notional, pre- and post-trade quotes); clean integrity; FIFO counts | **exact** |
| D-3 No seeding | Unknown references and duplicate adds are integrity failures, never seeds | **pass** |
| M2-1 Equivalence | `replay_m2` = `replay` on 4 synthetic 60k-message streams (derived from matching-engine runs) | **identical** |
| M2-2…M2-5 Rules | Same-price redirect and phantom removal; trade-through redirect; consumed order (excess moves, then dropped; cancel dropped); crossing add | **exact** |
| M2-6 Exact-queue | 300 random single passive orders on synthetic data: M2 fills = independent tracker, message by message | **identical** |
| R-1 Kernel replay | AMD, 30 Dec 2019, whole day through the kernel: identical to the engine's pure replay (> 1 M events) | **identical** |
| R-2 Warm start + M2 + views | PEP, warm start at 09:30, four chaos strategies (MBO, MBP-5, L1, snapshot) trading for 30 min. Every view equals the publisher's after the same feed batch, starting with the Glimpse. Every M2 adjustment occurs: redirect 7,446, excess moved 1,491, dropped 29,245, cancels dropped 4,392, phantom 3,630, crossing adds 144. The logged run verifies (372 k arrivals, 0 mismatches) | **pass** |
| R-3 Exact-queue on real data | PEP: 200 random entries, 198 filled; M2 fills = tracker | **identical** |
| Glimpse | MBO, MBP and L1 snapshots rebuild the publisher's view (`mscl-md` unit test) | **pass** |
| PR-1…PR-4 (Python) | View check after a warm start on real data; a Python taker trading against the real book whose logged run verifies; determinism; whole-day pure replay without anomalies | **pass** |
| n65 runs | §3 | **0 failures in 491 symbol-days** |
| Regression | Engine conformance, fuzz and the Rust-vs-Python differential after the `exec_begin` / `exec_end` refactor (900,000 messages identical; injected bugs still detected); all workspace Rust and Python tests; clippy; fmt | **pass, clean** |

## 5. Replay speed (`runs/stage6_inc5/replay_throughput.jsonl`; login node, through Python)

| Symbol (30 Dec 2019) | Pure replay, whole day | Warm start 09:30 + Python MBO strategy to 16:00 | Same with an L1 strategy |
|---|---|---|---|
| PEP (0.23 M messages) | 0.19 s (1.2 M msg/s) | 0.45 s | 0.26 s |
| INTC (0.79 M) | 0.46 s (1.7 M msg/s) | 1.71 s | 1.09 s |
| AAPL (1.62 M) | 0.99 s (1.6 M msg/s) | 3.35 s | 1.96 s |

## 6. Design decisions and assumptions

* **D-T1. Arrow IPC instead of parquet** for the derived tables, consistent with the run logs (`data_requirements.md`
  §3 updated).
* **D-T2. Never seed in the T-D1 replay.** Replay starts at the feed start; an unknown reference is an integrity
  failure.
* **D-T3. LOBSTER conventions as in BRACE:**
  * cross: id 0, direction 0, size capped at 2³²−1;
  * halt: type 7, price −1 / 0 / 1;
  * replace: deletion plus add.
  The CSV has nanosecond times.
* **AS-28.** The M2 adjustment rules (§2).
* **AS-29.** In replay runs, simulated ids are ≥ 2⁴⁰, so they are recognisable by range. This only matters with
  several strategies.

## 7. Remaining Stage 6 work (gate G6)

| Item | Status |
|---|---|
| Kernel, market data, Python bindings, logs and manifests | ✓ increments 2–4 |
| T-D1 Nasdaq ITCH, replay M1 / M2, warm start, LOBSTER export | ✓ this increment |
| IEX DEEP+ and CHI-X converters in v2 (BRACE rebuilds still used) | open |
| Differential test at 10⁷ messages; JSONL conformance vectors; MR-1 (real aggressors re-matched by the engine) | open |
| T-M2 (ELO vs reserve refresh) | open; artefact ruled out (§3) |

## 8. Reproduce

```bash
cd mscl_v2 && export PATH=$HOME/.cargo/bin:$PATH
cargo test --release                       # includes D-*, M2-*, R-* (R-* need data/nasdaq/itch/2019-12-30)
.venv/bin/maturin develop --release && .venv/bin/python -m pytest python/tests -q
# n65 (static musl build of itch-ingest / itch-replay copied to /wd/users/s24124/mscl_v2/bin):
sbatch --array=0-19%8 scripts/cluster/n65_itch_array.sh      # ingest + replay + BRACE comparison
sbatch --array=0-19%8 scripts/cluster/n65_itch_m2check.sh    # replay pass with --m2-check
python3 scripts/cluster/aggregate_itch.py data/nasdaq/itch > runs/stage6_inc5/itch_summary.json
```
