"""Development diagnostic (48 stocks): fate of a resting order by tick class of the unit and spread at entry.
Per arm and tactic: share filled passively, cost when filled passively, cost when crossed at the deadline, mean cost.
    python scripts/rank/fate48.py DIR [DIR ...]"""
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

TACS = ["join_30", "static_30", "behind_30", "join_120", "static_120", "behind_120", "improve_30"]
ARMS = ["real", "ours", "hqr", "qr"]
rows = defaultdict(lambda: defaultdict(list))
unit_spread = defaultdict(list)
files = [f for d in sys.argv[1:] for f in sorted(Path(d).glob("*.json"))]
cache = []
for f in files:
    d = json.loads(f.read_text())
    if d["sym"] == "BKNG":
        continue
    era = "A" if d["day"] < "2022" else "C"
    u = f"{d['sym']}_{era}"
    for r in d["rows"]:
        if r["arm"] == "real" and r["tac"] == "cross" and r["side"] == "B":
            unit_spread[u].append(r["spread0"] / 100)
    cache.append((u, [r for r in d["rows"] if r["arm"] in ARMS and r["tac"] in TACS and r["is"] is not None]))
cls = {u: ("large" if np.median(v) <= 1.5 else "small") for u, v in unit_spread.items()}
for u, rs in cache:
    for r in rs:
        k = (cls[u], r["arm"], r["tac"])
        mk = r["maker"] or 0.0
        rows[k]["mk"].append(mk)
        rows[k]["is"].append(r["is"])
        (rows[k]["is_p"] if mk >= 0.999 else rows[k]["is_x"] if mk <= 0.001 else rows[k]["is_m"]).append(r["is"])
        rows[k]["tf"].append(r["t_fill"] if r["t_fill"] is not None else np.nan)
for c in ("large", "small"):
    print(f"== {c}-tick units ({sum(1 for v in cls.values() if v == c)})")
    print(f"{'tactic':11s} {'arm':5s} {'passive':>7s} {'cost':>6s} {'|pass':>6s} {'|cross':>7s} {'t_fill':>6s}")
    for t in TACS:
        for a in ARMS:
            x = rows[(c, a, t)]
            if not x["is"]:
                continue
            print(f"{t:11s} {a:5s} {np.mean(x['mk']):7.3f} {np.mean(x['is']):6.2f} {np.mean(x['is_p']) if x['is_p'] else np.nan:6.2f} "
                  f"{np.mean(x['is_x']) if x['is_x'] else np.nan:7.2f} {np.nanmean(x['tf']):6.1f}")
