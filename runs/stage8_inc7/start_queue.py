"""Stage 8 increment 7: does the simulated order start behind the same queue as the real one?

For join orders (1 lot and median ADD), compares the simulated queue ahead at arrival (run column ahead_0, the
engine's displayed quantity ahead) with the replay's (entry column ahead0), by era and entry latency, and recomputes
P(fill within h) on the runs whose simulated queue equals the real one. Reads the EXP-5 raw outputs (increment 6).

    python runs/stage8_inc7/start_queue.py RAW OUT.json
"""
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

from mscl_v2.exp.exp5_analysis import era_of, load_arm

raw, out = Path(sys.argv[1]), Path(sys.argv[2])
res = {}
for arm in ("main", "bg"):
    days, missing = load_arm(raw, arm)
    acc = defaultdict(lambda: defaultdict(float))
    for (sym, date), (E, cE, R, cR, _m) in days.items():
        era = era_of(date)
        R = R[(R[:, cR["status"]] == 1) & (R[:, cR["rejected"]] == 0)]
        ent = R[:, cR["entry"]].astype(int)
        cnt = np.bincount(ent, minlength=len(E)).astype(float)
        keep = (E[:, cE["crossed"]] == 0) & (cnt > 0) & (E[:, cE["place"]] == 0) & (E[:, cE["q_idx"]] < 2)
        k = keep[ent]
        e = ent[k]
        w = 1.0 / cnt[e]
        r0, s0 = E[e, cE["ahead0"]], R[k, cR["ahead_0"]]
        lat = E[e, cE["lat_idx"]].astype(int)
        same = s0 == r0
        first_s, first_r = R[k, cR["first"]], E[e, cE["exact_first"]]
        for L in (0, 1, 2, -1):
            m = (lat == L) if L >= 0 else np.ones(len(e), bool)
            a = acc[(era, L)]
            a["n"] += w[m].sum()
            a["same"] += (w * same)[m].sum()
            a["longer"] += (w * (s0 > r0))[m].sum()
            a["shorter"] += (w * (s0 < r0))[m].sum()
            a["sum_r0"] += (w * r0)[m].sum()
            a["sum_s0"] += (w * s0)[m].sum()
            for h in (1.0, 10.0):
                hv = E[e, cE["h_s"]] >= h
                for tag, sel in (("all", m & hv), ("same", m & hv & same)):
                    a[f"n_{tag}_{h:g}"] += w[sel].sum()
                    a[f"Fs_{tag}_{h:g}"] += (w * (first_s <= h))[sel].sum()
                    a[f"Fr_{tag}_{h:g}"] += (w * (first_r <= h))[sel].sum()
    rows = []
    for (era, L), a in sorted(acc.items()):
        r = {"era": era, "lat_idx": L, "n": a["n"], "same": a["same"] / a["n"], "longer": a["longer"] / a["n"],
             "shorter": a["shorter"] / a["n"], "mean_real": a["sum_r0"] / a["n"], "mean_sim": a["sum_s0"] / a["n"]}
        for h in ("1", "10"):
            for tag in ("all", "same"):
                n = a[f"n_{tag}_{h}"]
                r[f"F_real_{tag}_{h}"] = a[f"Fr_{tag}_{h}"] / n
                r[f"F_sim_{tag}_{h}"] = a[f"Fs_{tag}_{h}"] / n
        rows.append(r)
    res[arm] = {"stock_days": len(days), "missing": missing, "rows": rows}
out.write_text(json.dumps(res, indent=1))
for arm, v in res.items():
    print(arm)
    for r in v["rows"]:
        print({k: (round(x, 3) if isinstance(x, float) else x) for k, x in r.items()})
