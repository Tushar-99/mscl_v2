"""Development diagnostic: what ends the life of the best level after an entry time, per unit tick class and arm:
share of first changes that are improvements (someone steps ahead) vs retreats (the level is cleared), time to the
first change, and displayed volume traded at the level before it changes, relative to its size at entry.
    python scripts/rank/race_fate.py DIR [DIR ...]"""
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

acc = defaultdict(lambda: defaultdict(list))
for d in sys.argv[1:]:
    for f in sorted(Path(d).glob("*.json")):
        x = json.loads(f.read_text())
        if x.get("sym") == "BKNG":
            continue
        u = f"{x['sym']}_{'A' if x['day'] < '2022' else 'C'}"
        for r in x["rows"]:
            for s in ("B", "S"):
                v = r.get(s)
                if not v or v.get("q0", 0) <= 0:
                    continue
                k = (u, r["arm"])
                acc[k]["imp"].append(1.0 if v["first"] == "up" else 0.0 if v["first"] == "down" else np.nan)
                acc[k]["t"].append(v["t"])
                acc[k]["vq"].append(min(v["v_disp"] / v["q0"], 5))
                acc[k]["half"].append(v["half"])
units = sorted({k[0] for k in acc})
arms = sorted({k[1] for k in acc}, key=lambda a: ["real", "ours", "hqr", "qr", "pois"].index(a) if a in ["real", "ours", "hqr", "qr", "pois"] else 9)
for u in units:
    if (u, "real") not in acc:
        continue
    print(u, " ".join(f"{a}: imp {np.nanmean(acc[(u, a)]['imp']):.2f} t {np.median(acc[(u, a)]['t']):5.1f}s vq {np.mean(acc[(u, a)]['vq']):.2f}"
                      for a in arms if (u, a) in acc))
