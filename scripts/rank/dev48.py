"""Development diagnostic on the 48 stocks now usable for development (dev 4 + first confirmation 20 + sealed 24):
per tick class, per-tactic bias (arm - real, bp) and the tactic pairs each arm orders wrongly most often.
    python scripts/rank/dev48.py OUT.json DIR [DIR ...]"""
import json
import sys
from collections import defaultdict
from itertools import combinations

import numpy as np

sys.path.insert(0, "python")
from mscl_v2.rank import analyze as A  # noqa: E402
from mscl_v2.rank.place import TACTICS  # noqa: E402

A.STRATS = S = list(TACTICS)
ARMS = ("ours", "hqr", "qr")
out, dirs = sys.argv[1], sys.argv[2:]
U = {}
for d in dirs:
    u, *_ = A.load_place(d, ARMS, (1, 2, 3, 4), ("BKNG",), None)
    U.update(u)
res = {"units": len(U)}
for cls, f in (("large", lambda s: s <= 1.5), ("small", lambda s: s > 1.5)):
    us = [u for u, x in U.items() if f(np.nanmedian(x["spread"]))]
    M = A.unit_metrics({u: U[u] for u in us}, ARMS)
    r = {"n": len(us), "rho": {a: float(np.mean([M[u][a]["rho"] for u in us])) for a in ARMS},
         "pde": {a: float(np.mean([M[u][a]["pde"] for u in us])) for a in ARMS}}
    r["bias"] = {a: {s: float(np.mean([(U[u]["c"][a] - U[u]["c"]["real"]).mean(0)[j] for u in us])) for j, s in enumerate(S)} for a in ARMS}
    r["real"] = {s: float(np.mean([U[u]["c"]["real"].mean(0)[j] for u in us])) for j, s in enumerate(S)}
    wrong = {a: defaultdict(int) for a in ARMS}
    for u in us:
        R = U[u]["c"]["real"].mean(0)
        for a in ARMS:
            X = U[u]["c"][a].mean(0)
            for i, j in combinations(range(len(S)), 2):
                if abs(R[i] - R[j]) > 0.1 and np.sign(R[i] - R[j]) != np.sign(X[i] - X[j]):
                    wrong[a][f"{S[i]}|{S[j]}"] += 1
    r["wrong_pairs"] = {a: sorted(w.items(), key=lambda kv: -kv[1])[:8] for a, w in wrong.items()}
    res[cls] = r
json.dump(res, open(out, "w"), indent=1)
for cls in ("large", "small"):
    r = res[cls]
    print(f"== {cls}-tick units {r['n']}  rho", {a: round(v, 3) for a, v in r["rho"].items()}, "pde", {a: round(v, 3) for a, v in r["pde"].items()})
    print("   tactic       real " + " ".join(f"{a:>6s}" for a in ARMS))
    for s in S:
        print(f"   {s:12s} {r['real'][s]:5.2f} " + " ".join(f"{r['bias'][a][s]:+6.2f}" for a in ARMS))
    for a in ARMS:
        print("   wrong", a, r["wrong_pairs"][a][:6])
