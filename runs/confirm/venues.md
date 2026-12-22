# Out-of-venue replay (exploratory; era-A sample days)

Same engine, same ingest, no fitting. FIFO share = visible executions that hit the oldest visible order at their price (symbol-days with ≥ 20 such executions for the median and the 10–90 % range).

| Venue | symbol-days | clean replays | messages | visible executions | FIFO pooled | FIFO median (10–90 %) | crossed | off-best executions |
|---|---|---|---|---|---|---|---|---|
| BX | 192 | 192 | 10,950,738 | 351,929 | 0.999 | 1.000 (0.998–1.000) | 0 | 0 |
| PSX | 192 | 192 | 17,190,360 | 198,039 | 0.913 | 0.988 (0.805–1.000) | 0 | 0 |
| Nasdaq | 192 | 192 | 140,863,565 | 4,182,160 | 0.985 | 0.990 (0.966–0.999) | 0 | 0 |

Nasdaq = the same symbol-days on the Nasdaq feed (BX's list).

Per day (pooled over symbols). PSX allocated pro rata by size before 1 Nov 2019 and by price/time from then on; the prediction was written before these results (`runs/confirm/NOTES_AFTER_FREEZE.md`).

| Day | PSX rule | BX FIFO | PSX FIFO | Nasdaq FIFO (same symbols as BX) |
|---|---|---|---|---|
| 2019-01-30 | pro rata | 0.9979 | 0.8768 | 0.9824 |
| 2019-03-27 | pro rata | 0.9991 | 0.8586 | 0.9841 |
| 2019-05-30 | pro rata | 0.9990 | 0.8848 | 0.9855 |
| 2019-07-30 | pro rata | 0.9995 | 0.9134 | 0.9805 |
| 2019-08-30 | pro rata | 0.9998 | 0.9180 | 0.9882 |
| 2019-10-30 | pro rata | 0.9983 | 0.9176 | 0.9842 |
| 2019-12-30 | price/time | 0.9981 | 0.9739 | 0.9859 |
| 2020-01-30 | price/time | 0.9984 | 0.9854 | 0.9869 |

PSX: 0.859–0.918 on the 6 pro-rata days, 0.974–0.985 on the 2 price/time days (Mann–Whitney, one-sided, days as units: p = 0.036).
