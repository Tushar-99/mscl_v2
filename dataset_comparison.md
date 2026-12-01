# Dataset comparison

This is the Stage 4 deliverable for brief §7. It covers which datasets can support realistic order-book
reconstruction, calibration and independent validation, and what to acquire.

**Sources.** The "On hand" column comes from the n65 inventory (EV-10, read-only listing, 1 Dec 2026). Vendor facts
marked (verified) were checked online on 1 Dec 2026. Prices change and must be re-quoted before purchase.

## 1. Comparison

| Dataset | Granularity | Order IDs | Timestamp | Coverage | Licence / access | On hand | Suitable for |
|---|---|---|---|---|---|---|---|
| **Nasdaq TotalView-ITCH 5.0, public sample files** | Full MBO, all message types | ✓ | ns, matching engine | A few days per year, all Nasdaq symbols (emi.nasdaq.com, verified) | Free sample files; redistribution terms unverified (`mscl_lob` R-2) | 23 days (2019–2026), rebuilt for 20 symbols | Method development, engine conformance, EV probes; **not** enough contiguous days for calibration |
| **Nasdaq historical TotalView-ITCH (direct)** | Full MBO | ✓ | ns | Long history | Paid (Nasdaq price list) | ✗ | Full calibration |
| **Databento XNAS.ITCH (MBO schema)** | Normalised MBO from TotalView-ITCH | ✓ | ns | Since May 2018, T+1 (verified) | Usage-based $/GB (a 2022 launch post quoted $0.45/GB; stale, re-quote) | ✗ | **Recommended** calibration source: per-symbol filtering keeps volume manageable |
| **LOBSTER** (academic) | Messages (7 event types) + book levels, derived from ITCH | ✓ (oid column) | ns (decimal seconds) | Nasdaq stocks, long history | Institutional subscription | ✗ (only 2012 samples) | Calibration; literature comparability (LOB-Bench uses the LOBSTER format). Loses `U` linkage and `C` prices unless requested |
| **IEX DEEP+** | MBO (order-by-order) | ✓ | ns | Every day since Dec 2024 on hand (474 days) | Free (IEX HIST); terms to check | ✓ 474 days, 35 symbols | Engine throughput and conformance tests; robustness negative control. **Not a calibration venue** (DR-03): ~2–3 % market share, quotes follow other venues, `mscl_lob` executor failed there |
| **Nasdaq BX / PSX ITCH 5.0** | Full MBO | ✓ | ns | 9 days each, same dates as some Nasdaq samples | Sample files | ✓ | Cross-venue checks on matched days; small venues |
| **Cboe / Nasdaq CHI-X Canada (CHIXMD)** | MBO with **broker IDs**, contra refs | ✓ | **ms** | 26 contiguous days (Aug–Sep 2020), 22 symbols | Unverified; the layout was reverse-engineered | ✓ | Participant studies (splitting vs herding, liquidity-provider concentration; `background_agents.md`); second-venue robustness. ms timestamps limit latency studies |
| **NYSE TAQ** (via WRDS) | Trades + NBBO quotes, no order book | ✗ | µs / ns (recent) | Long | Institutional | ✗ | NBBO and away-market context (DR-22); trade-sign / volume statistics; **not** order-flow calibration |
| **NYSE Integrated / Arca feeds** (order-level) | MBO | ✓ | ns | Vendor-dependent | Paid | ✗ | Second US venue (unverified availability via vendors) |
| **CME MDP 3.0 (MBO)**, e.g. via Databento GLBX.MDP3 | MBO + MBP | ✓ | ns | Futures (E-mini, Treasuries, …) | Paid | ✗ | **Recommended closed-book validation profile** (DR-03); matching algorithm per product must be confirmed |
| **FI-2010** [ntakaris2018benchmark] | MBP 10 levels, normalised, event-sampled | ✗ | — | 10 days, 5 Finnish stocks (2010) | Public | ✗ | Forecasting benchmarks only. **Unsuitable** for order-flow, queue or execution calibration (no messages, normalised prices) |
| **Crypto L2** (Tardis, OKX, Bybit, Binance) | MBP incremental / snapshots | ✗ (mostly) | ms / µs | 2019–2026 on hand (various) | Mixed | ✓ | Throughput tests; MBP-only methods. Not for queue-position claims |
| **HF datasets** (TRADES-LOB, LOBench A-share, crypto L2) | Processed | varies | varies | varies | varies | ✓ | Baseline reproduction only |
| **Proprietary execution data** (broker / fund metaorders, own fills) | Parent + child orders | ✓ | varies | — | User / partners | ✗ | **Only** source for metaorder-impact calibration and strategy-specific validation (AS-07, AS-08) |

