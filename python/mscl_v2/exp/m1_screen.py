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
from ..calib import hawkes, m1
from .common import DATA, DEV, ERAS, EXCLUDED, HALF_DAYS, era_of, load_pickle, real_stem, save_pickle
from .m0_screen import SEEDS, edges_path
from .m0_screen import params_path as m0_params_path

MODELS = ("m0", "m1", "m2", "m3", "m2q", "m3q", "m2qd", "m3qd", "m3qr", "m3qdr", "abm_m3qdr", "abm_la", "abm_lab", "abm_labc",
          "abm_labcd", "abm_m3qdr_m3qdrx_wide", "abm_labc_m3qdrx_wide",
          # Stage 8 increment 8, Experiment 15: the selected configurations with the M7 market-order sizes
          "abm_m3qdr_m3qdrxt_wide", "abm_labc_m3qdrxt_wide", "abm_m3qdr_m3qdrt", "abm_labc_m3qdrt")
B_LL = 2000


def m1_params_path(sym: str, date: str) -> Path:
    return DATA / "flow" / "params" / "m1" / sym / f"loo_{date}.json"


def params_path(model: str, sym: str, date: str) -> Path:
    if model == "m0":
        return m0_params_path(sym, date)
    return DATA / "flow" / "params" / model / sym / f"loo_{date}.json"


def ll23_path(sym: str, date: str) -> Path:
    return DATA / "flow" / "stats" / "m23ll" / sym / f"{date}.json"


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
    if (sym, era) in EXCLUDED:
        return []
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
    if model != "m0":
        bins = json.loads(bins_path(sym, era_of(date)).read_text())["bins"]
        s = m1.day_stats(load_unit(stem, parts=("flow", "orders"), orders_alive=True), bins, f"sim {sym} {date} s{seed}")
        F["m1_closed_loop"] = closed_loop(s, json.loads(params_path(model, sym, date).read_text()))
    save_pickle(F, sim_stats_path(model, sym, date, seed))


def _occ(T: np.ndarray, nq: int) -> dict:
    t = T.sum(axis=1).reshape(-1, nq, nq)
    t = t / max(t.sum(), 1e-12)
    return {"spread": t.sum(axis=(1, 2)).tolist(), "qb": t.sum(axis=(0, 2)).tolist(), "qa": t.sum(axis=(0, 1)).tolist()}


def closed_loop(s: m1.DayStatsM1, p: dict) -> dict:
    """What M1 generated and in which states, from the simulated tables (S2-type diagnostics)."""
    out = {"occupation": _occ(s.T, len(p["queue_edges"]) + 1), "counts": {}, "expected": {}}
    for key, rk, sk in (("N_add", "add_rate", "add"), ("N_mkt", "mkt_rate", "mkt")):
        out["counts"][key] = getattr(s, key).sum(axis=(1, 2)).tolist()
        out["expected"][key] = [
            float((np.array(p[rk][k])[:, None] * np.array(p["season"][sk][k])[None, :] * s.T).sum()) for k in range(2)
        ]
    out["counts"]["cancels"] = s.Nc.reshape(2, -1).sum(axis=1).tolist()
    if "best" not in p["cancel"] and "hawkes" not in p:
        out["expected"]["cancels"] = [
            float((np.array(p["cancel"]["planned"][k]) * s.EP[k]).sum() + (np.array(p["cancel"]["reactive"][k]) * s.ER[k]).sum())
            for k in range(2)
        ]
    if "hawkes" in p:
        out["expected"].pop("N_add", None)
        out["expected"].pop("N_mkt", None)
    out["hidden"] = {k: v for k, v in s.hid.items() if not isinstance(v, list)}
    return out


def _real_counts(ds: m1.DayStatsM1) -> dict:
    return {
        "occupation": _occ(ds.T, m1.n_q(ds.bins) if ds.bins else m1.Q_BINS),
        "N_add": ds.N_add.sum(axis=(1, 2)).tolist(),
        "N_mkt": ds.N_mkt.sum(axis=(1, 2)).tolist(),
        "cancels": ds.Nc.reshape(2, -1).sum(axis=1).tolist(),
        "hidden": {k: v for k, v in ds.hid.items() if not isinstance(v, list)},
        "dropped": ds.dropped,
        "repl": ds.repl.tolist(),
    }


def _summ(dd: np.ndarray, tot: float, n: float, rng) -> dict:
    bs = np.array([dd[rng.integers(0, len(dd), len(dd))].mean() for _ in range(B_LL)])
    return {"mean_per_event": float(dd.mean()), "ci95": [float(np.quantile(bs, 0.025)), float(np.quantile(bs, 0.975))],
            "pooled_per_event": float(tot / max(n, 1)), "days_better": int((dd > 0).sum()), "days": int(len(dd)), "events": float(n)}


