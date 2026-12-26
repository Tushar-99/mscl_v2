"""Where does the passive-fill bias come from? Per arm and tactic: share of the order filled passively, mean time of
the last fill, and mean cost split by passive fill vs crossed (buy and sell pooled). Development stocks only.
    PYTHONPATH=python python scripts/rank/diag_passive.py RUN_DIR [TACTICS]"""
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

run = Path(sys.argv[1])
tacs = sys.argv[2].split(",") if len(sys.argv) > 2 else ["join_10", "join_30", "join_120", "static_30", "behind_30",
                                                           "improve_30", "cross"]
acc = defaultdict(lambda: defaultdict(list))
for f in sorted(run.glob("*.json")):
    d = json.loads(f.read_text())
    if d["sym"] == "BKNG":
        continue
    for r in d["rows"]:
        if r["tac"] in tacs and r["is"] is not None and np.isfinite(r["is"]):
            k = (r["arm"], r["tac"])
            mk = r["maker"] if r["maker"] is not None else 0.0
            acc[k]["is"].append(r["is"])
            acc[k]["mk"].append(mk)
            acc[k]["tf"].append(r["t_fill"] if r["t_fill"] is not None else np.nan)
            acc[k]["sp"].append(r["spread0"] / r["m0"] * 1e4 / 2 if r["spread0"] and r["m0"] else np.nan)
arms = ["real", "ours", "hqr", "qr", "pois"]
print(f"{'tactic':10s} {'arm':5s} {'n':>6s} {'IS':>6s} {'P(pass)':>8s} {'IS|pass':>8s} {'IS|cross':>9s} {'t_fill|pass':>11s} {'halfspr':>7s}")
for t in tacs:
    for a in arms:
        x = acc.get((a, t))
        if not x:
            continue
        IS, mk, tf, sp = (np.array(x[k], float) for k in ("is", "mk", "tf", "sp"))
        p = mk >= 0.999
        c = mk <= 0.001
        print(f"{t:10s} {a:5s} {len(IS):6d} {IS.mean():6.2f} {p.mean():8.3f} {IS[p].mean() if p.any() else np.nan:8.2f} "
              f"{IS[c].mean() if c.any() else np.nan:9.2f} {np.nanmean(tf[p]) if p.any() else np.nan:11.1f} {np.nanmean(sp):7.2f}")
    print()
