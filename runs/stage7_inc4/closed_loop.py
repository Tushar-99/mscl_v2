"""Closed-loop effect of the capped prior: the M3qdr leave-one-day-out fits with only the cancellation part refitted
(prior_cap = a0; the excitation does not depend on it), simulated on every screen day (2 seeds), moments against real.

  python closed_loop.py build A0 [A0 ...]     refit the cancel parts (params m3qdrc<a0>)
  python closed_loop.py sim MODEL [MODEL ...]   moments of the closed-loop runs (data/flow/stats/clmom/<model>.json)
  python closed_loop.py table MODEL [MODEL ...]
"""
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from mscl_v2.calib import m1
from mscl_v2.exp import abm_calib as A
from mscl_v2.exp.common import DATA, load_pickle
from mscl_v2.exp.m1_screen import daystats_path, params_path, screen_days

SYMS = ("AMD", "MSFT", "INTC", "NVDA")
SEEDS = (4100, 4101)


def build_one(args):
    sym, era, d, a0 = args
    out = params_path(f"m3qdrc{a0:g}", sym, d)
    if out.exists():
        return str(out)
    p = json.loads(params_path("m3qdr", sym, d).read_text())
    days = [x for x in screen_days(era) if x != d and daystats_path(sym, x).exists()]
    ds = [load_pickle(daystats_path(sym, x)) for x in days]
    Nc, EP, ER, EB, NcD, ED = (sum(getattr(x, a) for x in ds) for a in ("Nc", "EP", "ER", "EB", "NcD", "ED"))
    c2 = [m1.em_c2(Nc[k], EP[k], ER[k], EB[k], size=True, NcD=NcD[k], ED=ED[k], prior_cap=a0) for k in range(2)]
    c = p["cancel"]
    c["planned"] = [c2[k]["planned"].tolist() for k in range(2)]
    c["reactive"] = [c2[k]["reactive"].tolist() for k in range(2)]
    c["best"] = {"planned": [c2[k]["planned_best"].tolist() for k in range(2)], "mult": [c2[k]["mult"].tolist() for k in range(2)]}
    c["away"] = [c2[k]["dist_mult"].tolist() for k in range(2)]
    p["provenance"]["cancel_refit"] = {"prior_cap": a0, "from": str(params_path("m3qdr", sym, d).relative_to(DATA.parent)),
                                       "training_days": days}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(p))
    return str(out)


def follow_one(args):
    """Follow statistics of one real day (cached)."""
    import pickle
    from mscl_v2.bench.tables import load_unit
    from mscl_v2.exp.common import real_stem
    from mscl_v2.exp.m1_screen import bins_path
    sym, era, d = args
    out = DATA / "flow" / "stats" / "follow" / sym / f"{d}.pkl"
    if not out.exists():
        bins = json.loads(bins_path(sym, era).read_text())["bins"]
        st = m1.follow_stats(load_unit(real_stem(sym, d), parts=("flow",)), bins)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(pickle.dumps(st))
    return str(out)


def add_follow(args):
    """Model <base>f: the base's leave-one-day-out fit plus the follow covariate from the same training days."""
    import pickle
    sym, era, d, base = args
    out = params_path(base + "f", sym, d)
    p = json.loads(params_path(base, sym, d).read_text())
    days = [x for x in screen_days(era) if x != d and daystats_path(sym, x).exists()]
    st = [pickle.loads((DATA / "flow" / "stats" / "follow" / sym / f"{x}.pkl").read_bytes()) for x in days]
    p["follow"] = m1.follow_factors(st)
    p["provenance"]["follow"] = {"training_days": days}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(p))
    return str(out), p["follow"]


def refill_one(args):
    """Refill statistics of one real day (cached)."""
    import pickle
    from mscl_v2.bench.tables import load_unit
    from mscl_v2.exp.common import real_stem
    sym, era, d = args
    out = DATA / "flow" / "stats" / "refill2" / sym / f"{d}.pkl"
    if not out.exists():
        u = load_unit(real_stem(sym, d), parts=("flow", "orders"))
        st = {"mkt": m1.refill_stats(u), "cancel": m1.refill_stats(u, opener=m1.CANCEL)}
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(pickle.dumps(st))
    return str(out)


