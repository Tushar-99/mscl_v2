"""Precision of the arms in a run directory (development pilot, mechanics): per unit and arm, the standard error of
the unit-level cost C[u, a, s] (sd over windows / sqrt(W)), the seed-to-seed sd of window costs, and the spread of the
real costs across strategies; and the number of seeds per window a simulator arm needs for a target standard error.

    python scripts/rank/noise.py RUN_DIR [TARGET_SE_BP]
"""
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, "python")
from mscl_v2.rank.strategies import STRATEGIES  # noqa: E402

S = list(STRATEGIES)
run_dir = Path(sys.argv[1])
target = float(sys.argv[2]) if len(sys.argv) > 2 else 0.25
per = defaultdict(lambda: defaultdict(list))  # (unit, arm) -> strat -> list of (seed costs) per window
n_run = n_err = 0
walls = defaultdict(list)
bad = 0
for f in sorted(run_dir.glob("*.json")):
    d = json.loads(f.read_text())
    n_err += len(d["errors"])
    era = "A" if d["day"] < "2022" else "C"
    u = f"{d['sym']}_{era}"
    v = defaultdict(dict)
    for r in d["rows"]:
        n_run += 1
        walls[r["arm"]].append(r["wall"])
        if r["completion"] < 1 or r["wrong_side"] or r["killed"] or r["risk_events"] or abs(r["position"]) != d["Q"]:
            bad += 1
        v[(r["arm"], r["strat"], r["seed"])][r["side"]] = r["is"]
    for (a, s, seed), x in v.items():
        if "B" in x and "S" in x:
            per[(u, a)][(s, d["day"], d["k"])].append((x["B"] + x["S"]) / 2)
print("runs", n_run, "errors", n_err, "bad (completion/position/risk)", bad)
print("mean wall s per run", {a: round(float(np.mean(w)), 2) for a, w in walls.items()})
units = sorted({u for u, _ in per})
arms = sorted({a for _, a in per})
print("unit      arm    W   SE(C) median  seed-sd median  real spread across strategies (sd)  seeds for SE", target)
for u in units:
    R = per[(u, "real")]
    Creal = {s: np.mean([np.mean(v) for k, v in R.items() if k[0] == s]) for s in S}
    spread = float(np.std(list(Creal.values())))
    for a in arms:
        P = per[(u, a)]
        if not P:
            continue
        se, sd_seed, W, sd_win_mean = [], [], 0, []
        for s in S:
            ws = [np.array(v) for k, v in P.items() if k[0] == s]
            W = len(ws)
            m = np.array([w.mean() for w in ws])
            se.append(m.std(ddof=1) / np.sqrt(len(m)))
            if a != "real":
                sd_seed.append(np.sqrt(np.mean([w.var(ddof=1) for w in ws if len(w) > 1])))
                sd_win_mean.append(m.std(ddof=1))
        need = ""
        if a != "real":
            # var(window mean of n seeds) = between-window var + seed var / n; solve for the unit SE target
            ss = np.median(sd_seed); sw = np.median(sd_win_mean); n0 = len(next(iter(P.values())))
            between = max(sw ** 2 - ss ** 2 / n0, 0.0)
            room = target ** 2 * W - between
            need = f"{int(np.ceil(ss ** 2 / room)) if room > 0 else 'inf'}"
        print(f"{u:9s} {a:5s} {W:4d} {np.median(se):8.3f} {np.median(sd_seed) if sd_seed else float('nan'):10.2f} {spread:12.3f}      {need}")
