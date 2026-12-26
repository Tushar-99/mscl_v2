"""Development diagnostic: how the strategy's own events reach the self-exciting background (paper / nokids /
noparents). On the windows present in every mode: per unit, rho, PDE and regret of ours and hqr against the replay,
and the per-strategy bias (arm - real, bp).

    python scripts/rank/diag_cmp.py DIR_PAPER DIR_NOKIDS DIR_NOPARENTS
"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, "python")
from mscl_v2.rank import analyze as A  # noqa: E402

dirs = dict(zip(("paper", "nokids", "noparents"), sys.argv[1:4]))
common = set.intersection(*[{f.name for f in Path(d).glob("*.json")} for d in dirs.values()])
print("common windows", len(common))
tmp = {}
for m, d in dirs.items():
    t = Path(f"/var/tmp/s24124/rank_diag_common/{m}")
    t.mkdir(parents=True, exist_ok=True)
    for f in t.glob("*.json"):
        f.unlink()
    for n in common:
        (t / n).symlink_to(Path(d).resolve() / n)
    A.MIN_WIN = 5
    U, n_all, n_kept, _ = A.load(t, ("ours", "hqr"), (1, 2, 3, 4), exclude=())
    tmp[m] = (U, A.unit_metrics(U, ("ours", "hqr")))
units = sorted(tmp["paper"][0])
for u in units:
    print(f"\n{u}  windows {len(tmp['paper'][0][u]['days'])}")
    for m, (U, M) in tmp.items():
        print(f"  {m:10s} " + "  ".join(f"{a}: rho {M[u][a]['rho']:+.2f} pde {M[u][a]['pde']:.2f} regret {M[u][a]['regret']:.2f}"
                                       for a in ("ours", "hqr")))
    R = tmp["paper"][0][u]["c"]["real"].mean(0)
    print("  strategy        real   " + "  ".join(f"{m[:6]:>6s}" for m in tmp))
    for j, s in enumerate(A.STRATS):
        print(f"  {s:14s} {R[j]:6.2f}  " + "  ".join(f"{tmp[m][0][u]['c']['ours'].mean(0)[j] - R[j]:+6.2f}" for m in tmp))
