"""Ablation of the increment-3 components on one development day, in sample (`reports/stage7_increment3.md` §2).

For INTC and AMD on 30 Dec 2019 (era A stock edges), fit on that day alone, with two choices of the state bins (queue
quintiles of the era, as in the screen, or of the day itself, as in the first development runs):

* m1     M1 (increment 2)
* m2     M1 + stratified proportional cancellation hazard at the best (the adopted M2)
* m2+off M2 + conditional ADD offset laws (planned M2 marks, Dirichlet prior κ = `m1.KAPPA_OFF`)
* m2+tpl M2 + market-order templates (planned M2 marks)
* m2m    M2 + both planned marks
* m3     M2 + excitation (`calib/hawkes.em` on the day, from α = 0.01)

Set "cancel" (after the screen): m1, m2, m2q (M2 + own L1 size covariate), m2qd (M2q + distance behind the best), m3,
m3q, m3qd (the M2 variants + the same excitation), m3qr, m3qdr (M3q, M3qd with the replace marks by location), with the
Gamma-shrunk stratified hazards and the excitation fitted by SQUAREM.

and run each in closed loop from the real 09:45 book to 15:45 with seeds 1 and 2. Reported per binning: the 13 screen metric
distances to the real day (`bench/metrics.sim_distance`) and the generated event counts relative to the real day.
In-sample and one day: this is the development diagnostic that chose the components; the out-of-sample evidence is the
screen (`exp/m1_screen.py`).

    python -m mscl_v2.exp.m2_ablation run OUT.json [--jobs N] [--set marks|cancel]
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from ..bench import metrics as M
from ..bench.tables import ADD, CANCEL, MKT, load_unit
from ..calib import hawkes, m1
from .common import DATA, ROOT, real_stem
from .m0_screen import edges_path
from .m1_screen import bins_path

DAY, SYMS, SEEDS = "2019-12-30", ("INTC", "AMD"), (1, 2)
BINNINGS = ("era", "day")
SETS = {"marks": ("m1", "m2", "m2+off", "m2+tpl", "m2m", "m3"), "cancel": ("m1", "m2", "m2q", "m2qd", "m3", "m3q", "m3qd", "m3qr", "m3qdr")}
VARIANTS = SETS["marks"]
SIM_MODEL = {"m1": "m1", "m2": "m2", "m2+off": "m2", "m2+tpl": "m2", "m2m": "m2", "m3": "m3", "m2q": "m2", "m3q": "m3",
             "m2qd": "m2", "m3qd": "m3", "m3qr": "m3", "m3qdr": "m3"}
WORK = DATA / "flow" / "ablation_inc3"


def fit_all(sym: str, binning: str) -> dict[str, Path]:
    u = load_unit(real_stem(sym, DAY), parts=("flow", "orders"), orders_alive=True)
    if binning == "era":
        bins = json.loads(bins_path(sym, "A").read_text())["bins"]
    else:
        bins = m1.bins_from([m1.queue_occupation(u)], [m1.spread_occupation(u)])
    ds = m1.day_stats(u, bins, f"{sym} {DAY}")
    ev = hawkes.events(u, bins)
    prov = {"purpose": "increment-3 ablation, in sample", "symbol": sym, "day": DAY, "bins": binning}
    p = {"m1": m1.fit([ds], bins, model="m1", provenance=prov), "m2": m1.fit([ds], bins, model="m2", provenance=prov)}
    if "m2m" in VARIANTS:
        p["m2m"] = m1.fit([ds], bins, model="m2m", provenance=prov)
        p["m2+off"] = {k: v for k, v in p["m2m"].items() if k != "mkt_templates"}
        p["m2+tpl"] = {k: v for k, v in p["m2m"].items() if k != "off_cond"}
        h = hawkes.em([ev], ds.T[None], p["m2"], iters=200)
    else:
        p["m2q"] = m1.fit([ds], bins, model="m2q", provenance=prov)
        p["m2qd"] = m1.fit([ds], bins, model="m2qd", provenance=prov)
        p["m2qr"] = m1.fit([ds], bins, model="m2qr", provenance=prov)
        p["m2qdr"] = m1.fit([ds], bins, model="m2qdr", provenance=prov)
        h = hawkes.em([ev], ds.T[None], p["m2"], iters=600, accel="squarem")
        p["m3q"] = hawkes.add_to_params(p["m2q"], h)
        p["m3qd"] = hawkes.add_to_params(p["m2qd"], h)
        p["m3qr"] = hawkes.add_to_params(p["m2qr"], h)
        p["m3qdr"] = hawkes.add_to_params(p["m2qdr"], h)
    p["m3"] = hawkes.add_to_params(p["m2"], h)
    out = {}
    for v in VARIANTS:
        out[v] = WORK / sym / binning / f"{v}.json"
        out[v].parent.mkdir(parents=True, exist_ok=True)
        m1.save(p[v], out[v])
    return out


def counts(u) -> dict[str, int]:
    k = u.flow["kind"]
    return {"add": int((k == ADD).sum()), "cancel": int((k == CANCEL).sum()), "mkt": int((k == MKT).sum())}


def run_one(sym: str, v: str, seed: int, params: Path) -> Path:
    stem = params.parent / f"{v}_s{seed}"
    subprocess.run([str(ROOT / "target/release/flow-sim"), str(DATA / "nasdaq/itch" / DAY), sym, "--model", SIM_MODEL[v],
                    "--params", str(params), "--from", "09:45", "--to", "15:45", "--seed", str(seed), "--out", str(stem)],
                   check=True, stdout=subprocess.DEVNULL)
    return stem


def one(sym: str, binning: str, jobs: int) -> dict:
    paths = fit_all(sym, binning)
    e = json.loads(edges_path(sym, "A").read_text())
    Fr = M.unit_stats(load_unit(real_stem(sym, DAY)), e)
    cr = counts(load_unit(real_stem(sym, DAY), parts=("flow",)))
    with ThreadPoolExecutor(jobs) as ex:
        futs = {(v, s): ex.submit(run_one, sym, v, s, paths[v]) for v in VARIANTS for s in SEEDS}
        stems = {k: f.result() for k, f in futs.items()}
    rows = {}
    for v in VARIANTS:
        dist, rel = [], []
        for s in SEEDS:
            u = load_unit(stems[(v, s)])
            dist.append([M.sim_distance(m[0], M.unit_stats(u, e), Fr) for m in M.METRICS])
            c = counts(u)
            rel.append([c[k] / cr[k] for k in ("add", "cancel", "mkt")])
            for part in ("flow", "orders", "grid"):
                Path(f"{stems[(v, s)]}.{part}.arrow").unlink(missing_ok=True)
        rows[v] = {"distance_mean": np.mean(dist, axis=0).round(4).tolist(), "distance_by_seed": np.round(dist, 4).tolist(),
                   "counts_rel_real": dict(zip(("add", "cancel", "mkt"), np.mean(rel, axis=0).round(3).tolist()))}
    print(f"\n{sym} {DAY}, {binning} bins (in sample, mean of seeds {SEEDS}); distance to the real day")
    print(f"{'variant':8s} " + " ".join(f"{m[0][2:]:>7s}" for m in M.METRICS) + "   adds  canc  mkts (sim/real)")
    for v in VARIANTS:
        r = rows[v]
        print(f"{v:8s} " + " ".join(f"{x:7.3f}" for x in r["distance_mean"]) + "   " +
              " ".join(f"{r['counts_rel_real'][k]:5.2f}" for k in ("add", "cancel", "mkt")), flush=True)
    return {"real_counts": cr, "queue_edges": json.loads(paths["m1"].read_text())["queue_edges"], "rows": rows}


def run(out: str, jobs: int) -> None:
    res = {"day": DAY, "seeds": list(SEEDS), "variants": list(VARIANTS), "metrics": [m[0] for m in M.METRICS],
           "results": {f"{sym} {b} bins": one(sym, b, jobs) for sym in SYMS for b in BINNINGS}}
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_text(json.dumps(res, indent=1) + "\n")


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("run")
    a.add_argument("out")
    a.add_argument("--jobs", type=int, default=6)
    a.add_argument("--set", default="marks", choices=sorted(SETS))
    x = ap.parse_args(argv)
    global VARIANTS, WORK
    VARIANTS = SETS[x.set]
    if x.set != "marks":
        WORK = WORK.parent / f"ablation_inc3_{x.set}"
    run(x.out, x.jobs)


if __name__ == "__main__":
    sys.exit(main())
