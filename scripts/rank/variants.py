"""Candidate fixes for the passive-fill bias (ranking study follow-up; development stocks only).

Each variant is the paper model's leave-one-day-out fit (`m3qdrktv`) plus existing, separately estimated components,
all from the same training days (the test day is never used):
  f   EV-18 follow covariate: add and market-order baselines × [follows, against] the last mid move
  r   EV-19 refill of gaps opened by a trade or a cancellation, on every stock-era (the paper uses it on one-tick
      stocks of 2019-21 only; those keep their own)
  bh  EV-20 level-formation burst with EV-21 hits (joiners and hits at a new best level)
Nothing is fitted to fills or to the ranking.
    PYTHONPATH=python python scripts/rank/variants.py refstats   (refill statistics missing upstream)
    PYTHONPATH=python python scripts/rank/variants.py build BASE COMPONENTS [COMPONENTS ...]   e.g. build m3qdrktv f r bh fr
"""
import json
import pickle
import sys
from concurrent.futures import ProcessPoolExecutor

from mscl_v2.calib import m1
from mscl_v2.exp.common import DATA
from mscl_v2.exp.m1_screen import daystats_path, params_path, screen_days

SYMS = tuple(__import__("os").environ.get("RANK_SYMS", "AMD,INTC,MSFT,NVDA").split(","))  # env RANK_SYMS: other stocks


def cells():
    for sym in SYMS:
        for era in ("A", "C"):
            for d in screen_days(era):
                if daystats_path(sym, d).exists():
                    yield sym, era, d


def stats(kind, sym, days):
    out = []
    for x in days:
        f = DATA / "flow" / "stats" / (kind + "x") / sym / f"{x}.pkl"  # computed here when missing upstream
        if not f.exists():
            f = DATA / "flow" / "stats" / kind / sym / f"{x}.pkl"
        out.append(pickle.loads(f.read_bytes()))
    return out


def refill_one(args):
    """Refill statistics of one real day (`closed_loop.refill_one`), written to refill2x when refill2 lacks it."""
    from mscl_v2.bench.tables import load_unit
    from mscl_v2.exp.common import real_stem
    sym, era, d = args
    if (DATA / "flow" / "stats" / "refill2" / sym / f"{d}.pkl").exists():
        return None
    out = DATA / "flow" / "stats" / "refill2x" / sym / f"{d}.pkl"
    if not out.exists():
        u = load_unit(real_stem(sym, d), parts=("flow", "orders"))
        st = {"mkt": m1.refill_stats(u), "cancel": m1.refill_stats(u, opener=m1.CANCEL)}
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(pickle.dumps(st))
    return str(out)


def build_one(args):
    sym, era, d, base, comps = args
    tag = f"{base}_{comps}"
    out = params_path(tag, sym, d)
    p = json.loads(params_path(base, sym, d).read_text())
    days = [x for x in screen_days(era) if x != d and daystats_path(sym, x).exists()]
    info = {"base": base, "components": comps, "training_days": days}
    if "f" in comps:
        p["follow"] = m1.follow_factors(stats("follow", sym, days))
    if "r" in comps and "refill" not in p:
        st = stats("refill2", sym, days)
        p["refill"] = m1.refill_params([x["mkt"] for x in st])
        p["refill_cancel"] = m1.refill_params([x["cancel"] for x in st])
        info["refill_added"] = True
    if "bh" in comps:
        p["burst"] = m1.burst_params(stats("burst3", sym, days))
    p["provenance"]["rank_fix"] = info
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(p))
    return str(out)


def main():
    cmd = sys.argv[1]
    if cmd == "refstats":
        with ProcessPoolExecutor(16) as ex:
            for r in ex.map(refill_one, list(cells())):
                if r:
                    print("stats", r, flush=True)
        return
    base, comps = sys.argv[2], sys.argv[3:]
    assert cmd == "build"
    tasks = [(s, e, d, base, c) for c in comps for s, e, d in cells()]
    with ProcessPoolExecutor(16) as ex:
        for r in ex.map(build_one, tasks):
            print("built", r, flush=True)


if __name__ == "__main__":
    main()