def add_refill(args):
    """Model <base>r: the base's leave-one-day-out fit plus the refill of trade-opened gaps from the same training days."""
    import pickle
    sym, era, d, base = args
    out = params_path(base + "r", sym, d)
    p = json.loads(params_path(base, sym, d).read_text())
    days = [x for x in screen_days(era) if x != d and daystats_path(sym, x).exists()]
    st = [pickle.loads((DATA / "flow" / "stats" / "refill2" / sym / f"{x}.pkl").read_bytes()) for x in days]
    p["refill"] = m1.refill_params([x["mkt"] for x in st])
    p["refill_cancel"] = m1.refill_params([x["cancel"] for x in st])
    p["provenance"]["refill"] = {"training_days": days}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(p))
    return str(out), p["refill"]["prob"] + p["refill_cancel"]["prob"]


BURST_DIR = "burst2"
SUFFIX = "b"


def burst_one(args):
    import pickle
    from mscl_v2.bench.tables import load_unit
    from mscl_v2.exp.common import real_stem
    sym, era, d = args
    out = DATA / "flow" / "stats" / BURST_DIR / sym / f"{d}.pkl"
    if not out.exists():
        st = m1.burst_stats(load_unit(real_stem(sym, d), parts=("flow", "orders")))
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(pickle.dumps(st))
    return str(out)


def add_burst(args):
    """Model <base>b: the base plus the level-formation burst from the same training days."""
    import pickle
    sym, era, d, base = args
    out = params_path(base + SUFFIX, sym, d)
    p = json.loads(params_path(base, sym, d).read_text())
    days = [x for x in screen_days(era) if x != d and daystats_path(sym, x).exists()]
    st = [pickle.loads((DATA / "flow" / "stats" / BURST_DIR / sym / f"{x}.pkl").read_bytes()) for x in days]
    p["burst"] = m1.burst_params(st)
    p["provenance"]["burst"] = {"training_days": days}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(p))
    return str(out), float(np.dot(p["burst"]["rate"][0], np.diff(p["burst"]["age_edges"])))


A0_CV = {("AMD", "A"): None, ("AMD", "C"): 1.0, ("MSFT", "A"): 10.0, ("MSFT", "C"): 0.3, ("INTC", "A"): 3.0,
         ("INTC", "C"): 10.0, ("NVDA", "A"): None, ("NVDA", "C"): 3.0}  # held-out cancel LL (report §2); None = plain
REFILL_ON = {("AMD", "A"), ("INTC", "A"), ("MSFT", "A")}  # one-tick stocks of era A (report §6)


def assemble_x(args):
    """Model m3qdrx: the cancel refit with the cross-validated a0 of the stock-era (plain prior where it wins), plus the
    trade-gap refill (both openers) on one-tick stocks of era A, from the same training days."""
    import pickle
    sym, era, d = args
    a0 = A0_CV[(sym, era)]
    base = "m3qdr" if a0 is None else f"m3qdrc{a0:g}"
    p = json.loads(params_path(base, sym, d).read_text())
    days = [x for x in screen_days(era) if x != d and daystats_path(sym, x).exists()]
    if (sym, era) in REFILL_ON:
        st = [pickle.loads((DATA / "flow" / "stats" / "refill2" / sym / f"{x}.pkl").read_bytes()) for x in days]
        p["refill"] = m1.refill_params([x["mkt"] for x in st])
        p["refill_cancel"] = m1.refill_params([x["cancel"] for x in st])
    p["provenance"]["m3qdrx"] = {"cancel_from": base, "prior_cap": a0, "refill": (sym, era) in REFILL_ON,
                                 "training_days": days}
    out = params_path("m3qdrx", sym, d)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(p))
    return str(out), base, (sym, era) in REFILL_ON