def ll_summary(sym: str, days: list[str], seed: int = 7) -> dict:
    """Held-out log-likelihood ladder, per component: mean over days of the per-event difference between two models,
    day-bootstrap 95 % interval, pooled difference per event.
    * M1 − M0 (increment 2): MKT times, ADD times, ADD placement, cancellations, and all four;
    * M2 − M1: cancellations (the stratified at-best hazard; M2 changes nothing else);
    * M3 − M2: ADD and MKT arrival times (the excitation; no pseudo-counts in either);
    * M2q − M2: cancellations (the own L1 size covariate at the best);
    * M2qd − M2q: cancellations (the distance covariate behind the best)."""
    rows = {d: json.loads(ll_path(sym, d).read_text()) for d in days if ll_path(sym, d).exists()}
    out: dict = {}
    rng = np.random.default_rng(seed)
    comps = ["mkt", "add_time", "add_place", "cancel"]
    if rows:
        out["m1_vs_m0"] = {}
        for c in comps + ["all"]:
            if c == "all":
                dd = np.array([sum(r[k]["m1"] - r[k]["m0"] for k in comps) / max(sum(r[k]["n"] for k in comps), 1) for r in rows.values()])
                tot = sum(sum(r[k]["m1"] - r[k]["m0"] for k in comps) for r in rows.values())
                n = sum(sum(r[k]["n"] for k in comps) for r in rows.values())
            else:
                dd = np.array([(r[c]["m1"] - r[c]["m0"]) / max(r[c]["n"], 1) for r in rows.values()])
                tot = sum(r[c]["m1"] - r[c]["m0"] for r in rows.values())
                n = sum(r[c]["n"] for r in rows.values())
            out["m1_vs_m0"][c] = _summ(dd, tot, n, rng)
    rows23 = {d: json.loads(ll23_path(sym, d).read_text()) for d in days if ll23_path(sym, d).exists()}
    if rows23:
        out["m2_vs_m1"] = {}
        for c in ("cancel", "add_place"):
            dd = np.array([(r[c]["m2"] - r[c]["m1"]) / max(r[c]["n"], 1) for r in rows23.values()])
            out["m2_vs_m1"][c] = _summ(dd, sum(r[c]["m2"] - r[c]["m1"] for r in rows23.values()), sum(r[c]["n"] for r in rows23.values()), rng)
        dd = np.array([(r["arrival"]["m3"] - r["arrival"]["m2"]) / max(r["arrival"]["n"], 1) for r in rows23.values()])
        out["m3_vs_m2"] = {"arrival": _summ(dd, sum(r["arrival"]["m3"] - r["arrival"]["m2"] for r in rows23.values()),
                                            sum(r["arrival"]["n"] for r in rows23.values()), rng)}
        rq = [r for r in rows23.values() if "m2q" in r["cancel"]]
        if rq:
            dd = np.array([(r["cancel"]["m2q"] - r["cancel"]["m2"]) / max(r["cancel"]["n"], 1) for r in rq])
            out["m2q_vs_m2"] = {"cancel": _summ(dd, sum(r["cancel"]["m2q"] - r["cancel"]["m2"] for r in rq),
                                                sum(r["cancel"]["n"] for r in rq), rng)}
        rqd = [r for r in rows23.values() if "m2qd" in r["cancel"] and "m2q" in r["cancel"]]
        if rqd:
            dd = np.array([(r["cancel"]["m2qd"] - r["cancel"]["m2q"]) / max(r["cancel"]["n"], 1) for r in rqd])
            out["m2qd_vs_m2q"] = {"cancel": _summ(dd, sum(r["cancel"]["m2qd"] - r["cancel"]["m2q"] for r in rqd),
                                                  sum(r["cancel"]["n"] for r in rqd), rng)}
    return out


