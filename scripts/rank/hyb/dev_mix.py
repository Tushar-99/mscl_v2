"""Development screen for a hybrid (third ranking study): cost-level stand-ins for hybrids of our model and the
transformer, built from the second study's merged rows (32 stocks, now development data, analysed once already).
A run-level mixture with weight w (each run draws its generator: ours with prob. w, transformer otherwise) has the
expected tactic cost w*ours + (1-w)*tfx; a state gate uses the transformer when the real spread at entry exceeds one
tick. Post hoc, development only: not evidence.
    python scripts/rank/hyb/dev_mix.py WORK/primary OUT.json"""
import json
import sys

import numpy as np

sys.path.insert(0, "python")
from mscl_v2.rank import analyze as A  # noqa: E402

BASE = ("tfx", "hqr", "qr", "pois")
orig = A.load_place
CAND = None


CACHE = {}


def lp(*a, **k):
    if "U" not in CACHE:
        CACHE["U"] = orig(*a, **k)
    U0, n_all, n_kept, dropped = CACHE["U"]
    U = {u: {**x, "c": dict(x["c"])} for u, x in U0.items()}
    for u, x in U.items():
        c, one = x["c"], (x["spread"] <= 1.5)[:, None]
        o, t = c["ours"].copy(), c["tfx"]
        if CAND.startswith("mix"):
            w = int(CAND[3:]) / 100
            c["ours"] = w * o + (1 - w) * t
        elif CAND == "gate":
            c["ours"] = np.where(one, o, t)
    return U, n_all, n_kept, dropped


A.load_place = lp
out = {}
for CAND in ("mix25", "mix50", "mix75", "gate"):
    r = A.analyse(sys.argv[1], arms=("ours",) + BASE, seeds=(1, 2), exclude=(), part="A")
    s = r["summary"]
    out[CAND] = {"summary": {k: {a: s[k][a]["mean"] for a in s[k]} for k in ("rho", "pde", "regret")},
                 "rule": r["rule"], "primary": r["primary"]}
    print(CAND, {k: round(s[k]["ours"]["mean"], 3) for k in ("rho", "pde", "regret")}, r["rule"], flush=True)
Path = __import__("pathlib").Path
Path(sys.argv[2]).write_text(json.dumps(out, indent=1, default=float))
