"""Stage 8 increment 7: consistency check of the attribution columns on any exp5 output stem.

For join entries (replay) and all runs (simulation) that have not filled by h:
    queue ahead at arrival − queue ahead at h  ==  removed by executions (xa_h) + removed by cancels (ca_h)
Prints the number of rows checked and the largest residual per horizon (expected 0).

    python runs/stage8_inc7/check_identity.py STEM   # STEM.entries.npy, STEM.sim.npy, STEM.json
"""
import json
import sys

import numpy as np

st = sys.argv[1]
m = json.load(open(st + ".json"))
E, R = np.load(st + ".entries.npy"), np.load(st + ".sim.npy")
cE = {k: i for i, k in enumerate(m["entry_cols"])}
cR = {k: i for i, k in enumerate(m["sim_cols"])}
join = (E[:, cE["place"]] == 0) & (E[:, cE["crossed"]] == 0)
worst = 0.0
for h in ("0.1", "1", "10", "60"):
    a0, ah = E[:, cE["ahead0"]], E[:, cE[f"ahead_{h}"]]
    un = join & (E[:, cE[f"exact_filled_{h}"]] == 0) & np.isfinite(ah)
    d = (a0 - ah) - (E[:, cE[f"xa_{h}"]] + E[:, cE[f"ca_{h}"]])
    r0, rh = R[:, cR["ahead_0"]], R[:, cR[f"ahead_{h}"]]
    ur = (R[:, cR["status"]] == 1) & (R[:, cR[f"filled_{h}"]] == 0) & np.isfinite(rh)
    dr = (r0 - rh) - (R[:, cR[f"xa_{h}"]] + R[:, cR[f"ca_{h}"]])
    rr = float(np.abs(d[un]).max()) if un.any() else 0.0
    rs = float(np.abs(dr[ur]).max()) if ur.any() else 0.0
    worst = max(worst, rr, rs)
    print(f"h {h:>4}: replay {un.sum():6d} rows, max |residual| {rr:g}; simulation {ur.sum():7d} rows, max |residual| {rs:g}")
sys.exit(0 if worst == 0 else 1)
