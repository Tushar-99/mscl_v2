# Fresh test stocks for the decision-level programme (written before any of their data is extracted)

Written 23 December 2026, before any development for this programme. SHA-256 and time in `runs/rank2/FRESH_STOCKS.sha256`.

## Why

The 4 development stocks, the 20 stocks of the first confirmation and the 24 sealed stocks have all now been used to
measure how simulators rank execution tactics (ranking study and passive-fill fix, 22 Dec 2026). From now on all 48 are
development data. A claim about tactic ranking needs stocks that played no part in any choice.

## The stocks

32 Nasdaq-listed stocks, chosen by name to span low- and high-priced books and large- and small-tick books. None
appears in any extraction on this cluster: the MSCL v2 trees, the sealed tree, the first ranking trees, or the BRACE
LOBSTER-format extracts (checked 23 Dec 2026 by listing every extracted file).

ADP, ADSK, BIIB, CDNS, CHTR, CPRT, CTAS, CTSH, DLTR, ILMN, LULU, NTES, ODFL, PCAR, SIRI, SNPS,
VRSK, WDAY, XRAY, ALGN, ASML, NXPI, MRVL, ON, TTWO, EXPE, INCY, JD, KHC, DXCM, AKAM, CHKP

## Rules fixed now

* **Extraction only after the programme's protocol and code are frozen**, with the existing tools (`itch-ingest`,
  `flow-extract`), from the raw TotalView-ITCH files of the 19 study days (11 in 2019–21, 8 in 2025–26), into a new
  tree. Nothing about these stocks is read before that, not even prices.
* **Eligibility.** A stock enters the test if it has clean flow tables on all 19 days (the same integrity check as for
  the earlier sets). Stocks that fail are reported with the reason and left out. No other exclusion.
* **Stress stocks.** A stock-era whose real median spread at the entry times exceeds 200 ticks (the estimators' window)
  is reported apart, as BKNG was. Decided by the real arm only.
* **What is not unseen.** The calendar days were used through other stocks; a market-wide day effect is shared with
  development data. No further full public Nasdaq day exists.
