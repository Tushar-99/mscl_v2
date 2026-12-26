"""Part A design check, real arm only: how stable is the real ranking of the tactics within a unit?
Random halves of a unit's entries (200 splits): Spearman between the two halves' tactic means, and the
Spearman-Brown projection to the full unit and to twice the entries. Model-neutral (no simulator arm is read).
    PYTHONPATH=python python scripts/rank/reliability.py RUN_DIR"""
import sys
import numpy as np
from scipy.stats import spearmanr
from mscl_v2.rank import analyze as A
from mscl_v2.rank.place import TACTICS

A.STRATS = list(TACTICS)
U, *_ = A.load_place(sys.argv[1], ("real",), (1,), ("BKNG",), None)
rng = np.random.default_rng(0)
print(f"{'unit':10s} {'n':>5s} {'half':>6s} {'full':>6s} {'x2':>6s}  real means")
for u, x in sorted(U.items()):
    c = x["c"]["real"]
    n = len(c)
    r = []
    for _ in range(200):
        p = rng.permutation(n)
        a, b = c[p[: n // 2]].mean(0), c[p[n // 2:]].mean(0)
        r.append(spearmanr(a, b)[0])
    h = float(np.nanmean(r))
    sb = lambda r, k: k * r / (1 + (k - 1) * r)
    print(f"{u:10s} {n:5d} {h:6.2f} {sb(h, 2):6.2f} {sb(h, 4):6.2f}  " + " ".join(f"{v:.2f}" for v in c.mean(0)))
