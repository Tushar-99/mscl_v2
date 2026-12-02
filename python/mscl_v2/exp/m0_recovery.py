"""Synthetic recovery of the M0 calibration chain through the engine (EXP-2a in miniature for the baseline,
`calibration_methodology.md` §10).

* Truth ψ: M0 fitted on all days of one era for one stock (`truth`).
* Dataset j (j = 0 … 19): 40 synthetic days. Day k starts from the real 09:45 book of era day k mod n and runs M0(ψ)
  until 15:45 with its own seed; the flow observer records it, exactly as for real days.
* Each dataset is refitted with the same estimator as real data; 90 % day-block bootstrap intervals (B = 200).
* Reported per parameter group: relative bias, RMSE, and coverage of the 90 % intervals (gate: ≥ 0.8).

Steps:
  python -m mscl_v2.exp.m0_recovery truth SYM ERA
  python -m mscl_v2.exp.m0_recovery day-stats SYM ERA J K STEM
  python -m mscl_v2.exp.m0_recovery analyze OUT.json SYM:ERA [SYM:ERA ...]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

from ..bench.tables import load_unit
from ..calib import m0
from .common import DATA, ERAS, load_pickle, real_stem, save_pickle
from .m0_screen import M0_COLS

N_SETS, N_DAYS, B, NEAR = 20, 40, 200, 5


def truth_path(sym: str, era: str) -> Path:
    return DATA / "flow" / "params" / "m0" / sym / f"truth_{era}.json"


def stats_path(sym: str, era: str, j: int, k: int) -> Path:
    return DATA / "flow" / "stats" / "recov" / f"{sym}_{era}" / f"{j:02d}_{k:02d}.pkl"


def truth(sym: str, era: str) -> None:
    days = [d for d in ERAS[era] if Path(f"{real_stem(sym, d)}.flow.json").exists()]
    ds = [m0.day_stats(load_unit(real_stem(sym, d), parts=("flow",), flow_cols=M0_COLS), f"{sym} {d}") for d in days]
    p = m0.fit(ds, provenance={"purpose": "recovery truth", "era": era, "symbol": sym})
    m0.save(p, truth_path(sym, era))
    print(sym, era, "D =", p["provenance"]["max_dist"], "days", len(days))


def day_stats(sym: str, era: str, j: int, k: int, stem: str) -> None:
    u = load_unit(stem, parts=("flow",), flow_cols=M0_COLS)
    s = m0.day_stats(u, f"{sym} {era} set {j} day {k}")
    save_pickle(s, stats_path(sym, era, j, k))


def vector(p: dict) -> dict[str, np.ndarray]:
    """The checked parameters, by group."""
    a, c = np.array(p["add_rate"]), np.array(p["cancel_rate"])
    mean = lambda pmf: float(np.dot(pmf["values"], pmf["probs"]))  # noqa: E731
    return {
        "add_rate (i = 1…5, both sides)": a[:, 1 : NEAR + 1].ravel(),
        "cancel_rate (i = 1…5, both sides)": c[:, 1 : NEAR + 1].ravel(),
        "mkt_rate (both sides)": np.array(p["mkt_rate"]),
        "mean add size": np.array([mean(p["add_size"])]),
        "mean mkt size": np.array([mean(p["mkt_size"])]),
    }


def analyze(out: str, pairs: list[str]) -> None:
    res = {}
    for pair in pairs:
        sym, era = pair.split(":")
        tp = json.loads(truth_path(sym, era).read_text())
        d = tp["provenance"]["max_dist"]
        tv = vector(tp)
        est = {g: [] for g in tv}
        cover = {g: [] for g in tv}
        for j in range(N_SETS):
            files = [stats_path(sym, era, j, k) for k in range(N_DAYS)]
            if not all(f.exists() for f in files):
                print(f"{sym} {era} set {j}: incomplete, skipped")
                continue
            days = [load_pickle(f) for f in files]
            fit = vector(m0.fit(days, d=d))
            boots = [vector(b) for b in m0.bootstrap(days, B, seed=1000 + j, d=d)]
            for g in tv:
                bs = np.array([b[g] for b in boots])
                lo, hi = np.quantile(bs, 0.05, axis=0), np.quantile(bs, 0.95, axis=0)
                est[g].append(fit[g])
                cover[g].append((lo <= tv[g]) & (tv[g] <= hi))
        groups = {}
        for g in tv:
            e = np.array(est[g])
            if not len(e):
                continue
            rel = (e - tv[g]) / np.where(tv[g] != 0, tv[g], np.nan)
            se = e.std(axis=0, ddof=1) / np.sqrt(len(e))
            z = (e.mean(axis=0) - tv[g]) / np.where(se > 0, se, np.nan)
            cov = float(np.mean(cover[g]))
            groups[g] = {
                "n_sets": int(len(e)),
                "n_params": int(len(tv[g])),
                "coverage_90": cov,
                "mean_rel_bias": float(np.nanmean(rel.mean(axis=0))),
                "max_abs_rel_bias": float(np.nanmax(np.abs(rel.mean(axis=0)))),
                "rel_rmse": float(np.sqrt(np.nanmean(rel**2))),
                "max_abs_z_bias": float(np.nanmax(np.abs(z))),
                "gate_coverage_ge_0.8": cov >= 0.8,
            }
            print(f"{sym} {era} {g:36s} cov {cov:.3f}  bias {groups[g]['mean_rel_bias']:+.4f}  "
                  f"max|z| {groups[g]['max_abs_z_bias']:.1f}  rmse {groups[g]['rel_rmse']:.4f}")
        res[pair] = {"truth": str(truth_path(sym, era).relative_to(DATA.parent)), "max_dist": d, "groups": groups,
                     "bootstrap_draws": B, "days_per_set": N_DAYS}
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_text(json.dumps(res, indent=1, default=float) + "\n")


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("truth")
    a.add_argument("sym")
    a.add_argument("era")
    a = sub.add_parser("day-stats")
    for n in ("sym", "era"):
        a.add_argument(n)
    a.add_argument("j", type=int)
    a.add_argument("k", type=int)
    a.add_argument("stem")
    a = sub.add_parser("analyze")
    a.add_argument("out")
    a.add_argument("pairs", nargs="+")
    x = ap.parse_args(argv)
    if x.cmd == "truth":
        truth(x.sym, x.era)
    elif x.cmd == "day-stats":
        day_stats(x.sym, x.era, x.j, x.k, x.stem)
    else:
        analyze(x.out, x.pairs)


if __name__ == "__main__":
    sys.exit(main())
