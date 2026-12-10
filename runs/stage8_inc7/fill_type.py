"""Stage 8 increment 7: how does the exact-rule replay fill a join order? (bounds the invisible-order artifact)

A replay fill by h is classed by its first fill event:
  in place  the first fill is a trade at the order's price (touch == first < through),
  through   the first fill is a trade at a worse price (through == first): the level was swept or had emptied,
  crossing  the first fill is an opposite order posted at or through the order's price (first < touch); this is only
            possible when the real level at the price has emptied, so with the order really in the book that seller
            would have either traded with it or quoted elsewhere: the replay's upper-bound artifact.
Reads the EXP-5 raw entries (increment 6); join orders, 1 lot and median ADD; nothing is fitted.

    python runs/stage8_inc7/fill_type.py RAW OUT.json
"""
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

from mscl_v2.exp.exp5_analysis import era_of, load_arm

raw, out = Path(sys.argv[1]), Path(sys.argv[2])
days, missing = load_arm(raw, "main")
acc = defaultdict(lambda: np.zeros(6))  # (sym, era, h) -> n, F, in place, through, crossing, F and D
for (sym, date), (E, cE, R, cR, _m) in days.items():
    era = era_of(date)
    col = lambda c: E[:, cE[c]]  # noqa: E731
    ent = R[(R[:, cR["status"]] == 1) & (R[:, cR["rejected"]] == 0), cR["entry"]].astype(int)
    cnt = np.bincount(ent, minlength=len(E))
    keep = (col("crossed") == 0) & (cnt > 0) & (col("place") == 0) & (col("q_idx") < 2)
    first, touch, thr = col("exact_first"), col("touch"), col("through")
    for h in (0.1, 1.0, 10.0, 60.0):
        m = keep & (col("h_s") >= h) & np.isfinite(col(f"ahead_{h:g}"))
        F = m & (first <= h)
        thr_f = F & (thr <= first)
        cross = F & ~thr_f & (first < touch)
        inpl = F & ~thr_f & ~cross
        D = F & (col(f"ahead_{h:g}") == 0)
        acc[(sym, era, h)] += [m.sum(), F.sum(), inpl.sum(), thr_f.sum(), cross.sum(), D.sum()]
res = {"missing": missing, "rows": []}
pool = defaultdict(lambda: np.zeros(6))
for (sym, era, h), v in sorted(acc.items()):
    pool[(era, h)] += v
    res["rows"].append({"symbol": sym, "era": era, "h": h, "n": v[0], "F": v[1] / v[0], "in_place": v[2] / v[0],
                        "through": v[3] / v[0], "crossing": v[4] / v[0]})
res["pooled"] = [{"era": era, "h": h, "n": v[0], "F": v[1] / v[0], "in_place": v[2] / v[0], "through": v[3] / v[0],
                  "crossing": v[4] / v[0]} for (era, h), v in sorted(pool.items())]
out.write_text(json.dumps(res, indent=1))
for r in res["pooled"]:
    print(r)
