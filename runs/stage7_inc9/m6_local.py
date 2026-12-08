"""M6 first look (Stage 7 increment 9): on one real day, the excitation and baseline refitted with the hit-queue
market-order multipliers f (warm start from the leave-one-day-out m3qdrc1r fit), then simulated on the same day.
Writes `m6_<SYM>.json` and the simulation `simm6_<SYM>` to W; the plain refit of increment 8 (`plain_<SYM>.json`,
`simplain_<SYM>`) is the comparison. In-sample: a direction check, not a validation.

    PYTHONPATH=python python runs/stage7_inc9/m6_local.py INTC AMD
"""
import json
import subprocess
import sys

import numpy as np

from mscl_v2.bench.tables import load_unit
from mscl_v2.calib import hawkes, m1
from mscl_v2.exp.m1_screen import bins_path

W = "/var/tmp/s24124/store/lone"
DAY = "2019-12-30"
np.set_printoptions(precision=2, suppress=True, linewidth=200)

for S in sys.argv[1:]:
    p = json.load(open(f"data/flow/params/m3qdrc1r/{S}/loo_{DAY}.json"))
    bins = json.loads(bins_path(S, "A").read_text())["bins"]
    u = load_unit(f"{W}/real/{S}", parts=("flow", "orders"), orders_alive=True)
    ds = m1.day_stats(u, bins, S)
    ev = hawkes.events(u, bins, mq=True)
    del u
    init = {"mu": np.array([p["add_rate"][0], p["add_rate"][1], p["mkt_rate"][0], p["mkt_rate"][1]]),
            "season": np.array([p["season"]["add"][0], p["season"]["add"][1], p["season"]["mkt"][0], p["season"]["mkt"][1]]),
            "alpha": np.array(p["hawkes"]["alpha"])}
    fit = hawkes.em([ev], ds.T[None], p, iters=150, init=init, qmod=True, accel="squarem")
    q = hawkes.add_to_params(p, fit)
    for k in ("refill", "refill_cancel", "burst", "level_age"):
        if p.get(k) is not None:
            q[k] = p[k]
    json.dump(q, open(f"{W}/m6_{S}.json", "w"))
    plain_ll = json.load(open(f"{W}/plain_{S}.json"))["provenance"]["hawkes"]["loglik"]
    print(f"{S} m6: loglik {fit['loglik'][-1]:.1f} (plain refit {plain_ll:.1f})  E-steps {fit['iterations']}  "
          f"spectral radius {hawkes.spectral_radius(fit['alpha']):.3f}", flush=True)
    print("   hit-queue bins (shares):", ["<100", "<200", "<500", "<1k", "<2k", "<5k", "≥5k"])
    print("   f MKT buy (ask queue) :", fit["fq"][0, :-1])
    print("   f MKT sell (bid queue):", fit["fq"][1, :-1])
    print("   MKT children by bin   :", ev["Nq"][:, :-1].astype(int).tolist())
    subprocess.run(["target/release/flow-sim", f"data/nasdaq/itch/{DAY}", S, "--model", "m3", "--params",
                    f"{W}/m6_{S}.json", "--from", "09:45", "--to", "15:45", "--seed", "3", "--out",
                    f"{W}/simm6_{S}"], check=True, stdout=subprocess.DEVNULL)
