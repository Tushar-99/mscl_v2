# Data requirements

This is the Stage 4 deliverable. It sets out:
* what data each mechanism needs (§1);
* how much data the estimates need (§2);
* the end-to-end pipeline (§3);
* what cannot be supported (§4).

The dataset choice is in `dataset_comparison.md`, and the calibration procedure in `calibration_methodology.md`.

## 1. Mechanism → data needed

| Mechanism | Minimum data | Field-level needs | On hand? (EV-10) |
|---|---|---|---|
| Order arrivals, placement, sizes | MBO with order IDs, ns timestamps, message order | Add messages with price, size, side | ✓ Nasdaq ITCH (23 days), IEX DEEP+ |
| Cancellations (which order) | MBO with order IDs | Cancel / delete with the order ID; order age | ✓ |
| Replace semantics | MBO with replace linkage | ITCH `U` old → new reference | ◐ raw ITCH has it; the converter drops the link (audit §4, task T-D1) |
| Queue position, FIFO consistency | MBO + matching-engine message order | Execution references to resting order IDs | ✓ (EV-07) |
| Hidden liquidity | Hidden-execution messages | ITCH `P` with price, side, size | ✓ (executions only; resting volume unobservable, AS-09) |
| Priority classes (ELO) | Flags not disseminated | — | ✗ inferred statistically (EV-07, DR-21) |
| Marketable orders and sweeps | Executions grouped per aggressor | Same-ns execution bursts; match numbers | ◐ aggressor grouping by (ts, side) burst; exact for ITCH match sequences |
| Intraday seasonality | Many days per stock | Full session | ◐ 23 days (thin) |
| State-dependent intensities | Enough occupation time in each state cell | — | ◐ rare cells need more days (§2) |
| Signed-flow memory | Long contiguous days | Trade signs (aggressor side) | ✓ (sign known from the resting side) |
| Metaorders | Account- or broker-level execution records | — | ✗ (AS-08). CHI-X broker IDs give partial evidence |
| Market-maker identification | MPID or broker attribution | ITCH `F`; CHI-X broker | ◐ raw on hand; converter task T-D1 |
| Auctions | Imbalance and cross messages | NOII (`I`), cross (`Q`) | ◐ raw ITCH has them; not parsed (DR-19) |
| LULD bands, halts | LULD and trading-action messages | `J`, `H` | ◐ `H` parsed, `J` not |
| Away-market prices (NBBO) | Consolidated quotes (SIP) or other venues' feeds | — | ◐ BX / PSX ITCH for 9 days; no SIP on hand |
| Fees | Published fee schedules by date | — | ✗ must be collected (`lob_mechanics.md` §2.8) |
| Strategy latency | The strategy's own gateway logs | Send / ack / fill timestamps | ✗ user-supplied (AS-10) |
| Validation of a specific strategy's fills | The strategy's live or paper-trading fills | Order and fill records | ✗ user-supplied (`strategy_testing.md` §8) |

## 2. How much data

* **Unit.** The estimation unit is the stock-day. Inference uses day-block resampling, so the number of **days** sets
  the precision, not the number of events.
* **Event counts are large.** 1.4–8.4 M messages per day for liquid names (EV-01).
* **Rare states are the binding constraint:** wide spreads for large-tick names, deep queue depletion, high
  volatility.

| Purpose | Minimum | Recommended | Reason |
|---|---|---|---|
| Calibration block (per stock) | 40 contiguous trading days | 120 (≈ 6 months) | Seasonality bins (78 five-min bins × days); rare-state occupation; day-block bootstrap needs ≥ 30 blocks for stable percentile intervals (`mscl_lob` used wild bootstrap below 30) |
| Tuning block | 10 days | 20 | Model selection, simulated moments |
| Confirmation block (untouched) | 10 days | 20 + a later-era block | Frozen evaluation (C-01) |
| Stress days | All days in the top decile of daily volatility within the period, plus named events | ≥ 10 per regime | EXP-8 |
| Stocks | 4 (2 small-tick, 2 large-tick) | 12–20 across tick regimes, price levels, liquidity | EXP-10 robustness |
| Eras | 1 | 2 (e.g. 2024 and 2025–26) | Non-stationarity (`mscl_lob` M-7) |

