"""Held-out (test-day) moment error J of the Experiment 12/13 configurations: per stock-era, test days of both folds,
J = mean over days and the 13 moments of ((sim − real) / real across-day sd)^2, plus the per-moment mean z.

  python heldout_J.py                                   Experiment 12 (+12b) -> runs/stage7_inc4/abm_heldout_J.json
  python heldout_J.py OUT.json CFG [CFG ...]            e.g. Experiment 13: abm_heldout_J13.json m3qdr_m3qdrx_wide labc_m3qdrx_wide
"""
import json, pickle, sys
import numpy as np
from mscl_v2.exp import abm_calib as A
from mscl_v2.exp.m1_screen import sim_stats_path
OUT = sys.argv[1] if len(sys.argv) > 1 else "runs/stage7_inc4/abm_heldout_J.json"
CFGS = sys.argv[2:] or ["m3qdr", "la", "lab", "labc", "labcd"]
NAMES = ["addB", "addA", "canB", "canA", "mktB", "mktS", "L1b", "L1a", "sprd", "C1", "C10", "midchg", "rv"]
out = {}
for sym in ("AMD", "MSFT", "INTC", "NVDA"):
    for era in ("A", "C"):
        f0, f1 = A.folds(era)
        days = f0 + f1
        real = A.real_moments(sym, days)
        sd = real.std(axis=0, ddof=1)
        line = f"{sym} {era}"
        res = {}
        for cfg in CFGS:
            s, r = [], []
            for i, d in enumerate(days):
                fs = [pickle.load(open(sim_stats_path(f"abm_{cfg}", sym, d, sd_), "rb"))["moments"] for sd_ in (1, 2)
                      if sim_stats_path(f"abm_{cfg}", sym, d, sd_).exists()]
                if fs:
                    s.append(np.mean(fs, axis=0)); r.append(real[i])
            if len(s) < len(days):
                line += f" | {cfg}: {len(s)}/{len(days)} days"
                if not s:
                    continue
            s, r = np.array(s), np.array(r)
            z = (s - r) / sd
            J = float(np.mean(z ** 2))
            res[cfg] = {"J": J, "n_days": len(s), "z": dict(zip(NAMES, z.mean(axis=0).round(2).tolist()))}
            line += f" | {cfg} J {J:6.2f} rv {z[:, 12].mean():+.1f} sprd {z[:, 8].mean():+.1f} C10 {z[:, 10].mean():+.1f}"
        out[f"{sym}/{era}"] = res
        print(line, flush=True)
json.dump(out, open(OUT, "w"), indent=1)
