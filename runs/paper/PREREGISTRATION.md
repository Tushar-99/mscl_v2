# Final confirmation on sealed stocks: pre-registration

Frozen on 19 December 2026 (time in `runs/paper/frozen.sha256`), before any event of the stocks below was extracted from the raw files. SHA-256 of this file, of the
code tree and of the simulator binary are in `runs/paper/frozen.sha256`. Nothing below is changed after the freeze; later
additions are labelled exploratory.

## 1. Why a second confirmation

The first confirmation (December 2026, 20 stocks) found a failure: simulated spreads ran away on wide-spread books.
The fix was developed on those stocks, so they are now development data. The fixed model needs stocks that played no part.

## 2. Data

* **24 Nasdaq-listed stocks never extracted from the raw TotalView-ITCH files**, chosen by name before reading any of
  their data, to span low- and high-priced books:
  CSX, EBAY, EXC, MDLZ, GILD, MNST, FAST, XEL; AMAT, ADI, TXN, AMGN, PAYX, ROST, MAR, MCHP; IDXX, ISRG, REGN, VRTX,
  INTU, LRCX, KLAC, ORLY.
* **One stress stock, BKNG**, outside every test. Its price (thousands of dollars) implies spreads of hundreds of ticks, while
  the estimators observe orders only within 200 ticks of the opposite best price. It is expected to lie outside the model's
  domain and is reported separately.
* **Days:** the 11 days of 2019–21 and the 8 full days of 2025–26 used in development (period = "era"), and 16–18 Dec 2025.
* **What is and is not unseen.** The stocks are unseen. The calendar days are not: other stocks of the same days were used
  in development, and 16–18 Dec 2025 in the first confirmation. No further full Nasdaq day is public. A market-wide
  day effect is therefore shared with development data.
* A stock-era with fewer than 3 days with clean tables is dropped and listed.

## 3. Frozen models (no choice per stock)

* **Ours:** the order-flow model of the paper (parameter set `m3qdrktv`): queue-reactive baselines, order-level
  cancellation hazards, multi-scale excitation, queue-sized market orders, refill below a training mean spread of
  1.5 ticks, and the wide-spread placement law.
* **Ours without the wide-spread law** (`m3qdrkt`), the recipe of the first confirmation.
* **Queue-reactive** (`m1`) and **Poisson** (`m0`), same training days.
* **Baselines with a budget** on 8 stocks fixed here (CSX, EBAY, MDLZ, GILD, AMAT, TXN, REGN, INTU): the neural event
  generator (2-layer recurrent network, 4.2 M parameters, one model per stock-era and fold) and the agent-based market
  (ABIDES RMSC04, 128 configurations per stock-era, best on the training half). For this comparison all models,
  ours included, are estimated on one half of the days and tested on the other half.

## 4. Outcome

J = mean over test days and 13 statistics of z², z = (simulated mean of 2 seeds − real day) / real across-day standard
deviation of the stock-era; 09:45–15:45. Leave-one-day-out except where stated. In the search, an agent-based configuration
that exceeds 9 GB of memory or 60 minutes is not usable. A neural run that does not reach 15:45 within four times the real
number of events is incomplete. A stock-era in which a model lacks a test run is dropped from that comparison and listed (this
favours the baselines); a comparison left with fewer than 6 stocks is not confirmed.

## 5. Primary tests (unit: the stock; log J averaged over its eras; one-sided Wilcoxon signed-rank; Holm at 0.05)

1. Ours has lower J than queue-reactive (24 stocks).
2. Ours has lower J than Poisson (24 stocks).
3. Ours has lower J than the neural generator (8 stocks).
4. Ours has lower J than the agent-based market with 128 configurations (8 stocks).
5. Ours has lower J than queue-reactive on 16–18 Dec 2025, both fitted on the 8 full days of 2025–26 (24 stocks).

**Stability criterion (no p-value).** No stock-era of the 24 stocks has J > 100 under ours. It fails if one does. The model without the
wide-spread law is reported beside it. Because the law acts only above 50 ticks, it is expected to matter on a few stocks only.

## 6. Secondary (descriptive)

* Ours against ours without the wide-spread law on stock-eras whose real mean spread exceeds 10 ticks; held-out likelihood
  gain of the wide-spread law, of excitation and of the book state.
* J by statistic; the agent-based market as published.
* **Distributions** (`dist_sims.py`): 14 distributions (spread, queue sizes, book shape, imbalance, placement, cancel
  position, sweeps, rates, waiting times, sizes, lifetimes, sign memory …); share of days inside the 90 % band of the
  distances between real days, for ours, queue-reactive, Poisson and a real day against the others.
* **Fills** (`fills.sh`, `fill_an.py`) on the 8 stocks of section 3: 3 000 hypothetical orders per day, 8 seeds, placed in the
  simulated and in the replayed book; error of the fill share within 1, 10 and 60 s for ours, queue-reactive and the two
  usual rules (price touched, price traded through), against the difference between two real days.
* **Response to ordinary flow** (`flow_response.py`): slope of the mid return on signed market-order volume, real against simulated.

The agent layer is not part of the final model: the first confirmation did not confirm it on new stocks. The layer with memory of
past prices is not part of it either: it raised J on development data.

## 7. Conduct

Seeds 1 and 2 for every model. A crashed task is rerun with identical settings, never because of its result. The analysis
(`paper_tables.py seal`) runs once, when every task has finished. A defect found in a baseline or in the analysis code after the freeze is repaired and
logged with its time in `runs/paper/NOTES_AFTER_FREEZE.md`; our model is not changed. Failures are reported as prominently as successes.
