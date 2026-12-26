"""Development diagnostic: how much aggressive volume executes against hidden (non-displayed) interest at or through the
best displayed price of the resting side (where Nasdaq priority puts a displayed order first), against visible volume.
Per stock-era, 09:45-15:45, continuous trades.    python scripts/rank/hidden48.py OUT.json"""
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
import pyarrow.ipc as ipc

DAYS = ["2019-01-30", "2019-03-27", "2019-05-30", "2019-07-30", "2019-08-30", "2019-10-18", "2019-10-30", "2019-12-30",
        "2020-01-30", "2021-07-13", "2021-08-13", "2025-12-08", "2025-12-09", "2025-12-10", "2025-12-11", "2025-12-12",
        "2026-05-15", "2026-05-18", "2026-06-12"]
ROOTS = ["/wd/users/s24124/mscl_v2/data/nasdaq/itch", "/wd/users/s24124/mscl_v2_seal/data/nasdaq/itch"]
T0, T1 = 35_100 * 10**9, 56_700 * 10**9
acc = defaultdict(lambda: defaultdict(float))
for root in ROOTS:
    for d in DAYS:
        for f in sorted(Path(root, d).glob("*.trades.arrow")):
            sym = f.name.split(".")[0]
            if sym in ("BKNG",):
                continue
            u = f"{sym}_{'A' if d < '2022' else 'C'}"
            if u in acc and d in acc[u].get("_days", ""):
                continue
            t = ipc.open_file(str(f)).read_all().to_pydict()
            a = acc[u]
            a["_days"] = a.get("_days", "") + d
            for k, ts, ag, vq, hq, lo, hi, pb, pa in zip(t["kind"], t["ts"], t["aggressor"], t["visible_qty"], t["hidden_qty"],
                                                        t["min_price"], t["max_price"], t["pre_bid"], t["pre_ask"]):
                if k != "continuous" or not (T0 <= ts < T1) or pb is None or pa is None or ag is None:
                    continue
                a["vis"] += vq
                a["hid"] += hq
                if hq:
                    if ag == "S":
                        at = lo <= pb
                    else:
                        at = hi >= pa
                    a["hid_touch" if at else "hid_inside"] += hq
                    if vq == 0:
                        a["hid_only_touch" if at else "hid_only_inside"] += hq
                a["spread_sum"] += (pa - pb) / 100
                a["n"] += 1
out = {}
for u, a in acc.items():
    if a["n"] == 0:
        continue
    out[u] = {"spread": a["spread_sum"] / a["n"], "hid_share": a["hid"] / max(a["vis"] + a["hid"], 1),
              "hid_touch_over_vis": a["hid_touch"] / max(a["vis"], 1), "hid_only_touch_over_vis": a["hid_only_touch"] / max(a["vis"], 1),
              "hid_inside_share": a["hid_inside"] / max(a["hid"], 1)}
json.dump(out, open(sys.argv[1], "w"), indent=1)
for cls, f in (("large", lambda s: s <= 1.5), ("small", lambda s: s > 1.5)):
    v = [x for x in out.values() if f(x["spread"])]
    print(cls, len(v), "hidden share of volume %.3f" % np.mean([x["hid_share"] for x in v]),
          "| hidden at/through touch per visible share %.3f (hidden-only groups %.3f)" % (np.mean([x["hid_touch_over_vis"] for x in v]),
                                                                                       np.mean([x["hid_only_touch_over_vis"] for x in v])),
          "| hidden volume inside spread %.3f" % np.mean([x["hid_inside_share"] for x in v]))
