"""Adoption rule of runs/rank2/NOTES.md (2026-12-23 08:13 IST) for a candidate model change, Part A side.
    python scripts/rank/adopt_eval.py OUT.json BASE_DIR NEW_DIR CAND [SEEDS]
BASE_DIR: development Part A rows with the real arm (52 entries); NEW_DIR: rows of arms "ours" (paper model, rerun with
the same build as the candidate) and CAND. Per stock-era: PDE and Spearman rho of both; the rule's parts 1 and 2.
Part 3 (book realism J) comes from scripts/rank/jscreen.py table."""
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, "python")
from mscl_v2.rank import analyze as A  # noqa: E402
from mscl_v2.rank.place import TACTICS  # noqa: E402

A.STRATS = list(TACTICS)
out, base, new, cand = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4]
seeds = tuple(int(x) for x in (sys.argv[5] if len(sys.argv) > 5 else "1,2,3,4").split(","))
work = Path(out).with_suffix(".merged")
work.mkdir(parents=True, exist_ok=True)
n = 0
for f in sorted(new.glob("*.json")):
    if not (base / f.name).exists():
        print("no base rows for", f.name)
        continue
    b, x = json.loads((base / f.name).read_text()), json.loads(f.read_text())
    assert b["entries"] == x["entries"], f.name
    b["rows"] = [r for r in b["rows"] if r["arm"] == "real"] + [r for r in x["rows"] if r["arm"] in ("ours", cand)]
    b["arms"] = ["ours", cand]
    (work / f.name).write_text(json.dumps(b))
    n += 1
U, n_all, n_kept, small = A.load_place(work, ("ours", cand), seeds)
M = A.unit_metrics(U, ("ours", cand))
units = sorted(M)
pde = {a: np.array([M[u][a]["pde"] for u in units]) for a in ("ours", cand)}
rho = {a: np.array([M[u][a]["rho"] for u in units]) for a in ("ours", cand)}
better = int((pde[cand] < pde["ours"]).sum())
r1 = bool(pde[cand].mean() < pde["ours"].mean() and better >= 2 * len(units) / 3)
r2 = bool(rho[cand].mean() >= rho["ours"].mean() - 0.02)
res = {"stock_days": n, "entries_read": n_all, "entries_kept": n_kept, "units": units,
       "pde": {a: v.tolist() for a, v in pde.items()}, "rho": {a: v.tolist() for a, v in rho.items()},
       "pde_mean": {a: float(v.mean()) for a, v in pde.items()}, "rho_mean": {a: float(v.mean()) for a, v in rho.items()},
       "pde_better_units": better, "part1_pde": r1, "part2_rho": r2,
       "bias": {a: dict(zip(A.STRATS, np.mean([(U[u]["c"][a] - U[u]["c"]["real"]).mean(0) for u in units], 0).tolist()))
                for a in ("ours", cand)}}
Path(out).write_text(json.dumps(res, indent=1))
print("stock-days", n, "entries kept", n_kept, "of", n_all)
for u in units:
    print(f"{u:8s} PDE ours {M[u]['ours']['pde']:.3f} {cand} {M[u][cand]['pde']:.3f}   rho ours {M[u]['ours']['rho']:.3f} {cand} {M[u][cand]['rho']:.3f}")
print("mean PDE", {a: round(float(v.mean()), 3) for a, v in pde.items()}, "better on", better, "of", len(units), "->", r1)
print("mean rho", {a: round(float(v.mean()), 3) for a, v in rho.items()}, "->", r2)
print("bias (sim - real, bp)")
for s in A.STRATS:
    print(f"   {s:12s} " + " ".join(f"{a} {res['bias'][a][s]:+.2f}" for a in ("ours", cand)))
