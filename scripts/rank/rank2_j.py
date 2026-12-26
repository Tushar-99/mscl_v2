"""Book realism J of the two-fold arms on the fresh stocks (reports/ranking2_protocol.md §7.6), from the closed-loop
moments written by foldfit2.py (confirm.mom_path, seeds 1, 2). J per stock-era = mean over test days and the 13
moments of ((sim - real) / real across-day sd)^2, as the paper; summary = median over stock-eras and the ratio of each
arm's J to ours per stock-era (median, 95 % bootstrap interval over stocks).
    PYTHONPATH=python python scripts/rank/rank2_j.py OUT.json SYM[,SYM...]"""
import json
import sys

import numpy as np

from mscl_v2.exp import confirm as C
from mscl_v2.exp.m1_screen import days_with_tables

ARMS = {"ours": "m3qdrktv_ja_hf", "paper": "m3qdrktv_hf", "hqr": "m3qr_hf", "qr": "m1_hf", "pois": "m0_hf"}


def main():
    out, syms = sys.argv[1], sys.argv[2].split(",")
    per = {}
    for s, e in C.stock_eras(syms):
        days = days_with_tables(s, e)
        real = np.stack([C.real_mom(s, d) for d in days])
        sd = real.std(axis=0, ddof=1)
        row = {}
        for a, tag in ARMS.items():
            z = []
            for i, d in enumerate(days):
                m = [json.loads(C.mom_path(tag, s, d, k).read_text())["moments"] for k in (1, 2) if C.mom_path(tag, s, d, k).exists()]
                if m:
                    z.append((np.mean(m, axis=0) - real[i]) / sd)
            row[a] = {"J": float(np.mean(np.square(z))) if z else None, "days": len(z), "of": len(days)}
        per[f"{s}_{e}"] = row
    res = {"per_unit": per, "summary": {}}
    rng = np.random.default_rng(0)
    for a in ARMS:
        J = [v[a]["J"] for v in per.values() if v[a]["J"] is not None]
        res["summary"][a] = {"median_J": float(np.median(J)) if J else None, "units": len(J)}
        if a != "ours":
            r = {}
            for u, v in per.items():
                if v[a]["J"] and v["ours"]["J"]:
                    r.setdefault(u.rsplit("_", 1)[0], []).append(v[a]["J"] / v["ours"]["J"])
            x = np.array([np.median(v) for v in r.values()])
            if len(x):
                bs = np.median(x[rng.integers(0, len(x), (2000, len(x)))], axis=1)
                res["summary"][a]["ratio_to_ours"] = {"median": float(np.median(x)), "lo": float(np.percentile(bs, 2.5)),
                                                      "hi": float(np.percentile(bs, 97.5)), "stocks": len(x),
                                                      "worse_than_ours": int((x > 1).sum())}
    json.dump(res, open(out, "w"), indent=1)
    for a, v in res["summary"].items():
        print(a, v)


if __name__ == "__main__":
    main()
