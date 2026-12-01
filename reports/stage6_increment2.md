# Stage 6, increment 2: event kernel and market-data publisher

**Date:** 1 Dec 2026.

**Scope:** the second increment of roadmap Stage 6 (`implementation_roadmap.md`), the `mscl-kernel` and `mscl-md`
crates.

**Delivered:**
* a discrete-event kernel with keyed counter-based RNG streams, latency layers, FIFO channels and anonymous
  exchange order ids;
* agent (strategy) and background interfaces;
* a market-data publisher with MBO, MBP-N, L1 and snapshot feeds, and subscriber-side local books;
* tests K-1…K-12, a multi-seed soak, a NumPy cross-check of the RNG, cross-machine determinism and kernel throughput.

**Not yet delivered:** Python bindings (`mscl-py`), Arrow logs and run manifests (`mscl-io`), the replay source inside
the kernel (`mscl-replay`, M1 / M2), converter task T-D1 (§6).

**Increment 1:** `reports/stage6_increment1.md` (engine, book, profile, replay conformance).

## 1. What was built

| Component | Location | Content |
|---|---|---|
| RNG | `crates/mscl-kernel/src/rng.rs` | Philox4x64-10, keyed by (seed, run); counter (n, 0, stream, sub); stream registry; uniform, normal, exponential, exact bounded integers; portable `libm` |
| Latency | `crates/mscl-kernel/src/latency.rs`, `configs/latency/*.json` | Five layers per strategy (entry, cancel, ack, feed, compute). Distributions: constant, shifted lognormal (by median and 99th percentile), ABIDES cubic, empirical bootstrap, load-dependent (eq. 14). Built-in profiles `colo_fast`, `colo_typical`, `remote` (AS-10) |
| Kernel | `crates/mscl-kernel/src/lib.rs` | `Sim`: one priority queue over arrivals, deliveries, timers, background wake-ups, scripted messages and snapshot ticks. Exposes the `Agent` trait with `Ctx` (strategy handle), the `Background` trait with `BgView` (privileged book access), `Recorder` with `HashRecorder` (SHA-256 event log), and scripted sources |
| Market data | `crates/mscl-md/src/lib.rs` | `Publisher` (feed from public engine events only), `PublicBook` (order-level reconstruction), `LocalBook` (subscriber view), `Subscription` {None, L1, MBP-N, MBO, Snapshot(N, Δ)}, `MdMsg` |
| Test traffic | `crates/mscl-kernel/src/testkit.rs` | `PoissonNoise` background (not a calibrated model) and `ChaosAgent`, a randomised strategy that checks its own report stream and records its views |
| Tools | `crates/mscl-tools/src/bin/mscl_sim.rs`, `rng_dump.rs`; `python/tests/rng_crosscheck.py` | Simulation runner (hash, throughput); RNG dump; NumPy cross-check |

**Firewall by construction:**
* `mscl-md` depends on `mscl-core` only, so it cannot see the engine's book;
* strategies hold only `Ctx`: local time, a `LocalBook` built from messages delivered to them, their own RNG stream
  and the action methods;
* the engine's book is reachable only through `BgView` (background components) and `Sim::engine()` (tests and
  recorders). Neither will be exported by the Python bindings.

## 2. Design decisions made in this increment

