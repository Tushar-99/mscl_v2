"""Slow order-flow memory (ranking study follow-up): the paper model's excitation refitted on a decay grid extended
from 1 s to 10 s and 100 s mean delays, everything else of `m3qdrktv` unchanged.

Why: in the development diagnostics the simulated mid is mean-reverting over 1-60 s (variance ratio 0.6-0.8, real
about 1) and moves two thirds as far as the real one over a minute; the excitation's slowest kernel is 1 s, so the
model has no memory of one-sided flow beyond a second. Real one-sided flow persists for minutes.

Recipe (as `m1_screen.prep23`, only the grid differs): per stock and era, the excitation and baseline by SQUAREM EM on
all days of the era (warm start), then per held-out day 200 E-steps on the other days from the era's M2 fit of that
fold (`params/m2/<sym>/loo_<day>.json`). The new baseline (add and market-order rates and their seasonality) and
excitation replace those of `m3qdrktv`; the cancellation refit, refill, M7 sizes and wide-spread law are kept (they do
not depend on the excitation). Also written: the held-out log-likelihood of the real arrivals of the left-out day under
the old and the new baseline + excitation (the model-choice criterion).
Writes params/<TAG>/<sym>/loo_<day>.json (TAG = m3qdrktv_s) and stats/slowfit/<sym>/<day>.json only.
    PYTHONPATH=python python scripts/rank/slowfit.py SYM [SYM ...] [--threads N] [--eras A,C]
"""
import json
import sys
import time

import numpy as np

from mscl_v2.bench.tables import load_unit
from mscl_v2.calib import hawkes, m1
from mscl_v2.exp.common import DATA, ERAS, load_pickle, real_stem
from mscl_v2.exp.m1_screen import bins_path, days_with_tables, daystats_path, params_path

GRID = np.array([1e5, 1e4, 1e3, 1e2, 1e1, 1.0, 0.1, 0.01])
TAG = "m3qdrktv_s"
BASE = "m3qdrktv"


def fit_sym(sym, threads, eras):
    hawkes.DECAYS = GRID  # read at call time by em / estep / add_to_params
    for era in eras:
        days = days_with_tables(sym, era)
        if len(days) < 3:
            continue
        bins = json.loads(bins_path(sym, era).read_text())["bins"]
        ds, evs = {}, {}
        t0 = time.time()
        for d in days:
            ds[d] = load_pickle(daystats_path(sym, d))
            u = load_unit(real_stem(sym, d), parts=("flow", "orders"), orders_alive=True)
            evs[d] = hawkes.events(u, bins)
            del u
        print(f"{sym} {era}: events of {len(days)} days {time.time() - t0:.0f}s", flush=True)
        p_all = m1.fit([ds[d] for d in days], bins, model="m2", provenance={"purpose": "M3 start", "era": era, "symbol": sym})
        t = time.time()
        h_all = hawkes.em([evs[d] for d in days], np.stack([ds[d].T for d in days]), p_all, iters=800, threads=threads,
                          verbose=100, accel="squarem")
        print(f"{sym} {era}: all-days excitation {h_all['iterations']} it {time.time() - t:.0f}s, spectral radius "
              f"{hawkes.spectral_radius(h_all['alpha']):.3f}, children per parent "
              f"{np.round(hawkes.branching(h_all['alpha']), 3).tolist()}", flush=True)
        for d in days:
            t = time.time()
            train = [x for x in days if x != d]
            p2 = json.loads(params_path("m2", sym, d).read_text())
            assert p2["provenance"].get("left_out") == d, (sym, d)
            h = hawkes.em([evs[x] for x in train], np.stack([ds[x].T for x in train]), p2, iters=200, init=h_all,
                          threads=threads, accel="squarem")
            new = hawkes.add_to_params(p2, h)
            base = json.loads(params_path(BASE, sym, d).read_text())
            out = dict(base)
            out["add_rate"], out["mkt_rate"], out["hawkes"] = new["add_rate"], new["mkt_rate"], new["hawkes"]
            season = dict(base["season"])
            season["add"], season["mkt"] = new["season"]["add"], new["season"]["mkt"]
            out["season"] = season
            prov = dict(base["provenance"])
            prov["hawkes"] = new["provenance"]["hawkes"]
            prov["rank_fix"] = {"base": BASE, "change": "excitation and arrival baseline refitted on decays "
                                f"{GRID.tolist()}", "training_days": train, "m2_from": str(params_path("m2", sym, d))}
            out["provenance"] = prov
            f = DATA / "flow" / "params" / TAG / sym / f"loo_{d}.json"
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps(out))
            ll_old = hawkes.arrival_ll(evs[d], ds[d].T, _with_grid(base))
            ll_new = hawkes.arrival_ll(evs[d], ds[d].T, out)
            rec = {"sym": sym, "era": era, "day": d, "n": ll_new["n"], "ll_old": ll_old["ll"], "ll_new": ll_new["ll"],
                   "per_event_gain": (ll_new["ll"] - ll_old["ll"]) / max(ll_new["n"], 1),
                   "spectral_radius": hawkes.spectral_radius(h["alpha"]), "iterations": h["iterations"]}
            g = DATA / "flow" / "stats" / "slowfit" / sym / f"{d}.json"
            g.parent.mkdir(parents=True, exist_ok=True)
            g.write_text(json.dumps(rec, default=float))
            print(f"{sym} {d}: fold {time.time() - t:.0f}s, held-out arrival LL per event {rec['per_event_gain']:+.4f}, "
                  f"spectral radius {rec['spectral_radius']:.3f}", flush=True)


def _with_grid(p):
    """arrival_ll reads the module grid: pad an old 6-decay alpha with zeros for the two slow decays."""
    q = json.loads(json.dumps(p))
    a = np.asarray(q["hawkes"]["alpha"])
    if a.shape[-1] < len(GRID):
        assert np.allclose(q["hawkes"]["decays"], GRID[: a.shape[-1]])
        a = np.concatenate([a, np.zeros(a.shape[:-1] + (len(GRID) - a.shape[-1],))], axis=-1)
        q["hawkes"]["alpha"] = a.tolist()
        q["hawkes"]["decays"] = GRID.tolist()
    return q


if __name__ == "__main__":
    a = sys.argv[1:]
    threads, eras = 16, list(ERAS)
    if "--threads" in a:
        i = a.index("--threads")
        threads = int(a[i + 1])
        del a[i:i + 2]
    if "--eras" in a:
        i = a.index("--eras")
        eras = a[i + 1].split(",")
        del a[i:i + 2]
    for s in a:
        fit_sym(s, threads, eras)
