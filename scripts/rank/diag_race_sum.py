"""Summarise `python -m mscl_v2.rank.diag race` outputs: per arm, both sides pooled.
    python scripts/rank/diag_race_sum.py DIR"""
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

acc = defaultdict(lambda: defaultdict(list))
for f in sorted(Path(sys.argv[1]).glob("*.json")):
    d = json.loads(f.read_text())
    for r in d["rows"]:
        for s in ("B", "S"):
            x = r.get(s)
            if not x or x["q0"] <= 0:
                continue
            a = acc[r["arm"]]
            a["first"].append(x["first"] or "none")
            a["t"].append(x["t"])
            a["ratio"].append(x["v_disp"] / x["q0"])
            a["hid"].append(x["v_hid"])
            a["disp"].append(x["v_disp"])
            a["q0"].append(x["q0"])
            a["midH"].append(x["mid_H"])
print(f"{'arm':5s} {'n':>6s} {'P(up)':>6s} {'P(down)':>7s} {'P(none)':>7s} {'med t':>6s} {'V/Q0':>6s} {'P(V>=Q0)':>8s} "
      f"{'hid%':>5s} {'midH|up':>8s} {'midH|dn':>8s}")
for arm in ("real", "ours", "hqr", "qr", "pois"):
    a = acc.get(arm)
    if not a:
        continue
    f = np.array(a["first"])
    t, ratio, mid = (np.array(a[k], float) for k in ("t", "ratio", "midH"))
    hid = np.sum(a["hid"]) / max(1, np.sum(a["hid"]) + np.sum(a["disp"]))
    print(f"{arm:5s} {len(f):6d} {np.mean(f == 'up'):6.3f} {np.mean(f == 'down'):7.3f} {np.mean(f == 'none'):7.3f} "
          f"{np.median(t):6.1f} {np.mean(ratio):6.2f} {np.mean(ratio >= 1):8.3f} {100 * hid:5.1f} "
          f"{mid[f == 'up'].mean():8.2f} {mid[f == 'down'].mean():8.2f}")
