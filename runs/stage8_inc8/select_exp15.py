"""Stage 8 increment 8: the Stage 7 selection rule applied to Experiment 15 (reports/stage8_increment8.md §2).

Per stock-era with both folds of the candidate evaluated: held-out J (as `runs/stage7_inc4/heldout_J.py`: mean over
the test days of both folds and the 13 moments of ((sim − real) / real across-day sd)², two seeds per day) of the
current selection and of the candidate (the same configuration with the M7 sizes, labc recalibrated). The lower J is
selected. Writes runs/stage8_inc8/selection.json (entries only for stock-eras where the candidate wins; the others
keep the Stage 7 choice in `exp5.selected`) and runs/stage8_inc8/selection_J.json (every J), and prints the newly
decided stock-eras as "DECIDED SYM ERA".

    PYTHONPATH=python python runs/stage8_inc8/select_exp15.py
"""
import json
import pickle
from pathlib import Path

import numpy as np

from mscl_v2.exp import abm_calib as A
from mscl_v2.exp.m1_screen import sim_stats_path

R = Path("runs/stage8_inc8")
NAMES = ["addB", "addA", "canB", "canA", "mktB", "mktS", "L1b", "L1a", "sprd", "C1", "C10", "midchg", "rv"]
CAND = {
    "x": ({"experiment": 13, "cfg": "labc_m3qdrx_wide"},
          {"experiment": 15, "model": "m3qdrxt", "bounds": "wide", "tag": "_m3qdrxt_wide", "cfg": "labc_m3qdrxt_wide"}),
    "r": ({"experiment": 12, "cfg": "labc"},
          {"experiment": 15, "model": "m3qdrt", "bounds": "default", "tag": "_m3qdrt", "cfg": "labc_m3qdrt"}),
}
BG = ["m3qdr_m3qdrx_wide", "m3qdr_m3qdrxt_wide", "m3qdr", "m3qdr_m3qdrt"]


def heldout(sym, era, cfg, days, real, sd):
    s, r = [], []
    for i, d in enumerate(days):
        fs = [pickle.load(open(sim_stats_path(f"abm_{cfg}", sym, d, k), "rb"))["moments"] for k in (1, 2)
              if sim_stats_path(f"abm_{cfg}", sym, d, k).exists()]
        if len(fs) == 2:
            s.append(np.mean(fs, axis=0))
            r.append(real[i])
    if len(s) < len(days):
        return None
    z = (np.array(s) - np.array(r)) / sd
    return {"J": float(np.mean(z ** 2)), "z": dict(zip(NAMES, z.mean(axis=0).round(2).tolist())), "n_days": len(s)}


sel_path, j_path = R / "selection.json", R / "selection_J.json"
sel = json.loads(sel_path.read_text()) if sel_path.exists() else {}
res = json.loads(j_path.read_text()) if j_path.exists() else {}
for sym in ("AMD", "MSFT", "INTC", "NVDA"):
    for era in ("A", "C"):
        key = f"{sym}/{era}"
        if res.get(key, {}).get("decision"):
            continue
        f0, f1 = A.folds(era)
        days = f0 + f1
        real = A.real_moments(sym, days)
        sd = real.std(axis=0, ddof=1)
        old, new = CAND["x" if (era == "A" or sym == "MSFT") else "r"]
        jo, jn = heldout(sym, era, old["cfg"], days, real, sd), heldout(sym, era, new["cfg"], days, real, sd)
        row = {"current": {**old, **(jo or {})}, "candidate": {**new, **(jn or {})},
               "background": {b: heldout(sym, era, b, days, real, sd) for b in BG}}
        if jo and jn:
            row["decision"] = "M7" if jn["J"] < jo["J"] else "current"
            if row["decision"] == "M7":
                sel[key] = {k: new[k] for k in ("experiment", "model", "bounds", "tag")}
            print(f"DECIDED {sym} {era} J current {jo['J']:.2f} candidate {jn['J']:.2f} -> {row['decision']}", flush=True)
        res[key] = row
# atomic: EXP-5 shards read selection.json at their start
for path, obj in ((sel_path, sel), (j_path, res)):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, indent=1) + "\n")
    tmp.rename(path)
