"""Transformer arm vs the other arms on the stock-days it has run (development stocks only).
Merges each transformer output with the stock-day's existing ranking rows (real, ours, hqr, qr, pois), then per tick
class and per stock-era: Spearman rho, pairwise-difference error (PDE, bp), regret, per-tactic bias (arm - real, bp)
and the gap error (bias of crossing minus the mean bias of the resting tactics).
    python scripts/rank/tfx_eval.py OUT.json MERGED_DIR EXTRA_DIR[,EXTRA_DIR] BASE_DIR [BASE_DIR ...]
Extra directories hold rows of further arms for the same stock-days (the transformer, half-fit arms); only stock-days
present in every extra directory are used. Arms: env TFX_ARMS (default ours,hqr,qr,pois,tfx)."""
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, "python")
from mscl_v2.rank import analyze as A  # noqa: E402
from mscl_v2.rank.place import TACTICS  # noqa: E402

A.STRATS = S = list(TACTICS)
import os  # noqa: E402
ARMS = tuple(os.environ.get("TFX_ARMS", "ours,hqr,qr,pois,tfx").split(","))
out, merged, extras, bases = sys.argv[1], Path(sys.argv[2]), [Path(x) for x in sys.argv[3].split(",")], [Path(x) for x in sys.argv[4:]]
tfx = extras[0]
merged.mkdir(parents=True, exist_ok=True)
n = 0
for f in sorted(tfx.glob("*.json")):
    base = next((b / f.name for b in bases if (b / f.name).exists()), None)
    if base is None:
        print("no base rows for", f.name)
        continue
    if not all((e / f.name).exists() for e in extras):
        continue
    b = json.loads(base.read_text())
    for e in extras:
        t = json.loads((e / f.name).read_text())
        assert t["entries"] == b["entries"], f.name
        new = {r["arm"] for r in t["rows"]}
        b["rows"] = [r for r in b["rows"] if r["arm"] not in new] + t["rows"]
        b["arms"] = sorted(set(b["arms"]) | new)
    (merged / f.name).write_text(json.dumps(b))
    n += 1
print("merged", n)
SEEDS = tuple(int(x) for x in os.environ.get("TFX_SEEDS", "1,2").split(","))
U, n_all, n_kept, small = A.load_place(merged, ARMS, SEEDS, ("BKNG",), None)
print("units", len(U), "entries", n_all, "kept", n_kept, "dropped units", small)
j = S.index("cross")


def summary(us):
    M = A.unit_metrics({u: U[u] for u in us}, ARMS)
    r = {"n": len(us), "units": us}
    for k in ("rho", "pde", "regret", "dec"):
        r[k] = {a: float(np.mean([M[u][a][k] for u in us])) for a in ARMS}
    bias = {a: np.mean([(U[u]["c"][a] - U[u]["c"]["real"]).mean(0) for u in us], 0) for a in ARMS}
    r["bias"] = {a: dict(zip(S, map(float, v))) for a, v in bias.items()}
    r["gap"] = {a: float(np.mean([abs(((U[u]["c"][a] - U[u]["c"]["real"]).mean(0))[j]
                                      - np.delete((U[u]["c"][a] - U[u]["c"]["real"]).mean(0), j).mean()) for u in us]))
                for a in ARMS}
    r["real"] = dict(zip(S, map(float, np.mean([U[u]["c"]["real"].mean(0) for u in us], 0))))
    r["per_unit"] = {u: {a: {k: float(M[u][a][k]) for k in ("rho", "pde", "regret")} for a in ARMS} for u in us}
    return r


res = {}
for cls, f in (("all", lambda s: True), ("large", lambda s: s <= 1.5), ("small", lambda s: s > 1.5)):
    us = sorted(u for u, x in U.items() if f(np.nanmedian(x["spread"])))
    if us:
        res[cls] = summary(us)
json.dump(res, open(out, "w"), indent=1)
for cls, r in res.items():
    print(f"== {cls}: {r['n']} stock-eras")
    for k in ("rho", "pde", "regret", "dec", "gap"):
        print(f"   {k:7s}", "  ".join(f"{a} {r[k][a]:.3f}" for a in ARMS))
    print("   tactic       real " + " ".join(f"{a:>6s}" for a in ARMS))
    for s in S:
        print(f"   {s:12s} {r['real'][s]:5.2f} " + " ".join(f"{r['bias'][a][s]:+6.2f}" for a in ARMS))