## 2. Evaluation against the brief's criteria

| Criterion | ITCH samples | Databento ITCH | LOBSTER | IEX DEEP+ | CHI-X | CME MBO | FI-2010 |
|---|---|---|---|---|---|---|---|
| Granularity / order level | ✓ / ✓ | ✓ / ✓ | ✓ / ✓ | ✓ / ✓ | ✓ / ✓ (+ broker) | ✓ / ✓ | ✗ / ✗ |
| MBP derivable | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ only |
| Timestamp precision | ns | ns | ns | ns | ms | ns | — |
| Historical coverage | sparse | ✓ | ✓ | ~2 yrs | 26 days | ✓ | 10 days |
| Instrument coverage | all Nasdaq | ✓ | Nasdaq | IEX-traded | 22 on hand | futures | 5 |
| Licensing | sample terms | paid | paid | free | unverified | paid | public |
| Single-venue closure | ✗ (fragmented) | ✗ | ✗ | ✗✗ | ✗ | ✓ | ✗ |
| Compute (per liquid stock-day) | 1.4–8.4 M msgs (EV-01) | same | same | smaller | smaller | similar | tiny |

## 3. Can each dataset support each mechanism?

| Mechanism | ITCH (any source) | IEX | CHI-X | CME MBO |
|---|---|---|---|---|
| Order-level flow, cancels, queues | ✓ | ✓ (thin book) | ✓ (ms) | ✓ |
| Replace linkage | ✓ raw `U` | ✓ `M` | ? | ✓ |
| Hidden executions | ✓ `P` | ✓ trade msgs | ✓ `P` | n/a (no hidden on Globex) [UNV] |
| Priority classes | inferred | IEX-specific | ? | algorithm per product |
| Participant attribution | partial (MPID) | ✗ | ✓ broker | ✗ |
| Auctions | NOII + cross | IEX auctions (listed only) | ? | opening auction |
| Closed book (prices formed on this venue) | ✗ | ✗ | ✗ | ✓ |

## 4. Recommendation (Stage 4 decision, for the user)

1. **Now (no purchase).**
   * Build and verify the engine, pipeline and probes on the 23 Nasdaq ITCH sample days and IEX DEEP+.
   * Use the 2025–2026 sample days (Nov 2025 – Jun 2026, 12 days incl. the fresh 16–18 Dec 2025) for model-selection
     screens on 4 stocks (AMD, MSFT small-tick; INTC, NVDA large-tick).
   * Report everything as **development-grade**.
2. **Acquire for calibrated claims (Stage 9 prerequisite).** Databento XNAS.ITCH MBO for 12–20 symbols × ~12
   contiguous months (one era), plus a later 20-day block for confirmation.
   * Alternative: a LOBSTER academic subscription, if the institution has one. Request the replace-linkage and
     execution-price fields.
   * **Cost and terms must be quoted before committing**; this document does not quote prices as facts.
3. **Acquire for closed-book validation (recommended).** CME MBO for one equity-index future and one Treasury
   future, 3–6 months.
   * This tests whether the model family is realistic where the single-venue assumption holds. If it passes there and
     fails on Nasdaq price fidelity, the failure is attributable to fragmentation (DR-22).
4. **Use CHI-X Canada** for participant-level evidence (L-B / L-C) and as a second-venue robustness check, with the
   ms-timestamp caveat.
5. **Do not use** FI-2010 or crypto L2 for any execution-fidelity claim.

## 5. Data volume and compute estimate (for planning)

Order of magnitude only.

| Item | Estimate |
|---|---|
| Messages per liquid stock-day | 1.4–8.4 M (EV-01) |
| Raw size per message (Arrow, compressed) | ~10–20 bytes |
| 20 stocks × 250 days | 5,000 stock-days ≈ 1–4 × 10¹⁰ messages ≈ 0.2–0.8 TB compressed |
| Storage location | n65 `/wd` (no /home quota issue). The DGX `/home` quota (200 GiB soft) must not hold raw data |
| Pipeline CPU time | ~1–3 CPU-min per stock-day for steps 1–6 ⇒ 100–250 CPU-h, as SLURM arrays on n65 |
