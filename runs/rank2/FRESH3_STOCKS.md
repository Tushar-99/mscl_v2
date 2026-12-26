# New test stocks for the third ranking study (written before any of their data is extracted)

Written 24 December 2026, during the hybrid's development and before any development result of the hybrid's
ranking. SHA-256 and time in `runs/rank2/FRESH3_STOCKS.sha256`.

## Why

The second study's 32 stocks were analysed once (24 Dec 06:19) and are development data from then on; 8 of them are
the hybrid's development stocks. A claim about the hybrid needs stocks that played no part in any choice.

## The stocks

16 Nasdaq-listed stocks, chosen by name (no data read) to span low- and high-priced and large- and small-tick books:

AAL, HBAN, NWSA, FITB, LKQ, NTAP, CHRW, TSCO, STX, TMUS, VRSN, ULTA, POOL, MELI, JBHT, ZBRA

None appears in any extraction on this cluster (checked 24 Dec 2026 by listing every extracted file on n65, event
files, flow tables and LOBSTER-format extracts, and every event file and parameter set on the DGX), in the
transformer's pre-training stocks, or in any earlier set (paper development and sealed stocks, the first ranking
study's 20 stocks, the second study's 32). FTNT and WDC were on the first draft of this list and were
replaced by STX and JBHT because the check found order-book extracts of both on the DGX (another project's
40-stock book files, same study days). 16 rather than 32 because of the time left before the DGX /home write
deadline (28 Dec 10:37 IST).

## Rules fixed now

* **Extraction only after the third protocol (`reports/ranking3_protocol.md`) and its code are frozen**, with the
  same tools and the same 19 study days as the second test, into a new tree. Nothing about these stocks is read
  before that, not even prices.
* **Eligibility.** As the second test: clean flow tables on all 19 days; stocks that fail are reported with the
  reason and left out. No other exclusion.
* **Stress stocks.** A stock-era whose real median spread at the entry times exceeds 200 ticks is reported apart.
* **What is not unseen.** The calendar days were used through other stocks.