**Gap.** The 23 Nasdaq sample days on hand (2019–2026, non-contiguous) satisfy none of the "minimum" rows for a
single era. They suffice for:
* method development;
* engine conformance;
* the EV probes;
* the first selection screens.

They do not suffice for calibrated claims. Data acquisition (`dataset_comparison.md` §4) is a Stage 4 gate.

## 3. Pipeline (brief §7, steps 1–12)

```
raw feed ─1─► ingest ─2─► integrity ─3─► events ─4─► book ─5─► trade/quote ─6─► seasonality ─7─► order flow
                                                                                                  │
              12 ◄─ independent OOS validation ◄─11─ uncertainty ◄─10─ impact/liquidity ◄─9─ execution ◄─8─ queues
```

| Step | Content | Output | Checks / gate |
|---|---|---|---|
| 1. Ingestion | Decode ITCH 5.0 (or DEEP+, MDP3) for selected symbols. Keep **all** message types incl. `U` linkage, `C` execution price and printable flag, `F` MPID, `P`, `Q`, `I`, `J`, `H` (extends the BRACE filter / converter; T-D1) | Per stock-day Arrow table of raw messages with (ts_ns, file sequence) | MD5 of the raw file; message counts by type |
| 2. Integrity | Sequence continuity; unknown references; negative sizes; crossed books; executions off the best; FIFO consistency (EV-07); timestamp monotonicity; halts | Integrity report per stock-day; exclusion list with reasons | Days with unknown_ref > 0 or crossed rows > 0 outside known artefacts are quarantined, never silently repaired |
| 3. Event reconstruction | Map messages to v2 events (ADD / CANCEL / partial / REPLACE / EXECUTE / HIDDEN_EXEC); group executions into aggressor orders by (ts, side, consecutive sequence) | Event table with aggressor IDs | Group-size distribution; comparison with match numbers where available |
| 4. Book reconstruction | Replay through the v2 engine in replay mode (M1) | MBO book state at every event; derived MBP-10, L1 | RC-1: equals the converter's 10-level snapshots (0 mismatches) |
| 5. Trade / quote alignment | Align trades with the pre-trade book (aggressor side, levels consumed, hidden part) | Trade table with pre- / post-trade state | Every execution maps to one aggressor group |
| 6. Intraday patterns | Seasonality of event rates, spread, depth and volatility by 1-min / 5-min bin | s_e(τ), seasonal baselines | Day-to-day stability (R2R) |
| 7. Order-flow estimation | Intensities, kernels, marks, cancel models (`parameter_estimation.md`) | Parameter set ψ with standard errors | Held-out likelihood; time-rescaling GOF |
| 8. Queue dynamics | Queue-advance curves, depletion times, cancel position profiles from real data; hypothetical-order replay references | Reference curves with bands | — |
| 9. Execution-model calibration | Nothing tuned to fills. Simulated fills are compared with the replay references (Experiment 5); only the cancel order-selection model (DR-05) and the latency defaults are touched, and only on tuning days | Accept / reject of DR-05 variant | Tuning-day use logged |
| 10. Liquidity and impact | Event response functions, OFI slopes, sweep-recovery curves (real); M_t feedback estimates | Targets + feedback parameters | Identifiability report (`calibration_methodology.md` §6) |
| 11. Parameter uncertainty | Day-block bootstrap of the whole estimation chain (B ≥ 200) | Parameter draws ψ^(b) | Coverage check on synthetic data (Experiment 2a) |
| 12. Independent OOS validation | Frozen simulator on untouched confirmation days | Benchmark report | Pre-registered (`reproducibility_protocol.md`) |

