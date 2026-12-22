"""Stage 8 increment 8, local closed-loop check of M7 on the held-out day 30 Dec 2019 (INTC, AMD), background alone.

For each variant (leave-one-day-out parameters, several seeds): the 13 closed-loop moments of `abm_calib.moments` as
z = (sim - real) / sd with sd the real across-day sd of era A (`runs/stage7_inc9/real_sd_eraA.json`), J = mean z^2;
and the hit-queue statistics of `mq_diag.py` (hits per second, share of hits that clear the level, median r) by
bin of the queue hit, against the real day.

    PYTHONPATH=python python runs/stage8_inc8/local_check.py OUT.json VARIANT[,VARIANT] [SEEDS]
"""
import json
import sys
import warnings
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import mq_diag  # noqa: E402

from mscl_v2.exp import abm_calib as A  # noqa: E402

warnings.filterwarnings("ignore")
SIMS = Path("/var/tmp/s24124/store/stage8_inc8/sims")
REAL = Path("/var/tmp/s24124/mscl_data/flow/real/2019-12-30")
SHORT = ["addB", "addA", "canB", "canA", "mktB", "mktS", "L1b", "L1a", "sprd", "C1", "C10", "midch", "rv"]
LAB = ["<100", "<200", "<500", "<1k", "<2k", "<5k", ">=5k"]


def hq(st: dict) -> dict:
    T = np.array(st["T"]).sum(1)
    H = np.array(st["H"]).sum(1)
    return {"secs": T, "hits": H, "clear": np.array(st["clear"]), "r_med": np.array(st["r_q"])[:, 1]}


def summarise(stats: list[dict]) -> dict:
    s = [hq(x) for x in stats]
    T = sum(x["secs"] for x in s)
    H = sum(x["hits"] for x in s)
    C = sum(x["clear"] for x in s)
    return {"rate": (H / np.maximum(T, 1e-9)).tolist(), "clear": (C / np.maximum(H, 1)).tolist(),
            "r_med": np.nanmean([x["r_med"] for x in s], axis=0).tolist(), "secs": (T / len(s)).tolist(),
            "hits": (H / len(s)).tolist()}


out_path, variants = sys.argv[1], sys.argv[2].split(",")
seeds = [int(x) for x in (sys.argv[3] if len(sys.argv) > 3 else "1,2,3,4").split(",")]
res = {}
for S in ("INTC", "AMD"):
    sd = np.array(json.load(open("runs/stage7_inc9/real_sd_eraA.json"))[S])
    real_m = A.moments(REAL / S)
    res[S] = {"real": {"hq": summarise([mq_diag.stem_stats(str(REAL / S))]), "moments": real_m.tolist()}}
    print(f"{S:<8} {'':>9} " + " ".join(f"{s:>6}" for s in SHORT) + "      J")
    for v in variants:
        stems = [SIMS / f"{v}_{S}_s{s}" for s in seeds if (SIMS / f"{v}_{S}_s{s}.flow.json").exists()]
        if not stems:
            continue
        zs = np.array([(A.moments(st) - real_m) / sd for st in stems])
        J = (zs ** 2).mean(1)
        res[S][v] = {"z": zs.tolist(), "J": J.tolist(), "hq": summarise([mq_diag.stem_stats(str(st)) for st in stems]),
                     "seeds": len(stems)}
        print(f"  {v:>15} " + " ".join(f"{x:6.2f}" for x in zs.mean(0)) + f"  {J.mean():5.2f}  (n={len(stems)})")
    print(f"  {'hit rate /s':<22}" + " ".join(f"{x:>7}" for x in LAB))
    for v in ["real"] + [v for v in variants if v in res[S]]:
        h = res[S][v]["hq"]
        print(f"  {v:>15} rate  " + " ".join(f"{x:7.2f}" for x in h["rate"]))
        print(f"  {'':>15} clear " + " ".join(f"{x:7.2f}" for x in h["clear"]))
        print(f"  {'':>15} r med " + " ".join(f"{x:7.2f}" for x in h["r_med"]))
        print(f"  {'':>15} secs  " + " ".join(f"{x:7.0f}" for x in h["secs"]))
json.dump(res, open(out_path, "w"), indent=1)
