"""Development screen of M0 (baseline B-POI) against real-to-real bands (Stage 7 increment 1).

Design (development data, `experimental_protocol.md` EXP-2 / EXP-3 in miniature):
* units: (stock, day) windows 09:45–15:45 (D-D); real statistics from `flow-extract` tables;
* M0 is fitted leave-one-day-out within the day's era (the evaluated day never enters its own fit);
* each day is simulated from its real 09:45 book (warm start) with M0 until 15:45, `SEEDS` seeds, merged;
* metrics, bands and the pass rule: `bench/metrics.py`, `bench/r2r.py`.

Steps (n65 or local):
  python -m mscl_v2.exp.m0_screen prep SYM               edges per era, leave-one-out fits, real statistics
  python -m mscl_v2.exp.m0_screen sim-stats SYM DATE SEED STEM
  python -m mscl_v2.exp.m0_screen report OUT.json [SYM ...]
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

from ..bench import metrics as M
from ..bench import r2r
from ..bench.tables import load_unit
from ..calib import m0
from .common import DATA, DEV, ERAS, EXCLUDED, era_of, load_pickle, real_stem, save_pickle

SEEDS = [1, 2]
EDGE_COLS = ["kind", "side", "off", "level", "qa", "qb"]
M0_COLS = ["kind", "side", "dopp", "qty"]


def edges_path(sym: str, era: str) -> Path:
    return DATA / "flow" / "stats" / "edges" / f"{sym}_{era}.json"


def params_path(sym: str, date: str) -> Path:
    return DATA / "flow" / "params" / "m0" / sym / f"loo_{date}.json"


def real_stats_path(sym: str, date: str) -> Path:
    return DATA / "flow" / "stats" / "real" / sym / f"{date}.pkl"


def sim_stats_path(sym: str, date: str, seed: int) -> Path:
    return DATA / "flow" / "stats" / "sim_m0" / sym / f"{date}_s{seed}.pkl"


def days_with_tables(sym: str, era: str) -> list[str]:
    if (sym, era) in EXCLUDED:
        return []
    return [d for d in ERAS[era] if Path(f"{real_stem(sym, d)}.flow.json").exists()]


def prep(sym: str) -> None:
    for era in ERAS:
        days = days_with_tables(sym, era)
        if len(days) < 3:
            print(f"{sym} era {era}: {len(days)} days, skipped", flush=True)
            continue
        # 1. stock edges from the era's pooled real units
        units = [load_unit(real_stem(sym, d), parts=("flow",), flow_cols=EDGE_COLS) for d in days]
        e = M.stock_edges(units)
        edges_path(sym, era).parent.mkdir(parents=True, exist_ok=True)
        edges_path(sym, era).write_text(json.dumps({"symbol": sym, "era": era, "days": days, **e}, indent=1) + "\n")
        del units
        # 2. leave-one-day-out M0 fits
        ds = {d: m0.day_stats(load_unit(real_stem(sym, d), parts=("flow",), flow_cols=M0_COLS), f"{sym} {d}") for d in days}
        dmax = m0.choose_d(list(ds.values()))
        for d in days:
            p = m0.fit([ds[x] for x in days if x != d], d=dmax, provenance={"left_out": d, "era": era, "symbol": sym})
            m0.save(p, params_path(sym, d))
        # 3. real statistics
        for d in days:
            t = time.time()
            F = M.unit_stats(load_unit(real_stem(sym, d)), e)
            save_pickle(F, real_stats_path(sym, d))
            print(f"{sym} {d} era {era}: real stats {time.time() - t:.1f}s", flush=True)


def sim_stats(sym: str, date: str, seed: int, stem: str) -> None:
    e = json.loads(edges_path(sym, era_of(date)).read_text())
    u = load_unit(stem)
    F = M.unit_stats(u, e)
    F["summary"] = {k: u.summary.get(k) for k in ("model_stats", "counts", "seconds", "clean")}
    save_pickle(F, sim_stats_path(sym, date, seed))


def _strip(res: dict) -> dict:
    return {k: v for k, v in res.items()}


def _pooled(stats: list[dict], key: str) -> list:
    a = np.sum([s[key] for s in stats], axis=0)
    a = a.sum(axis=0) if a.ndim > 1 else a
    return (a / max(a.sum(), 1)).round(4).tolist()


def _diagnostics(real: dict, sim: dict) -> dict:
    """Direction of the differences: pooled distributions over the days (real vs simulated)."""
    r, s = list(real.values()), list(sim.values())
    if not s:
        return {}
    med = lambda st: float(np.median([x["of03"][500] for x in st]))  # noqa: E731
    return {
        "sweep_levels_share_0_1_2_3_4plus": {"real": _pooled(r, "of11"), "sim": _pooled(s, "of11")},
        "cancel_u_profile_at_best_10_bins": {"real": _pooled(r, "of07"), "sim": _pooled(s, "of07")},
        "median_log10_interarrival_s": {"real": med(r), "sim": med(s)},
        "km_survival_at_1ms_1s_60s": {
            k: [float(np.mean([x["of06"][np.searchsorted(M.AGE_GRID, h)] for x in st])) for h in (1e-3, 1.0, 60.0)]
            for k, st in (("real", r), ("sim", s))
        },
    }


def report(out: str, syms: list[str]) -> None:
    rows = {}
    for sym in syms:
        for era in ERAS:
            days = [d for d in ERAS[era] if real_stats_path(sym, d).exists()]
            if len(days) < 3:
                continue
            real = {d: load_pickle(real_stats_path(sym, d)) for d in days}
            sim = {}
            for d in days:
                fs = [load_pickle(sim_stats_path(sym, d, s)) for s in SEEDS if sim_stats_path(sym, d, s).exists()]
                if fs:
                    for f in fs:
                        f.pop("summary", None)
                    sim[d] = M.merge(fs)
            bnd = r2r.bands(real)
            ev = r2r.evaluate(real, sim, bnd)
            fleeting_real = np.mean([real[d]["fleeting"] for d in days], axis=0).tolist()
            fleeting_sim = np.mean([sim[d]["fleeting"] for d in sim], axis=0).tolist() if sim else None
            diag = _diagnostics(real, sim)
            rows[f"{sym}/{era}"] = {
                "symbol": sym,
                "era": era,
                "days": days,
                "sim_days": sorted(sim),
                "seeds": SEEDS,
                "bands": {k: {kk: vv for kk, vv in v.items() if kk != "distances"} for k, v in bnd.items()},
                "evaluation": ev,
                "fleeting_share_real": fleeting_real,
                "fleeting_share_sim": fleeting_sim,
                "diagnostics": diag,
            }
            print(f"{sym} era {era}: {len(days)} real days, {len(sim)} simulated", flush=True)
            for mid, r in ev.items():
                if r.get("status") == "insufficient":
                    print(f"   {mid:8s} insufficient")
                else:
                    print(f"   {mid:8s} {r['tier']:3s} pass {r['passes']}/{r['n']}  p={r['p_value']:.3g}  rho_med={r['rho_median']:.2f}  {r['status']}")
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_text(json.dumps(rows, indent=1, default=float) + "\n")


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("prep")
    a.add_argument("sym")
    a = sub.add_parser("sim-stats")
    a.add_argument("sym")
    a.add_argument("date")
    a.add_argument("seed", type=int)
    a.add_argument("stem")
    a = sub.add_parser("report")
    a.add_argument("out")
    a.add_argument("syms", nargs="*", default=DEV)
    x = ap.parse_args(argv)
    if x.cmd == "prep":
        prep(x.sym)
    elif x.cmd == "sim-stats":
        sim_stats(x.sym, x.date, x.seed, x.stem)
    else:
        report(x.out, x.syms)


if __name__ == "__main__":
    sys.exit(main())
