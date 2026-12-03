"""Development screen of M1 (baseline B-QR) against real-to-real bands, with M0 rerun beside it (Stage 7 increment 2).

Design (as `m0_screen.py`; development data, `experimental_protocol.md` EXP-2 / EXP-3 in miniature):
* units: (stock, day) windows 09:45–15:45; real statistics from the re-extracted flow tables (with the population
  and drift columns of increment 2);
* both models are fitted leave-one-day-out within the day's era; M0's fits are those of increment 1 (same code, same
  files), M1's come from `calib/m1.py`; the queue-bin edges of M1 come from all days of the stock's era (a design
  choice of the bins, like the metric edges; no parameter value comes from the evaluated day);
* each day is simulated from its real 09:45 book until 15:45 with `SEEDS`, merged; M0 and M1 use the same seeds;
* the early-close day 2025-11-28 is excluded (`common.HALF_DAYS`; its window holds three hours of post-close trading);
* metrics, bands and the pass rule: `bench/metrics.py` (now with M-OF-01s), `bench/r2r.py`; the stock edges of the
  metrics are increment 1's (`stats/edges/`);
* held-out likelihood M1 vs M0 per component (`calib/m1.heldout_ll`): per stock-era, the per-event difference of each
  left-out day; mean over days and a day-bootstrap 95 % interval.

Steps (n65 or local):
  python -m mscl_v2.exp.m1_screen prep SYM                       queue edges, M1 day stats, LOO fits, held-out LL,
                                                                 real statistics
  python -m mscl_v2.exp.m1_screen sim-stats MODEL SYM DATE SEED STEM
  python -m mscl_v2.exp.m1_screen report OUT.json [SYM ...]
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
from ..calib import m1
from .common import DATA, DEV, ERAS, HALF_DAYS, era_of, load_pickle, real_stem, save_pickle
from .m0_screen import SEEDS, edges_path
from .m0_screen import params_path as m0_params_path

MODELS = ("m0", "m1")
B_LL = 2000


def m1_params_path(sym: str, date: str) -> Path:
    return DATA / "flow" / "params" / "m1" / sym / f"loo_{date}.json"


def params_path(model: str, sym: str, date: str) -> Path:
    return m0_params_path(sym, date) if model == "m0" else m1_params_path(sym, date)


def bins_path(sym: str, era: str) -> Path:
    return DATA / "flow" / "stats" / "m1_bins" / f"{sym}_{era}.json"


def screen_days(era: str) -> list[str]:
    return [d for d in ERAS[era] if d not in HALF_DAYS]


def daystats_path(sym: str, date: str) -> Path:
    return DATA / "flow" / "stats" / "m1day" / sym / f"{date}.pkl"


def ll_path(sym: str, date: str) -> Path:
    return DATA / "flow" / "stats" / "m1ll" / sym / f"{date}.json"


def real_stats_path(sym: str, date: str) -> Path:
    return DATA / "flow" / "stats" / "real2" / sym / f"{date}.pkl"


def sim_stats_path(model: str, sym: str, date: str, seed: int) -> Path:
    return DATA / "flow" / "stats" / f"sim2_{model}" / sym / f"{date}_s{seed}.pkl"


def days_with_tables(sym: str, era: str) -> list[str]:
    return [d for d in screen_days(era) if Path(f"{real_stem(sym, d)}.flow.json").exists()]


def prep(sym: str) -> None:
    for era in ERAS:
        days = days_with_tables(sym, era)
        if len(days) < 3:
            print(f"{sym} era {era}: {len(days)} days, skipped", flush=True)
            continue
        e = json.loads(edges_path(sym, era).read_text())
        # pass 1: queue and spread occupation (three columns per day), pass 2: day statistics one day at a time
        oq, osp = [], []
        for d in days:
            u = load_unit(real_stem(sym, d), parts=("flow",), flow_cols=["qb", "qa"])
            oq.append(m1.queue_occupation(u))
            osp.append(m1.spread_occupation(u))
        bins = m1.bins_from(oq, osp)
        bins_path(sym, era).parent.mkdir(parents=True, exist_ok=True)
        bins_path(sym, era).write_text(json.dumps({"symbol": sym, "era": era, "days": days, "bins": bins}) + "\n")
        print(f"{sym} era {era}: bins {bins}", flush=True)
        ds = {}
        for d in days:
            t = time.time()
            u = load_unit(real_stem(sym, d), parts=("flow", "orders"), orders_alive=True)
            ds[d] = m1.day_stats(u, bins, f"{sym} {d}")
            del u
            save_pickle(ds[d], daystats_path(sym, d))
            print(f"{sym} {d}: M1 day stats {time.time() - t:.1f}s", flush=True)
        # leave-one-day-out fits and held-out likelihood
        for d in days:
            train = [ds[x] for x in days if x != d]
            p = m1.fit(train, bins, provenance={"left_out": d, "era": era, "symbol": sym})
            m1.save(p, m1_params_path(sym, d))
            sm = m1.fit_smoothed(train, p["provenance"]["d1"])
            ll = m1.heldout_ll(sm, ds[d])
            ll_path(sym, d).parent.mkdir(parents=True, exist_ok=True)
            ll_path(sym, d).write_text(json.dumps(ll, default=float) + "\n")
            print(f"{sym} {d}: LOO fit, held-out LL " + ", ".join(
                f"{k} {(v['m1'] - v['m0']) / max(v['n'], 1):+.3f}" for k, v in ll.items() if isinstance(v, dict)), flush=True)
        # real statistics (all metrics incl. M-OF-01s)
        for d in days:
            t = time.time()
            F = M.unit_stats(load_unit(real_stem(sym, d)), e)
            save_pickle(F, real_stats_path(sym, d))
            print(f"{sym} {d}: real stats {time.time() - t:.1f}s", flush=True)


def sim_stats(model: str, sym: str, date: str, seed: int, stem: str) -> None:
    e = json.loads(edges_path(sym, era_of(date)).read_text())
    u = load_unit(stem)
    F = M.unit_stats(u, e)
    F["summary"] = {k: u.summary.get(k) for k in ("model_stats", "counts", "seconds", "clean")}
    if model == "m1":
        bins = json.loads(bins_path(sym, era_of(date)).read_text())["bins"]
        s = m1.day_stats(load_unit(stem, parts=("flow", "orders"), orders_alive=True), bins, f"sim {sym} {date} s{seed}")
        F["m1_closed_loop"] = closed_loop(s, json.loads(m1_params_path(sym, date).read_text()))
    save_pickle(F, sim_stats_path(model, sym, date, seed))


def _occ(T: np.ndarray) -> dict:
    t = T.sum(axis=1).reshape(-1, m1.Q_BINS, m1.Q_BINS)
    t = t / max(t.sum(), 1e-12)
    return {"spread": t.sum(axis=(1, 2)).tolist(), "qb": t.sum(axis=(0, 2)).tolist(), "qa": t.sum(axis=(0, 1)).tolist()}


def closed_loop(s: m1.DayStatsM1, p: dict) -> dict:
    """What M1 generated and in which states, from the simulated tables (S2-type diagnostics)."""
    out = {"occupation": _occ(s.T), "counts": {}, "expected": {}}
    for key, rk, sk in (("N_add", "add_rate", "add"), ("N_mkt", "mkt_rate", "mkt")):
        out["counts"][key] = getattr(s, key).sum(axis=(1, 2)).tolist()
        out["expected"][key] = [
            float((np.array(p[rk][k])[:, None] * np.array(p["season"][sk][k])[None, :] * s.T).sum()) for k in range(2)
        ]
    out["counts"]["cancels"] = s.Nc.sum(axis=(1, 2, 3)).tolist()
    out["expected"]["cancels"] = [
        float((np.array(p["cancel"]["planned"][k]) * s.EP[k]).sum() + (np.array(p["cancel"]["reactive"][k]) * s.ER[k]).sum())
        for k in range(2)
    ]
    out["hidden"] = {k: v for k, v in s.hid.items() if not isinstance(v, list)}
    return out


def _real_counts(ds: m1.DayStatsM1) -> dict:
    return {
        "occupation": _occ(ds.T),
        "N_add": ds.N_add.sum(axis=(1, 2)).tolist(),
        "N_mkt": ds.N_mkt.sum(axis=(1, 2)).tolist(),
        "cancels": ds.Nc.sum(axis=(1, 2, 3)).tolist(),
        "hidden": {k: v for k, v in ds.hid.items() if not isinstance(v, list)},
        "dropped": ds.dropped,
        "repl": ds.repl.tolist(),
    }


def ll_summary(sym: str, days: list[str], seed: int = 7) -> dict:
    """Per component: mean over days of the per-event difference (M1 − M0), day-bootstrap 95 % interval, and the
    pooled difference per event; `all` sums the four components per day (per event of all four)."""
    rows = {d: json.loads(ll_path(sym, d).read_text()) for d in days if ll_path(sym, d).exists()}
    if not rows:
        return {}
    comps = ["mkt", "add_time", "add_place", "cancel"]
    out = {}
    rng = np.random.default_rng(seed)
    for c in comps + ["all"]:
        if c == "all":
            dd = np.array([sum(r[k]["m1"] - r[k]["m0"] for k in comps) / max(sum(r[k]["n"] for k in comps), 1) for r in rows.values()])
            tot = sum(sum(r[k]["m1"] - r[k]["m0"] for k in comps) for r in rows.values())
            n = sum(sum(r[k]["n"] for k in comps) for r in rows.values())
        else:
            dd = np.array([(r[c]["m1"] - r[c]["m0"]) / max(r[c]["n"], 1) for r in rows.values()])
            tot = sum(r[c]["m1"] - r[c]["m0"] for r in rows.values())
            n = sum(r[c]["n"] for r in rows.values())
        bs = np.array([dd[rng.integers(0, len(dd), len(dd))].mean() for _ in range(B_LL)])
        out[c] = {
            "mean_per_event": float(dd.mean()),
            "ci95": [float(np.quantile(bs, 0.025)), float(np.quantile(bs, 0.975))],
            "pooled_per_event": float(tot / max(n, 1)),
            "days_m1_better": int((dd > 0).sum()),
            "days": int(len(dd)),
            "events": float(n),
        }
    return out


def report(out: str, syms: list[str]) -> None:
    rows = {}
    for sym in syms:
        for era in ERAS:
            days = [d for d in screen_days(era) if real_stats_path(sym, d).exists()]
            if len(days) < 3:
                continue
            real = {d: load_pickle(real_stats_path(sym, d)) for d in days}
            bnd = r2r.bands(real)
            row = {"symbol": sym, "era": era, "days": days, "seeds": SEEDS,
                   "bands": {k: {kk: vv for kk, vv in v.items() if kk != "distances"} for k, v in bnd.items()}}
            for model in MODELS:
                sim, cl = {}, {}
                for d in days:
                    fs = [load_pickle(sim_stats_path(model, sym, d, s)) for s in SEEDS if sim_stats_path(model, sym, d, s).exists()]
                    if not fs:
                        continue
                    cl[d] = [f.pop("m1_closed_loop", None) for f in fs]
                    for f in fs:
                        f.pop("summary", None)
                    sim[d] = M.merge(fs)
                ev = r2r.evaluate(real, sim, bnd)
                row[model] = {
                    "sim_days": sorted(sim),
                    "evaluation": ev,
                    "fleeting_share_sim": np.mean([sim[d]["fleeting"] for d in sim], axis=0).tolist() if sim else None,
                    "diagnostics": _diag(real, sim),
                }
                if model == "m1":
                    row[model]["closed_loop"] = {d: v[0] for d, v in cl.items() if v and v[0]}
                print(f"{sym} era {era} {model}: {len(sim)} simulated days", flush=True)
                for mid, r in ev.items():
                    if r.get("status") == "insufficient":
                        print(f"   {mid:8s} insufficient")
                    else:
                        print(f"   {mid:8s} {r['tier']:3s} pass {r['passes']}/{r['n']}  p={r['p_value']:.3g}  "
                              f"rho_med={r['rho_median']:.2f}  {r['status']}")
            row["fleeting_share_real"] = np.mean([real[d]["fleeting"] for d in days], axis=0).tolist()
            row["real_counts"] = {d: _real_counts(load_pickle(daystats_path(sym, d))) for d in days if daystats_path(sym, d).exists()}
            row["heldout_ll"] = ll_summary(sym, days)
            p = [json.loads(m1_params_path(sym, d).read_text())["provenance"]["diagnostics"] for d in days if m1_params_path(sym, d).exists()]
            row["fit_diagnostics"] = {
                "reactive_share": np.mean([x["reactive_share"] for x in p], axis=0).tolist() if p else None,
                "hidden": p[0]["hidden"] if p else None,
                "merge_groups": p[0]["merges"] and {k: v["groups"] for k, v in p[0]["merges"].items()},
            }
            rows[f"{sym}/{era}"] = row
            print(f"{sym} era {era}: held-out LL (M1 − M0 per event): " + ", ".join(
                f"{c} {v['mean_per_event']:+.3f} [{v['ci95'][0]:+.3f}, {v['ci95'][1]:+.3f}]" for c, v in row["heldout_ll"].items()), flush=True)
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_text(json.dumps(rows, indent=1, default=float) + "\n")


def _pooled(stats: list[dict], key: str) -> list:
    a = np.sum([s[key] for s in stats], axis=0)
    a = a.sum(axis=0) if a.ndim > 1 else a
    return (a / max(a.sum(), 1)).round(4).tolist()


def _diag(real: dict, sim: dict) -> dict:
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
        "add_offset_share_spread1_d-1_0_1_2": {
            k: (lambda a: (a / max(a.sum(), 1))[[-1 - M.OFF_LO, -M.OFF_LO, 1 - M.OFF_LO, 2 - M.OFF_LO]].round(4).tolist())(
                np.sum([x["of05"][0] for x in st], axis=0)) for k, st in (("real", r), ("sim", s))
        },
    }


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("prep")
    a.add_argument("sym")
    a = sub.add_parser("sim-stats")
    a.add_argument("model", choices=MODELS)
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
        sim_stats(x.model, x.sym, x.date, x.seed, x.stem)
    else:
        report(x.out, x.syms)


if __name__ == "__main__":
    sys.exit(main())
