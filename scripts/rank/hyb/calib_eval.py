"""Market-order acceptance a* of the hybrid by the rule of runs/rank2/NOTES.md 2026-12-24 13:27: per stock-day the
simulated market orders per s (runs of 2 min, no tactic) over the real market orders per s of the day; a* = the
grid value whose median ratio over stock-days is closest to 1 on a log scale (ties: the smaller a).
    python scripts/rank/hyb/calib_eval.py CALIB_DIR OUT.json"""
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

d = Path(sys.argv[1])
rat, ev = defaultdict(list), defaultdict(list)
crashed = defaultdict(int)
capped = defaultdict(int)
for f in sorted(d.glob("*.json")):
    o = json.loads(f.read_text())
    a = o["accept"]
    rows = o["rows"]
    crashed[a] += o["crashed"]
    capped[a] += sum(r["capped"] for r in rows)
    mo = np.mean([r["mo"] / r["horizon_s"] for r in rows])
    e = np.mean([r["events"] / r["horizon_s"] for r in rows])
    rat[a].append(mo / o["real_mo_per_s"])
    ev[a].append(e / o["real_ev_per_s"])
res = {}
for a in sorted(rat):
    res[a] = {"stock_days": len(rat[a]), "median_mo_ratio": float(np.median(rat[a])),
              "q25": float(np.quantile(rat[a], .25)), "q75": float(np.quantile(rat[a], .75)),
              "median_event_ratio": float(np.median(ev[a])), "crashed": crashed[a], "capped": capped[a]}
    print(a, res[a])
best = min(sorted(res), key=lambda a: (abs(np.log(res[a]["median_mo_ratio"])), a))
print("a* =", best)
Path(sys.argv[2]).write_text(json.dumps({"by_accept": res, "a_star": best}, indent=1))