**Implemented for Nasdaq TotalView-ITCH 5.0** (Stage 6 increment 5, task T-D1; `crates/mscl-data`;
`reports/stage6_increment5.md`):
* **Step 1:** `itch-ingest` writes one Arrow table of every message per symbol-day, from the start of the feed, plus
  `ingest.json` with the raw file's SHA-256 and message counts by type.
* **Steps 2–5:** `itch-replay` replays a symbol-day from the feed start and writes:
  * an integrity report (quarantine rule: `Integrity::clean`);
  * the trades table (aggressor groups with pre- and post-trade quotes);
  * optionally, the LOBSTER export.
* **Location:** the tables live in `data/nasdaq/itch/<date>/` as Arrow IPC (not parquet), consistent with the run
  logs.
* **Not yet done:** IEX DEEP+ and CHI-X still use the BRACE rebuilds.

**Steps 3–5 as estimation and benchmark input** (Stage 7 increment 1; `crates/mscl-flow`;
`reports/stage7_increment1.md`): `flow-extract` replays a symbol-day and records it with the flow observer, the code
that also records simulations. Outputs in `data/flow/real/<date>/<SYM>.*`:
* `flow.arrow`: one row per book-changing event (ADD / CANCEL / PCANCEL / MKT aggressor group), with offsets, queue
  position, age and the book state before it;
* `orders.arrow`: order lifetimes;
* `grid.arrow`: the book every 100 ms;
* `flow.json`: counts and exact exposure integrals.

All 491 symbol-days were extracted on n65, all clean (`runs/stage7_inc1/flow_extract_summary.json`).

**Increment 2 additions** (all 491 symbol-days re-extracted; existing columns unchanged):
* the **population P** of the cancellation models: orders placed 1 … 200 ticks from the opposite best (`pop` on ADD
  and cancel rows and on lifetimes);
* each order's **reference best** (the same-side best just after it came to rest) and its **drift** (ticks the
  same-side best has since moved away from it) on cancel rows and at the end of its life (`ref_best`, `drift`,
  `drift_end`);
* exact exposures of P by current distance from the opposite best (with "beyond 200" and "no reference" classes)
  and by drift (`pop_orders`, `pop_noref`, `pop_drift` in `flow.json`).

**Increment 3 additions** (all 491 symbol-days re-extracted again; existing columns unchanged): exposures of P at the
same-side best by queue third × level size (`pop_best`), by birth class × age bin × (queue third × imbalance bin × own
L1 size bin) (`pop_best_age`) and behind the best by birth class × age bin × distance bin (`pop_away_age`, settled
lazily when the side's best moves or the order ends): the joint exposures of the stratified cancellation hazard
(`order_flow_models.md` §5.2). At-best plus behind-best exposure equals the population's lifetimes from the orders
table (to 10⁻¹² relative on the local days).

**Storage.** Raw files stay read-only where they are (`/wd/users/s24124/BRACE/data/...` on n65). Derived event
tables live in `mscl_v2/data/<venue>/<stock>/<date>.parquet` with a manifest of hashes.

## 4. What the data cannot support (documented, not filled)

| Mechanism | Why not | Consequence |
|---|---|---|
| Resting hidden volume | Not disseminated | Hidden lifetime assumed (AS-09); sensitivity reported |
| Metaorder identities and sizes | No account IDs | L-B identified only indirectly; impact laws are diagnostics only (AS-08) |
| ELO flags | Not disseminated | Priority classes inferred statistically (DR-21) |
| Participant latency | Not public | Latency profiles are assumptions unless the user supplies logs (AS-10) |
| Away-market moves (US equities) | Single-venue data | Price fidelity tested in EXP-4; DR-22 optional |
| Off-exchange (TRF) volume | Not in ITCH | V_D in impact diagnostics uses on-venue volume and is labelled as such |
| Strategy-specific market reaction | Requires the strategy's own live data | Simulation results are not deployment evidence (S-03) |

These are copied into `assumptions_and_limitations.md` with IDs.
