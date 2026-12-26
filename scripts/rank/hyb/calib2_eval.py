"""Acceptance settings (a_m, a_c) of the second hybrid by the rule of runs/rank2/NOTES.md 2026-12-24 15:26: per
stock-day the simulated / real rate of market orders and of cancellations at the same-side best (the transformer's own
plus our model's), 2-min runs without a tactic; median over stock-days per grid point; (a_m, a_c)* = argmin
|log median ratio_mo| + |log median ratio_cb| (ties: smaller a_c, then smaller a_m). Flags an axis for the one-step
downward extension when the minimum lies on its lower edge with that ratio above 1.
    python scripts/rank/hyb/calib2_eval.py CALIB_DIR OUT.json"""
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

d = Path(sys.argv[1])
rm, rc, ev = defaultdict(list), defaultdict(list), defaultdict(list)
crashed, capped = defaultdict(int), defaultdict(int)
for f in sorted(d.glob("*.json")):
    o = json.loads(f.read_text())
    k = (o["accept"], o["accept_c"])
    rows = o["rows"]
    crashed[k] += o["crashed"]
    capped[k] += sum(r["capped"] for r in rows)
    rm[k].append(np.mean([r["mo"] / r["horizon_s"] for r in rows]) / o["real_mo_per_s"])
    rc[k].append(np.mean([(r["cb"] + r["cb_ours"]) / r["horizon_s"] for r in rows]) / o["real_cb_per_s"])
    ev[k].append(np.mean([r["events"] / r["horizon_s"] for r in rows]) / o["real_ev_per_s"])
res = {}
for k in sorted(rm):
    m, c = float(np.median(rm[k])), float(np.median(rc[k]))
    res[k] = {"a_m": k[0], "a_c": k[1], "stock_days": len(rm[k]), "median_mo_ratio": m, "median_cb_ratio": c,
              "mo_iqr": [float(np.quantile(rm[k], q)) for q in (.25, .75)],
              "cb_iqr": [float(np.quantile(rc[k], q)) for q in (.25, .75)],
              "median_event_ratio": float(np.median(ev[k])), "loss": abs(np.log(m)) + abs(np.log(c)),
              "crashed": crashed[k], "capped": capped[k]}
    print(f"a_m {k[0]:.2f} a_c {k[1]:.2f}  n {len(rm[k]):2d}  mo {m:.2f}  cb {c:.2f}  events {res[k]['median_event_ratio']:.2f}"
          f"  loss {res[k]['loss']:.3f}  crashed {crashed[k]} capped {capped[k]}")
best = min(res, key=lambda k: (round(res[k]["loss"], 12), k[1], k[0]))
ams, acs = sorted({k[0] for k in res}), sorted({k[1] for k in res})
extend = {"a_m": best[0] == ams[0] and res[best]["median_mo_ratio"] > 1,
          "a_c": best[1] == acs[0] and res[best]["median_cb_ratio"] > 1}
print("(a_m, a_c)* =", best, "extend:", extend)
Path(sys.argv[2]).write_text(json.dumps({"grid": list(res.values()), "a_star": list(best), "extend": extend}, indent=1))
