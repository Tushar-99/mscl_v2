"""Synthetic recovery of the M1 calibration chain through the engine (Stage 7 increment 2; EXP-2a in miniature,
`calibration_methodology.md` §10).

* Truths, per stock and era: `fit` = M1 fitted on all days of the era; `react` = the same with the reactive hazards
  set to REACT (the real fit's reactive part is near zero, so this variant checks that a reactive component would be
  identified and separated from the planned one through the engine).
* Dataset j (j = 0 … N_SETS − 1): N_DAYS synthetic days; day k starts from the real 09:45 book of era day k mod n
  and runs M1(truth) until 15:45 with its own seed; the flow observer records it as for real days.
* Each dataset is refitted with the real-data estimator, with the truth's state bins, offset support and cell
  merges (the merges are a regularisation choice; with merges re-derived from the simulated data a group's rate
  averages truth rates that differ, which is not what recovery tests); 90 % day-block bootstrap intervals (B draws).
  Reported per parameter group: coverage, relative bias, RMSE.
* Checked parameters: μ of ADD and MKT in the 6 cells per side that are unmerged in the truth and most occupied in
  every simulated dataset (chosen at analysis from the stored all-cell estimates); seasonality at 6 bins; the ADD
  offset law at the spreads the book visits, p(δ | δ ≥ 0) for δ = 0, 1, 2 and p(−1 | δ ≥ −1) (mass deeper inside
  the spread is only identified where wider spreads occur); the planned hazard in the 8 (class, age) cells with most
  real cancels per side; the reactive hazards (meaningful in the `react` variant; in `fit` the truth is ≈ 0, at the
  boundary); replace probability / same-size share / price change; MKT walk k = 0, which is *not* identified from
  public data (the feed shows the levels consumed, which the order's size can cut short of its limit; reported, to be
  calibrated in closed loop). Hidden adds are not identified (`order_flow_models.md` §4) and not checked.

Steps:
  python -m mscl_v2.exp.m1_recovery truth SYM ERA
  python -m mscl_v2.exp.m1_recovery set SYM ERA VARIANT J        (simulates, refits and bootstraps one dataset)
  python -m mscl_v2.exp.m1_recovery analyze OUT.json SYM:ERA:VARIANT [...]
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np

from ..bench.tables import load_unit
from ..calib import m1
from .common import DATA, ROOT, load_pickle
from .m1_screen import bins_path, daystats_path, screen_days

N_SETS, N_DAYS, B = 20, 20, 200
REACT = [0.02, 0.05, 0.0, 0.05, 0.02, 0.005]
SEASON_BINS = [0, 14, 28, 42, 56, 71]


def truth_path(sym: str, era: str, variant: str) -> Path:
    return DATA / "flow" / "params" / "m1" / sym / f"truth_{era}_{variant}.json"


def checks_path(sym: str, era: str) -> Path:
    return DATA / "flow" / "params" / "m1" / sym / f"truth_{era}_checks.json"


def result_path(sym: str, era: str, variant: str, j: int) -> Path:
    return DATA / "flow" / "stats" / "recov_m1" / f"{sym}_{era}_{variant}" / f"{j:02d}.json"


def truth(sym: str, era: str) -> None:
    days = [d for d in screen_days(era) if daystats_path(sym, d).exists()]
    bins = json.loads(bins_path(sym, era).read_text())["bins"]
    ds = [load_pickle(daystats_path(sym, d)) for d in days]
    p = m1.fit(ds, bins, provenance={"purpose": "recovery truth", "era": era, "symbol": sym})
    m1.save(p, truth_path(sym, era, "fit"))
    q = json.loads(json.dumps(p))
    q["cancel"]["reactive"] = [REACT, REACT]
    q["provenance"]["purpose"] = "recovery truth, reactive hazards set to REACT"
    m1.save(q, truth_path(sym, era, "react"))
    T = sum(d.T for d in ds).sum(axis=1)
    Nc = sum(d.Nc for d in ds).reshape(2, m1.N_CLASS, m1.N_AGE, -1).sum(axis=3)  # [side, class, age]
    checks = {
        "top_cells": [int(c) for c in np.argsort(-T)[:6]],
        "top_c2": [[[int(a), int(b)] for a, b in zip(*np.unravel_index(np.argsort(-Nc[k].ravel())[:8], Nc[k].shape))] for k in range(2)],
        "days": days,
        "bins": bins,
    }
    checks_path(sym, era).write_text(json.dumps(checks) + "\n")
    print(sym, era, "truth: d1", p["provenance"]["d1"], "days", len(days), "checks", checks["top_cells"])


def vector(p: dict, ck: dict) -> dict[str, np.ndarray]:
    off = np.array(p["off_probs"])
    hp, hr = np.array(p["cancel"]["planned"]), np.array(p["cancel"]["reactive"])
    lo = p["off_lo"]
    r = p["replace"]
    dp = np.array(r["dprice_probs"])
    react = [b for b in range(m1.N_DRIFT) if b != m1.ANCHOR]
    def cond(q: np.ndarray) -> list[float]:
        ge0 = q[-lo:].sum()
        ge1 = q[-lo - 1 :].sum()
        return [q[-lo] / ge0, q[1 - lo] / ge0, q[2 - lo] / ge0, q[-1 - lo] / ge1]

    return {
        "season ADD (6 bins, both sides)": np.array(p["season"]["add"])[:, SEASON_BINS].ravel(),
        "season MKT (6 bins, both sides)": np.array(p["season"]["mkt"])[:, SEASON_BINS].ravel(),
        "ADD offset p(0,1,2 | d>=0), p(-1 | d>=-1), both sides": np.array(cond(off[0]) + cond(off[1])),
        "planned hazard (8 cells per side)": np.array([hp[k][c][a_] for k in range(2) for c, a_ in ck["top_c2"][k]]),
        "reactive hazard (5 buckets, both sides)": hr[:, react].ravel(),
        "replace probability, same-size share": np.array(r["prob"] + r["same_size"]),
        "replace price change p(-1, 0, +1)": dp[[-1 - r["dprice_lo"], -r["dprice_lo"], 1 - r["dprice_lo"]]],
        "MKT walk p(k = 0)": np.array(p["mkt_walk"][:1]),
    }


def _flow_sim() -> str:
    """$FLOWSIM, else bin/flow-sim (n65), else the local release build."""
    if os.environ.get("FLOWSIM"):
        return str(ROOT / os.environ["FLOWSIM"])
    return str(ROOT / "bin/flow-sim") if (ROOT / "bin/flow-sim").exists() else str(ROOT / "target/release/flow-sim")


def one_set(sym: str, era: str, variant: str, j: int) -> None:
    out = result_path(sym, era, variant, j)
    if out.exists():
        print("done already", out)
        return
    ck = json.loads(checks_path(sym, era).read_text())
    days, bins = ck["days"], ck["bins"]
    tp = truth_path(sym, era, variant)
    work = DATA / "flow" / "sim_recov_m1" / f"{sym}_{era}_{variant}_{j:02d}"
    work.mkdir(parents=True, exist_ok=True)
    ds = []
    vid = {"fit": 0, "react": 1}[variant]
    for k in range(N_DAYS):
        d = days[k % len(days)]
        stem = work / f"{k:02d}"
        seed = 500_000 + 100_000 * vid + 1000 * j + k
        subprocess.run(
            [_flow_sim(),
             str(DATA / "nasdaq/itch" / d), sym, "--model", "m1", "--params", str(tp), "--from", "09:45", "--to", "15:45",
             "--seed", str(seed), "--out", str(stem)],
            check=True, stdout=subprocess.DEVNULL,
        )
        ds.append(m1.day_stats(load_unit(stem, parts=("flow", "orders"), orders_alive=True), bins, f"{sym} {era} {variant} set {j} day {k}"))
        for part in ("flow", "orders", "grid"):
            Path(f"{stem}.{part}.arrow").unlink(missing_ok=True)
        print(f"set {j} day {k} ({d}) done", flush=True)
    truth_p = json.loads(tp.read_text())
    point = m1.fit(ds, bins, d1=truth_p["provenance"]["d1"], labels=m1.merge_labels(truth_p))
    boots = m1.bootstrap(ds, bins, B, seed=7000 + j, point=point)
    est = vector(point, ck)
    bs = {g: np.array([vector(b, ck)[g] for b in boots]) for g in est}
    res = {
        "estimate": {g: v.tolist() for g, v in est.items()},
        "q05": {g: np.quantile(v, 0.05, axis=0).tolist() for g, v in bs.items()},
        "q95": {g: np.quantile(v, 0.95, axis=0).tolist() for g, v in bs.items()},
        "reactive_share": point["provenance"]["diagnostics"]["reactive_share"],
        "cells": {
            t: {
                "estimate": point[f"{t}_rate"],
                "q05": np.quantile([b[f"{t}_rate"] for b in boots], 0.05, axis=0).tolist(),
                "q95": np.quantile([b[f"{t}_rate"] for b in boots], 0.95, axis=0).tolist(),
            }
            for t in ("add", "mkt")
        },
        "cell_seconds": sum(d.T for d in ds).sum(axis=1).tolist(),
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res) + "\n")
    print("set done", out)


def analyze(out: str, triples: list[str]) -> None:
    res = {}
    for t in triples:
        sym, era, variant = t.split(":")
        ck = json.loads(checks_path(sym, era).read_text())
        tv = vector(json.loads(truth_path(sym, era, variant).read_text()), ck)
        sets = [json.loads(result_path(sym, era, variant, j).read_text()) for j in range(N_SETS) if result_path(sym, era, variant, j).exists()]
        if not sets:
            continue
        tp = json.loads(truth_path(sym, era, variant).read_text())
        # μ checks: cells unmerged in the truth, ≥ 600 s in every dataset, 6 most occupied (minimum over datasets)
        sec = np.min([s["cell_seconds"] for s in sets], axis=0)
        cells_by = {}
        for typ in ("add", "mkt"):
            for k in range(2):
                lab = np.array(tp["provenance"]["diagnostics"]["merges"][f"{typ}_{k}"]["labels"])
                single = np.array([np.sum(lab == lab[c]) == 1 for c in range(len(lab))])
                ok = np.where(single & (sec >= 600))[0]
                cells_by[(typ, k)] = ok[np.argsort(-sec[ok])][:6].tolist()
        tv = dict(tv)
        est_of = {}
        for typ in ("add", "mkt"):
            g = f"mu {typ.upper()} (6 occupied unmerged cells per side)"
            tv[g] = np.concatenate([np.array(tp[f"{typ}_rate"][k])[cells_by[(typ, k)]] for k in range(2)])
            pick = lambda v: np.concatenate([np.array(v[k])[cells_by[(typ, k)]] for k in range(2)])  # noqa: E731
            est_of[g] = [(pick(s["cells"][typ]["estimate"]), pick(s["cells"][typ]["q05"]), pick(s["cells"][typ]["q95"])) for s in sets]
        groups = {}
        for g, truth_v in tv.items():
            if g in est_of:
                e = np.array([x[0] for x in est_of[g]])
                lo = np.array([x[1] for x in est_of[g]])
                hi = np.array([x[2] for x in est_of[g]])
            else:
                e = np.array([s["estimate"][g] for s in sets])
                lo = np.array([s["q05"][g] for s in sets])
                hi = np.array([s["q95"][g] for s in sets])
            if not len(e):
                continue
            cover = (lo <= truth_v) & (truth_v <= hi)
            with np.errstate(divide="ignore", invalid="ignore"):
                rel = (e - truth_v) / np.where(truth_v != 0, truth_v, np.nan)
            se = e.std(axis=0, ddof=1) / np.sqrt(len(e))
            z = (e.mean(axis=0) - truth_v) / np.where(se > 0, se, np.nan)
            cov = float(cover.mean())
            groups[g] = {
                "n_sets": int(len(e)),
                "n_params": int(len(truth_v)),
                "coverage_90": cov,
                "coverage_by_param": cover.mean(axis=0).round(3).tolist(),
                "mean_rel_bias": float(np.nanmean(rel.mean(axis=0))) if np.isfinite(rel).any() else None,
                "max_abs_rel_bias": float(np.nanmax(np.abs(rel.mean(axis=0)))) if np.isfinite(rel).any() else None,
                "rel_rmse": float(np.sqrt(np.nanmean(rel**2))) if np.isfinite(rel).any() else None,
                "max_abs_z_bias": float(np.nanmax(np.abs(z))) if np.isfinite(z).any() else None,
                "gate_coverage_ge_0.8": cov >= 0.8,
            }
            gr = groups[g]
            print(f"{t:18s} {g:48s} cov {cov:.3f}  bias {gr['mean_rel_bias'] if gr['mean_rel_bias'] is None else round(gr['mean_rel_bias'], 4)}"
                  f"  max|z| {gr['max_abs_z_bias'] if gr['max_abs_z_bias'] is None else round(gr['max_abs_z_bias'], 1)}")
        res[t] = {"groups": groups, "n_sets": len(sets), "days_per_set": N_DAYS, "bootstrap_draws": B,
                  "mu_cells": {f"{a}_{b}": c for (a, b), c in cells_by.items()},
                  "reactive_share_fitted": np.mean([s["reactive_share"] for s in sets], axis=0).tolist() if sets else None,
                  "truth": str(truth_path(sym, era, variant).relative_to(DATA.parent))}
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_text(json.dumps(res, indent=1, default=float) + "\n")


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("truth")
    a.add_argument("sym")
    a.add_argument("era")
    a = sub.add_parser("set")
    a.add_argument("sym")
    a.add_argument("era")
    a.add_argument("variant", choices=["fit", "react"])
    a.add_argument("j", type=int)
    a = sub.add_parser("analyze")
    a.add_argument("out")
    a.add_argument("triples", nargs="+")
    x = ap.parse_args(argv)
    if x.cmd == "truth":
        truth(x.sym, x.era)
    elif x.cmd == "set":
        one_set(x.sym, x.era, x.variant, x.j)
    else:
        analyze(x.out, x.triples)


if __name__ == "__main__":
    sys.exit(main())