def prep23(sym: str, threads: int = 1, hawkes_iters: int = 800, fold_iters: int = 200) -> None:
    """M2/M2q/M2qd and M3/M3q/M3qd inputs of the increment-3 screen: day statistics (with the joint exposures at and
    behind the best), leave-one-day-out M2, M2q and M2qd fits, the excitation (one SQUAREM fit on all days of the era,
    then each fold warm-started from it; `*_iters` count E-steps) shared by M3x = M2x + excitation (the excitation fit
    uses arrivals only), and the held-out ladder (M2 − M1, M2q − M2 and M2qd − M2q cancellations, M3 − M2 arrival
    times)."""
    for era in ERAS:
        days = days_with_tables(sym, era)
        if len(days) < 3:
            continue
        bins = json.loads(bins_path(sym, era).read_text())["bins"]
        ds, evs = {}, {}
        for d in days:
            t = time.time()
            u = load_unit(real_stem(sym, d), parts=("flow", "orders"), orders_alive=True)
            ds[d] = m1.day_stats(u, bins, f"{sym} {d}")
            evs[d] = hawkes.events(u, bins)
            del u
            save_pickle(ds[d], daystats_path(sym, d))
            print(f"{sym} {d}: day stats and events {time.time() - t:.1f}s ({len(evs[d]['ts'])} rows)", flush=True)
        p_all = m1.fit([ds[d] for d in days], bins, model="m2", provenance={"purpose": "M3 start", "era": era, "symbol": sym})
        t = time.time()
        h_all = hawkes.em([evs[d] for d in days], np.stack([ds[d].T for d in days]), p_all, iters=hawkes_iters,
                          threads=threads, verbose=50, accel="squarem")
        print(f"{sym} era {era}: excitation on all days: {h_all['iterations']} iterations, {time.time() - t:.0f}s, "
              f"spectral radius {hawkes.spectral_radius(h_all['alpha']):.3f}", flush=True)
        for d in days:
            t = time.time()
            train = [x for x in days if x != d]
            p2 = m1.fit([ds[x] for x in train], bins, model="m2", provenance={"left_out": d, "era": era, "symbol": sym})
            m1.save(p2, params_path("m2", sym, d))
            p2q = m1.fit([ds[x] for x in train], bins, model="m2q", provenance={"left_out": d, "era": era, "symbol": sym})
            m1.save(p2q, params_path("m2q", sym, d))
            p2qd = m1.fit([ds[x] for x in train], bins, model="m2qd", provenance={"left_out": d, "era": era, "symbol": sym})
            m1.save(p2qd, params_path("m2qd", sym, d))
            p2qr = m1.fit([ds[x] for x in train], bins, model="m2qr", provenance={"left_out": d, "era": era, "symbol": sym})
            p2qdr = m1.fit([ds[x] for x in train], bins, model="m2qdr", provenance={"left_out": d, "era": era, "symbol": sym})
            h = hawkes.em([evs[x] for x in train], np.stack([ds[x].T for x in train]), p2, iters=fold_iters, init=h_all,
                          threads=threads, accel="squarem")
            for p_, name in ((p2, "m3"), (p2q, "m3q"), (p2qd, "m3qd"), (p2qr, "m3qr"), (p2qdr, "m3qdr")):
                p3_ = hawkes.add_to_params(p_, h)
                p3_["provenance"]["hawkes"]["warm_start"] = "all days of the era"
                m1.save(p3_, params_path(name, sym, d))
            p3 = hawkes.add_to_params(p2, h)
            sm = m1.fit_smoothed([ds[x] for x in train], p2["provenance"]["d1"], bins)
            ll = m1.heldout_ll(sm, ds[d])
            a2 = hawkes.arrival_ll(evs[d], ds[d].T, p2)
            a3 = hawkes.arrival_ll(evs[d], ds[d].T, p3)
            ll["arrival"] = {"m2": a2["ll"], "m3": a3["ll"], "n": a2["n"]}
            ll23_path(sym, d).parent.mkdir(parents=True, exist_ok=True)
            ll23_path(sym, d).write_text(json.dumps(ll, default=float) + "\n")
            print(f"{sym} {d}: M2/M3 fold {time.time() - t:.0f}s ({h['iterations']} E-steps); held-out per event: cancel "
                  f"M2−M1 {(ll['cancel']['m2'] - ll['cancel']['m1']) / ll['cancel']['n']:+.3f}, M2q−M2 "
                  f"{(ll['cancel'].get('m2q', np.nan) - ll['cancel']['m2']) / ll['cancel']['n']:+.3f}, M2qd−M2q "
                  f"{(ll['cancel'].get('m2qd', np.nan) - ll['cancel'].get('m2q', np.nan)) / ll['cancel']['n']:+.3f}, arrivals M3−M2 "
                  f"{(a3['ll'] - a2['ll']) / max(a2['n'], 1):+.3f}", flush=True)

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
                if model != "m0":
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
            p3 = [json.loads(params_path("m3", sym, d).read_text())["provenance"]["hawkes"] for d in days if params_path("m3", sym, d).exists()]
            row["hawkes"] = {"spectral_radius": [x["spectral_radius"] for x in p3],
                             "children_per_parent": np.mean([x["children_per_parent"] for x in p3], axis=0).tolist() if p3 else None}
            p = [json.loads(m1_params_path(sym, d).read_text())["provenance"]["diagnostics"] for d in days if m1_params_path(sym, d).exists()]
            row["fit_diagnostics"] = {
                "reactive_share": np.mean([x["reactive_share"] for x in p], axis=0).tolist() if p else None,
                "hidden": p[0]["hidden"] if p else None,
                "merge_groups": p[0]["merges"] and {k: v["groups"] for k, v in p[0]["merges"].items()},
            }
            rows[f"{sym}/{era}"] = row
            for pair, comps in row["heldout_ll"].items():
                print(f"{sym} era {era}: held-out LL {pair}: " + ", ".join(
                    f"{c} {v['mean_per_event']:+.3f} [{v['ci95'][0]:+.3f}, {v['ci95'][1]:+.3f}]" for c, v in comps.items()), flush=True)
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
    a = sub.add_parser("prep23")
    a.add_argument("sym")
    a.add_argument("--threads", type=int, default=1)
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
    elif x.cmd == "prep23":
        prep23(x.sym, x.threads)
    elif x.cmd == "sim-stats":
        sim_stats(x.model, x.sym, x.date, x.seed, x.stem)
    else:
        report(x.out, x.syms)


if __name__ == "__main__":
    sys.exit(main())
