"""Book-realism screen of candidate fixes (the Stage 7 closed-loop screen, `runs/stage7_inc4/closed_loop.py`):
full-day simulations (09:45-15:45, no agents) of every development stock-day with its leave-one-day-out fit,
2 seeds, 13 moments (order rates by kind and side, best sizes, spread, trade-sign autocorrelation at lags 1 and 10,
mid changes per minute, 1-minute realised variance) against the real day. J = mean over days and moments of the
squared error in units of the real across-day sd.
    PYTHONPATH=python FLOWSIM=bin/flow-sim python scripts/rank/jscreen.py sim TAG [TAG ...]
    PYTHONPATH=python python scripts/rank/jscreen.py table TAG [TAG ...]
"""
import json
import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np

from mscl_v2.exp import abm_calib as A
from mscl_v2.exp.common import DATA
from mscl_v2.exp.m1_screen import daystats_path, screen_days

import os  # noqa: E402

SYMS = tuple(os.environ.get("RANK_SYMS", "AMD,INTC,MSFT,NVDA").split(","))  # env RANK_SYMS: other stocks
SET = os.environ.get("JS_SET", "")  # env JS_SET: suffix of the output files for another stock set
SEEDS = (4100, 4101)
NAMES = ["addB", "addA", "canB", "canA", "mktB", "mktS", "L1b", "L1a", "sprd", "C1", "C10", "midchg", "rv"]
OUT = DATA / "flow" / "stats" / "clmomx"


def cells():
    for sym in SYMS:
        for era in ("A", "C"):
            for d in screen_days(era):
                if daystats_path(sym, d).exists():
                    yield sym, era, d


def sim_one(args):
    model, sym, d, seed = args
    work = DATA / "flow" / "sim_clmomx"
    work.mkdir(parents=True, exist_ok=True)
    A.MODEL = model
    try:
        return model, sym, d, seed, A.simulate(sym, d, A.X0, 1.5, seed, work, "m3qdr").tolist()
    except Exception as e:  # noqa: BLE001 (reported, the day is left out)
        print("FAILED", model, sym, d, seed, repr(e), flush=True)
        return model, sym, d, seed, None


def main():
    cmd, tags = sys.argv[1], sys.argv[2:]
    if cmd == "sim":
        procs = int(__import__("os").environ.get("SLURM_CPUS_PER_TASK", "16"))
        for m in tags:
            out = OUT / f"{m}{SET}.json"
            if out.exists():
                continue
            res = {}
            with ProcessPoolExecutor(procs) as ex:
                for m_, s, d, sd, mo in ex.map(sim_one, [(m, s, d, sd) for s, e, d in cells() for sd in SEEDS]):
                    if mo is not None:
                        res.setdefault(s, {}).setdefault(d, []).append(mo)
            OUT.mkdir(parents=True, exist_ok=True)
            out.write_text(json.dumps(res))
            print("saved", out, flush=True)
    elif cmd == "table":
        sims = {m: json.loads((OUT / f"{m}{SET}.json").read_text()) for m in tags}
        Js = {m: [] for m in tags}
        for sym in SYMS:
            for era in ("A", "C"):
                days = [d for d in screen_days(era) if daystats_path(sym, d).exists()]
                if len(days) < 3:  # FB / META exist in one era each
                    continue
                real = A.real_moments(sym, days)
                sd = real.std(axis=0, ddof=1)
                print(f"{sym} {era}")
                for m in tags:
                    ok = [i for i, d in enumerate(days) if d in sims[m].get(sym, {})]
                    s = np.array([np.mean(sims[m][sym][days[i]], axis=0) for i in ok])
                    e = (s - real[ok]) / sd
                    J = float(np.mean(e ** 2))
                    Js[m].append(J)
                    print(f"   {m:16s} J {J:6.2f}  " + " ".join(f"{n}:{z:+.1f}" for n, z in zip(NAMES, e.mean(axis=0))))
        print("mean J", {m: round(float(np.mean(v)), 3) for m, v in Js.items()})
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