| Id | Decision | Reason | Recorded in |
|---|---|---|---|
| K-D1 | **Philox4x64-10** (DR-16 allowed "Philox-4x32 or PCG64") | NumPy implements exactly this generator, which gives an independent known-answer oracle. Python strategies and analysis code can reproduce any kernel draw bit for bit | `reproducibility_protocol.md` §3 |
| K-D2 | **Addressable draws.** Key = (seed, run); counter = (n, 0, stream, sub). One block per latency draw, per background wake-up and per tie key. Tie keys are addressed by (source, that source's message index) | Adding a strategy changes no other source's draws, so common random numbers hold by construction (K-3) | `reproducibility_protocol.md` §3 |
| K-D3 | **Portable `libm`** for log / exp / cos | The C library's results differ in the last bits (Python vs kernel: up to 6.7 × 10⁻¹⁶ in Box–Muller normals). With `libm`, glibc and musl builds give identical logs (K-9) | `reproducibility_protocol.md` §3 |
| K-D4 | **FIFO channels per strategy:** order entry (including cancels), execution reports, market data. Arrival = max(send + latency, previous arrival) | OUCH / FIX sessions run over TCP and the ITCH feed is a sequenced MoldUDP64 stream, so all three are in order. With independent latency draws, a cancel could otherwise overtake the order it cancels, or feed messages could arrive out of sequence | `queue_dynamics_and_execution.md` §5.5 |
| K-D5 | **One latency draw per packet:** all market-data messages of one engine batch share one feed draw; all reports of a batch share one ack draw | A packet is delivered whole; a strategy never sees half of a sweep | same |
| K-D6 | **Exchange order ids** assigned by the kernel from one global counter at engine arrival; strategies use client order ids that the kernel maps | Public MBO ids must not reveal owners (firewall, `strategy_interface.md` §4). Nasdaq also assigns order reference numbers itself | `strategy_interface.md` §5 |
| K-D7 | **Same-nanosecond order.** Arrivals use a random tie key (AS-04), and consecutive same-ns messages of one source keep their key. Deliveries, timers and snapshot ticks use tie 0, so they come first at equal time | Fairness without breaking per-source FIFO; a fixed, deterministic rule for events that are causally independent | `matching_engine_specification.md` §5 |
| K-D8 | **MBP-N and L1 per batch.** Trades first, then changed levels; a price leaving the window is sent with quantity 0. MBO subscribers infer queue order from feed arrival order | Like CME MDP3 packets. A real MBO subscriber cannot see ELO classes or hidden orders, so its queue estimate is by arrival | `strategy_interface.md` §3 |
| K-D9 | **`CancelReject` names the replacement** (`new_cl`) when the refused request was a replace | Found by the chaos test: without it a strategy cannot learn that its replacement never existed. FIX does the same with `CxlRejResponseTo` | `strategy_interface.md` §5 |
| K-D10 | **Stream registry.** Stream 7 is split by sub-stream into entry (2·owner) and cancel (2·owner + 1); new stream 10 is the strategy computation delay | Separate layers must not share draws | `reproducibility_protocol.md` §3 |
| K-D11 | **Background components** read the true book with no latency. Their messages reach the engine at their wake-up time, with ids from the same global counter | AS-05: reaction delay is inside the estimated intensities | `software_architecture.md` §3 |

## 3. Test results

| Test | What it checks | Result |
|---|---|---|
| K-1 Philox known answers | Random123 `kat_vectors` for philox4x64-10 (3) and a NumPy vector with a non-trivial key and counter | **pass** |
| K-1b NumPy cross-check (`python/tests/rng_crosscheck.py`) | 5 keys (including all-ones keys and sub-stream 2³²) × 1,003 words, crossing block boundaries | **words and uniforms identical**; normals agree to 6.7 × 10⁻¹⁶ (Python uses the C library's log / cos) |
| K-2 Distributions | Uniform open interval (exact end points) and moments; normal KS test (n = 200,000, 1 % level); bounded integers χ²; lognormal median and p99 within 2 % / 5 %; cubic median against its closed form within 1 %; empirical bootstrap frequencies; load term zero below r̄ and linear above | **pass** |
| K-3 Common random numbers | Background wake-up times and per-wake mark blocks are identical with and without 4 strategies (≈ 30,000 wake-ups); the strategies do change what the background sends | **pass** |
| K-4 Kernel transparency | Scripted stream through the kernel, no agents, 3 × 100,000 messages: identical arrival order and identical engine output to calling the engine directly | **pass** |
| K-5 Causality and FIFO | Every delivery ≥ engine time + the layer's minimum latency; per-channel delivery times non-decreasing; every strategy message reaches the engine at the promised time, in send order | **pass** |
| K-6 View check (core of T-19) | After every delivered packet, each subscriber's `LocalBook` equals the publisher's book after the same feed batch: MBO (every order in queue order), MBP-5, L1, Snapshot(3, 1 ms). The publisher's book equals the engine's displayed book after every kernel event (levels), and order by order every 1,000 events | **pass** |
| K-7 Race sequence (T-17 through the kernel) | Exact report sequence and times when a background buyer fills a strategy order while its cancel is in flight: Ack +7 µs, two fills, `TooLate`, `Unknown` for a never-sent id, L1 feed 4 µs behind | **pass** |
| K-8 Tie fairness | 4,000 identical same-nanosecond races between two strategies: strategy 1 won 1,944 (0.486; bound 0.5 ± 0.032). The same seed gives the same winner | **pass** |
| K-9 Determinism | Same (seed, run) → identical SHA-256 of arrivals, engine events, deliveries and actions; a different seed or run → different | **pass** |
| K-9b Cross-machine | `mscl-sim 2026 30 20000 4 mbo colo_typical`: 6,256,001 records, SHA-256 `7586707066496c08…bc9653d8` from the login-node glibc build, the login-node musl build and the musl build on n65 node n89 (Xeon E5620, 2010, no AVX2) | **bitwise identical** |
| K-10 Anonymous ids | Exchange order ids strictly increase in engine arrival order across all sources | **pass** |
| K-11 Load-dependent latency | Mean feed lag < 20 µs at 500 msg/s and > 1.5 ms at 20,000 msg/s for κ = 1, r̄ = 1,000/s, L_cong = 100 µs | **pass** |
| K-12 Snapshot cadence | Snapshots at exactly start + k·Δ engine time; each snapshot leaves the subscriber's book equal to the publisher's top-N | **pass** |
| Sessions | Session changes reach a strategy with no data subscription; an order sent into a halt is rejected (`Session`) | **pass** |
| FIFO stress | 2,000 submit-then-cancel pairs, entry latency median 200 µs (p99 5 ms) and cancel latency 100 ns: 2,000 `CancelAck`, 0 `Unknown` | **pass** |
| Soak (`k05_soak_many_seeds`, ignored by default) | K-5, K-6 and K-10 over 32 seeds × 60 s on 16 threads, publisher vs engine after every kernel event: 92.2 M kernel events, 21.9 M engine arrivals, 49.9 M subscriber views checked | **0 violations** |
| Regression | Increment-1 tests (conformance, fuzz, determinism); Rust vs Python differential (quick: 900,000 messages identical); `cargo clippy --all-targets`, `cargo fmt --check` | **pass, clean** |

**Coverage of the races in `strategy_interface.md` §5** (chaos run, seed 2026, 20 s, 4 strategies):
* 60,509 fills, of which 9,226 arrived while a cancel was in flight;
* 6,169 `TooLate` answers and 87 post-only rejects caused by the market moving during entry latency;
* 910 `Unknown` answers: 452 races with a refused replacement and 458 deliberately unknown ids. None concerned an
  order the strategy held as pending or live; that case is a test failure.

### 3.1 Defects found and fixed during the increment

1. **The uniform draw could return exactly 1.0** (probability 2⁻⁵³). 53 random bits plus a half step round up at the
   top. The fix uses 52 bits, so both end points are exactly representable.
2. **`CancelReject` for a refused replace did not name the replacement** (K-D9). The chaos agent kept cancelling
   replacements that never existed: 17,881 `Unknown` answers before the fix, 0 for pending or live orders after it.

## 4. Throughput (EXP-13, kernel)

* **Setup:** login node, 1 core; `mscl-sim … --no-hash`.
* **Traffic:** `PoissonNoise` at 20,000 msg/s plus chaos strategies acting about every 1 ms and on trades.
* **Simulated time:** 60 s.

| Strategies × subscription | Engine arrivals / s | Kernel events / s | Simulated s per wall s |
|---|---|---|---|
| 0 (background only) | 2.33 M | 2.33 M | 117 |
| 1 × MBO | 0.70 M | 1.48 M | 33 |
| 4 × MBO | 0.32 M | 1.62 M | 12 |
| 4 × MBP-10 | 0.31 M | 1.57 M | 12 |
| 4 × L1 | 0.45 M | 1.52 M | 17 |
| 16 × L1 | 0.15 M | 1.26 M | 2.3 |

* **Targets** (P-01: full simulation ≥ 100 k events/s/core, planning value 300 k; P-02: a liquid stock-day of 2–8 M
  messages in ≤ 2 min): met. Four MBO strategies process a 4 M-message day in about 13 s.
* **With hashing on**, `serde_json` dominates. On n89 (2010 CPU) the hashed run gave 265 k kernel events/s.
* **Caveats:**
  * the test books are thin (10–20 resting orders), as in increment 1;
  * the flow sampler (Stage 7) and Python callbacks (`mscl-py`) will add cost.
* **Known optimisation.** With one MBO subscriber, each message is reconstructed twice at order level (publisher and
  subscriber), and each packet allocates a few small lists. A price ladder and reusable buffers would recover much of
  the gap between the first two rows.

## 5. Updates to the design documents

* `reproducibility_protocol.md` §3: generator, keying, counter layout, NumPy recipe, stream registry (K-D1–K-D3,
  K-D10).
* `queue_dynamics_and_execution.md` §5.5: FIFO channels and one draw per packet (K-D4, K-D5); built-in profile
  values.
* `strategy_interface.md` §3, §5: client vs exchange ids, `CancelReject.new_cl`, queue order inferred by MBO
  subscribers (K-D6, K-D8, K-D9).
* `matching_engine_specification.md` §5: the implemented ordering key (K-D7).
* `software_architecture.md` §3: implementation status of the kernel.
* `assumptions_and_limitations.md`: AS-26 (FIFO channels, packet-level latency) and AS-27 (one clock, no skew or
  packet loss).
* `validation_checklist.md`, `implementation_roadmap.md`, `README.md`: status.

## 6. Remaining Stage 6 work (gate G6)

| Item | Status |
|---|---|
| `mscl-kernel` (event queue, latency layers, RNG streams) | ✓ (this increment) |
| `mscl-md` (MBO / MBP / L1 publisher, per-subscriber delivery) | ✓ (this increment) |
| `mscl-py` (PyO3 bindings: `Simulation`, `Context`, messages; numpy `Philox` for the strategy stream) | **next** |
| `mscl-io` (Arrow event logs, run manifests with config and code hashes) | next |
| `mscl-replay` (M1 / M2 sources in the kernel; hypothetical-order tracker) and T-D1 (converter from 04:00 with U links, C prices, MPID, NOII, LULD) | next. Pre-09:30 orders are known to the engine as silent seeds, so an MBO subscriber cannot be given a consistent view of a replayed day until T-D1 |
| Differential testing at 10⁷ messages; JSONL conformance vectors; MR-1 | open (increment 1 list) |

**Not modelled** (documented as AS-27 / GAP-7):
* clock skew between strategy and exchange;
* packet loss and gap recovery;
* gateway throttling and order-entry rate limits (ST-11 / ST-12 will add the stress versions).

## 7. Reproduce

```bash
cd mscl_v2
export PATH=$HOME/.cargo/bin:$PATH
cargo test --release                                                 # all crates, including K-1…K-12
MSCL_SOAK_SEEDS=32 MSCL_SOAK_SECONDS=60 MSCL_SOAK_THREADS=16 \
  cargo test --release -p mscl-kernel --test kernel -- --ignored k05_soak --nocapture
cargo build --release -p mscl-tools
/home/s24124/mscl_lob/.venv/bin/python python/tests/rng_crosscheck.py  # NumPy oracle (numpy 1.26.4)
./target/release/mscl-sim 2026 30 20000 4 mbo colo_typical          # hash 7586707066496c08…bc9653d8
./target/release/mscl-sim 2026 60 20000 4 mbo colo_typical --no-hash  # throughput
# cross-machine: cargo build --release --target x86_64-unknown-linux-musl -p mscl-tools --bin mscl-sim,
# copy to /wd/users/s24124/mscl_v2/bin/ and run with sbatch on n65 (runs/stage6/README.md)
```
