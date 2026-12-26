"""Development screen at equal run budget (third ranking study): a run-level mixture uses as many runs as each
baseline (2 per tactic, side and entry): seed 1 from one generator and seed 2 from the other. Pseudo-arms are added
to every stock-day's rows as they are read; the analysis is the frozen one (analyze.analyse, part A).
  fmix   seed 1 = ours, seed 2 = transformer          (50/50 mixture)
  fgate  both seeds from ours when the real spread at entry is one tick, else both from the transformer
  ours2  ours alone (reference, the same rows as "ours")
Post hoc, development only (the second study's 32 stocks, analysed once already).
    python scripts/rank/hyb/dev_mix2.py WORK/primary OUT.json"""
import json
import sys
from pathlib import Path

sys.path.insert(0, "python")
from mscl_v2.rank import analyze as A  # noqa: E402

TICK = A.TICK
_loads = json.loads


def loads(s, *a, **k):
    d = _loads(s, *a, **k)
    if not isinstance(d, dict) or "rows" not in d:
        return d
    sp = {r["e"]: r["spread0"] for r in d["rows"] if r["arm"] == "real" and r.get("spread0") is not None}
    add = []
    for r in d["rows"]:
        a, s_ = r["arm"], r["seed"]
        if (a == "ours" and s_ == 1) or (a == "tfx" and s_ == 2):
            add.append({**r, "arm": "fmix"})
        one = sp.get(r["e"]) is not None and sp[r["e"]] / TICK <= 1.5
        if (a == "ours" and one) or (a == "tfx" and not one):
            add.append({**r, "arm": "fgate"})
    d["rows"] += add
    return d


class J:
    loads = staticmethod(loads)
    dumps = staticmethod(json.dumps)


A.json = J
out = {}
for cand in ("fmix", "fgate"):
    orig = A.load_place

    def lp(*a, cand=cand, **k):
        a = (a[0], tuple(a[1]) + (cand,)) + tuple(a[2:])
        U, n_all, n_kept, dropped = orig(*a, **k)
        for x in U.values():
            x["c"]["ours"] = x["c"].pop(cand)
        return U, n_all, n_kept, dropped
    A.load_place = lp
    r = A.analyse(sys.argv[1], arms=("ours", "tfx", "hqr", "qr", "pois"),
                  seeds=(1, 2), exclude=(), part="A")
    A.load_place = orig
    s = r["summary"]
    out[cand] = {"summary": {k: {a: s[k][a]["mean"] for a in s[k]} for k in ("rho", "pde", "regret")},
                 "rule": r["rule"], "primary": r["primary"]}
    print(cand, {k: round(s[k]["ours"]["mean"], 3) for k in ("rho", "pde", "regret")}, r["rule"], flush=True)
Path(sys.argv[2]).write_text(json.dumps(out, indent=1, default=float))