def sim_one(args):
    model, sym, d, seed = args
    work = DATA / "flow" / "sim_clmom"
    work.mkdir(parents=True, exist_ok=True)
    A.MODEL = model  # run_day reads the params of A.MODEL; config m3qdr = no scale, no agents
    return (model, sym, d, seed, A.simulate(sym, d, A.X0, 1.5, seed, work, "m3qdr").tolist())


def cells():
    for sym in SYMS:
        for era in ("A", "C"):
            for d in screen_days(era):
                if daystats_path(sym, d).exists():
                    yield sym, era, d


def main():
    cmd, args = sys.argv[1], sys.argv[2:]
    if cmd == "build":
        tasks = [(s, e, d, float(a)) for a in args for s, e, d in cells()]
        with ProcessPoolExecutor(16) as ex:
            for r in ex.map(build_one, tasks):
                print("built", r, flush=True)
    elif cmd == "follow":
        with ProcessPoolExecutor(16) as ex:
            list(ex.map(follow_one, list(cells())))
            for base in args:
                for r, fl in ex.map(add_follow, [(s_, e, d, base) for s_, e, d in cells()]):
                    print("built", r, [round(a / b, 2) for a, b in fl], flush=True)
    elif cmd == "refill":
        with ProcessPoolExecutor(16) as ex:
            list(ex.map(refill_one, list(cells())))
            for base in args:
                for r, pr in ex.map(add_refill, [(s_, e, d, base) for s_, e, d in cells()]):
                    print("built", r, [round(x, 3) for x in pr], flush=True)
    elif cmd in ("burst", "bursth"):
        if cmd == "bursth":
            global BURST_DIR, SUFFIX
            BURST_DIR, SUFFIX = "burst3", "bh"
        with ProcessPoolExecutor(16) as ex:
            list(ex.map(burst_one, list(cells())))
            for base in args:
                for r, nj in ex.map(add_burst, [(s_, e, d, base) for s_, e, d in cells()]):
                    print("built", r, round(nj, 2), flush=True)
    elif cmd == "assemble":
        with ProcessPoolExecutor(16) as ex:
            for r in ex.map(assemble_x, list(cells())):
                print("built", *r, flush=True)
    elif cmd == "sim":
        tasks = [(m, s, d, sd) for m in args for s, e, d in cells() for sd in SEEDS]
        res = {}
        with ProcessPoolExecutor(16) as ex:
            for m, s, d, sd, mo in ex.map(sim_one, tasks):
                res.setdefault(m, {}).setdefault(s, {}).setdefault(d, []).append(mo)
        for m, v in res.items():
            out = DATA / "flow" / "stats" / "clmom" / f"{m}.json"
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(json.dumps(v))
            print("saved", out, flush=True)
    else:
        names = ["addB", "addA", "canB", "canA", "mktB", "mktS", "L1b", "L1a", "sprd", "C1", "C10", "midchg", "rv"]
        sims = {m: json.loads((DATA / "flow" / "stats" / "clmom" / f"{m}.json").read_text()) for m in args}
        for sym in SYMS:
            for era in ("A", "C"):
                days = [d for d in screen_days(era) if daystats_path(sym, d).exists()]
                real = A.real_moments(sym, days)
                sd = real.std(axis=0, ddof=1)
                line = f"{sym} {era} real " + " ".join(f"{n}:{v:+.2f}" for n, v in zip(names, real.mean(axis=0)))
                print(line)
                for m in args:
                    s = np.array([np.mean(sims[m][sym][d], axis=0) for d in days])
                    z = (s - real).mean(axis=0) / sd  # mean daily error in units of the real across-day sd
                    J = float(np.mean(((s - real) / sd) ** 2))
                    print(f"   {m:10s} J {J:7.2f}  " + " ".join(f"{n}:{v:+.2f}({zz:+.1f})" for n, v, zz in zip(names, s.mean(axis=0), z)))


if __name__ == "__main__":
    main()
