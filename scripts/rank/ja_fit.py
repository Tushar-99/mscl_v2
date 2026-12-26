"""Candidate "ja" (development only): the paper model plus join multipliers by level age (the existing M4 component,
`M1Params.level_age`, with the cancel multipliers held at 1). Real order flow shows that joins at a new best come
within about a millisecond of the change and are rarer later (scripts/rank/place_tau_sim.py); the paper model joins
at a flat rate. g(side, age bin) is fitted by damped indirect inference on order flow only: joins at the best per
second of exposure in each level-age bin, real over simulated, over the other days of the stock-era (leave one day
out), g <- g * ratio^(1/2), two steps. No fill or execution data are used.

    PYTHONPATH=python FLOWSIM=bin/flow-sim python scripts/rank/ja_fit.py sim ITER SYM DAY     # one stock-day
    PYTHONPATH=python python scripts/rank/ja_fit.py fit ITER                                    # next multipliers
    PYTHONPATH=python python scripts/rank/ja_fit.py params ITER TAG                             # write loo params
Two-fold variant (second ranking study, fresh stocks): the multipliers of a fold's test days are fitted on its
training days only, simulated with the fold's half-fit parameters (JA_BASE + "_hf"); same steps.
    ... ja_fit.py hfsim ITER SYM ERA FOLD DAY | hffit ITER SYMS | hfparams ITER TAG SYMS | hftasks SYMS
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

from mscl_v2.bench.tables import ADD, load_unit
from mscl_v2.exp.common import DATA, ERAS, HALF_DAYS, era_of, real_stem
from mscl_v2.exp.m1_screen import params_path

EDGES = np.array([0, 1e-3, 1e-2, 0.1, 0.3, 1.0, 3.0, 10.0, 1e9])  # level-age bins (s), observe::LA_EDGES_NS
NB = len(EDGES) - 1
BASE = os.environ.get("JA_BASE", "m3qdrktv")
WORK = Path(os.environ.get("JA_WORK", "runs/ja"))
SYMS = os.environ.get("JA_SYMS", "AMD,INTC,MSFT,NVDA").split(",")
MIN = 30


def stats(u):
    """Joins at the best (displayed adds at offset 0) and seconds of exposure per side and level-age bin."""
    f = u.flow
    ts = np.asarray(f["ts"]).astype(np.int64)
    kind, side, off = np.asarray(f["kind"]), np.asarray(f["side"]), np.asarray(f["off"])
    joins, secs = np.zeros((2, NB)), np.zeros((2, NB))
    for k, (sg, col) in enumerate([(1, "bid"), (-1, "ask")]):
        b = np.nan_to_num(np.asarray(f[col], float), nan=-1.0)  # best before each row
        chg = np.flatnonzero(b[1:] != b[:-1]) + 1  # the best changed just before row i
        tc = ts[chg]
        pos = np.searchsorted(chg, np.arange(len(ts)), side="right") - 1
        t_last = np.where(pos >= 0, tc[np.maximum(pos, 0)], ts[0])
        age = (ts - t_last) / 1e9
        m = (ts >= u.t0) & (ts < u.t1) & (side == sg) & (kind == ADD) & (off == 0) & (b > 0)
        np.add.at(joins[k], np.searchsorted(EDGES, age[m], side="right") - 1, 1)
        # exposure: each episode between changes, clipped to [t0, t1), with a non-empty side
        st = np.r_[ts[0], tc]
        en = np.r_[tc, ts[-1]]
        val = np.r_[b[0], b[chg]] > 0
        a, e = np.maximum(st, u.t0), np.minimum(en, u.t1)
        for s0, a0, e0, v in zip(st, a, e, val):
            if not v or e0 <= a0:
                continue
            lo, hi = (a0 - s0) / 1e9, (e0 - s0) / 1e9
            secs[k] += np.clip(np.minimum(hi, EDGES[1:]) - np.maximum(lo, EDGES[:-1]), 0, None)
    return {"joins": joins.tolist(), "secs": secs.tolist()}


def g_of(it, sym, day):
    if it == 0:
        return np.ones((2, NB))
    return np.asarray(json.loads((WORK / f"g_{it}.json").read_text())[f"{sym} {day}"])


def sim(it, sym, day):
    out = WORK / f"stats_{it}" / f"{sym}_{day}.json"
    rp = WORK / "stats_real" / f"{sym}_{day}.json"
    rp.parent.mkdir(parents=True, exist_ok=True)
    if not rp.exists():
        rp.write_text(json.dumps(stats(load_unit(real_stem(sym, day), parts=("flow",)))))
    if out.exists():
        return
    p = json.loads(params_path(BASE, sym, day).read_text())
    g = g_of(it, sym, day)
    if it > 0:
        p["level_age"] = {"join": g[:, :NB].tolist(), "cancel": np.ones((2, NB)).tolist()}
    out.parent.mkdir(parents=True, exist_ok=True)
    Path("/var/tmp/s24124").mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir="/var/tmp/s24124") as tmp:
        pp = Path(tmp) / "p.json"
        pp.write_text(json.dumps(p))
        stem = Path(tmp) / "run"
        subprocess.run([os.environ.get("FLOWSIM", "bin/flow-sim"), str(DATA / "nasdaq/itch" / day), sym, "--model", "m3",
                        "--params", str(pp), "--from", "09:45", "--to", "15:45", "--seed", "11", "--out", str(stem)],
                       check=True, stdout=subprocess.DEVNULL)
        out.write_text(json.dumps(stats(load_unit(stem, parts=("flow",)))))


def days_of(sym, era):
    return [d for d in ERAS[era] if d not in HALF_DAYS and params_path(BASE, sym, d).exists()]


def fit(it):
    nxt = {}
    rep = []
    for sym in SYMS:
        for era in ("A", "C"):
            ds = days_of(sym, era)
            R = {d: json.loads((WORK / "stats_real" / f"{sym}_{d}.json").read_text()) for d in ds}
            S = {d: json.loads((WORK / f"stats_{it}" / f"{sym}_{d}.json").read_text()) for d in ds}
            for d in ds:
                o = [x for x in ds if x != d]
                rj, rs = sum(np.asarray(R[x]["joins"]) for x in o), sum(np.asarray(R[x]["secs"]) for x in o)
                sj, ss = sum(np.asarray(S[x]["joins"]) for x in o), sum(np.asarray(S[x]["secs"]) for x in o)
                ok = (rj >= MIN) & (sj >= MIN) & (rs > 0) & (ss > 0)
                q = np.ones((2, NB))
                q[ok] = (rj[ok] / rs[ok]) / (sj[ok] / ss[ok])
                g = g_of(it, sym, d) * np.sqrt(q)
                nxt[f"{sym} {d}"] = g.tolist()
            # report: the ratio on all days of the stock-era for this iteration
            rj, rs = sum(np.asarray(R[x]["joins"]) for x in ds), sum(np.asarray(R[x]["secs"]) for x in ds)
            sj, ss = sum(np.asarray(S[x]["joins"]) for x in ds), sum(np.asarray(S[x]["secs"]) for x in ds)
            rep.append(f"{sym}_{era} it {it} real/sim join rate by age: " + " ".join(f"{x:.2f}" for x in ((rj / rs) / (sj / ss)).mean(0)))
    (WORK / f"g_{it + 1}.json").write_text(json.dumps(nxt))
    print("\n".join(rep))


def params(it, tag):
    G = json.loads((WORK / f"g_{it}.json").read_text())
    for k, g in G.items():
        sym, day = k.split()
        p = json.loads(params_path(BASE, sym, day).read_text())
        p["level_age"] = {"join": g, "cancel": np.ones((2, NB)).tolist()}
        f = DATA / "flow" / "params" / tag / sym / f"loo_{day}.json"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(p))
    print("wrote", len(G), "parameter files to", tag)


# ------------------------------------------------------------------------------------------------- two-fold variant
def _folds(sym, era):
    from mscl_v2.exp.abm_calib import folds
    have = set(d for d in ERAS[era] if d not in HALF_DAYS and params_path(BASE + "_hf", sym, d).exists())
    return [[d for d in x if d in have] for x in folds(era)]


def hf_g(it, key):
    if it == 0:
        return np.ones((2, NB))
    return np.asarray(json.loads((WORK / f"hf_g_{it}.json").read_text())[key])


def hfsim(it, sym, era, f, day):
    F = _folds(sym, era)
    tr, te = F[f], F[1 - f]
    assert day in tr and te, (sym, era, f, day)
    out = WORK / f"hf_stats_{it}" / f"{sym}_{era}_{f}_{day}.json"
    rp = WORK / "stats_real" / f"{sym}_{day}.json"
    rp.parent.mkdir(parents=True, exist_ok=True)
    if not rp.exists():
        rp.write_text(json.dumps(stats(load_unit(real_stem(sym, day), parts=("flow",)))))
    if out.exists():
        return
    p = json.loads(params_path(BASE + "_hf", sym, te[0]).read_text())  # fitted on tr
    if it > 0:
        p["level_age"] = {"join": hf_g(it, f"{sym} {era} {f}").tolist(), "cancel": np.ones((2, NB)).tolist()}
    out.parent.mkdir(parents=True, exist_ok=True)
    Path("/var/tmp/s24124").mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir="/var/tmp/s24124") as tmp:
        pp = Path(tmp) / "p.json"
        pp.write_text(json.dumps(p))
        stem = Path(tmp) / "run"
        subprocess.run([os.environ.get("FLOWSIM", "bin/flow-sim"), str(DATA / "nasdaq/itch" / day), sym, "--model", "m3",
                        "--params", str(pp), "--from", "09:45", "--to", "15:45", "--seed", "11", "--out", str(stem)],
                       check=True, stdout=subprocess.DEVNULL)
        out.write_text(json.dumps(stats(load_unit(stem, parts=("flow",)))))


def hf_units(syms):
    for sym in syms:
        for era in ("A", "C"):
            F = _folds(sym, era)
            for f in (0, 1):
                if F[f] and F[1 - f]:
                    yield sym, era, f, F[f], F[1 - f]


def hffit(it, syms):
    nxt = {}
    for sym, era, f, tr, te in hf_units(syms):
        R = [json.loads((WORK / "stats_real" / f"{sym}_{x}.json").read_text()) for x in tr]
        S = [json.loads((WORK / f"hf_stats_{it}" / f"{sym}_{era}_{f}_{x}.json").read_text()) for x in tr]
        rj, rs = sum(np.asarray(r["joins"]) for r in R), sum(np.asarray(r["secs"]) for r in R)
        sj, ss = sum(np.asarray(r["joins"]) for r in S), sum(np.asarray(r["secs"]) for r in S)
        ok = (rj >= MIN) & (sj >= MIN) & (rs > 0) & (ss > 0)
        q = np.ones((2, NB))
        q[ok] = (rj[ok] / rs[ok]) / (sj[ok] / ss[ok])
        key = f"{sym} {era} {f}"
        nxt[key] = (hf_g(it, key) * np.sqrt(q)).tolist()
        print(key, "it", it, "real/sim by age:", " ".join(f"{x:.2f}" for x in q.mean(0)), flush=True)
    (WORK / f"hf_g_{it + 1}.json").write_text(json.dumps(nxt))


def hfparams(it, tag, syms):
    G = json.loads((WORK / f"hf_g_{it}.json").read_text())
    n = 0
    for sym, era, f, tr, te in hf_units(syms):
        for d in te:
            p = json.loads(params_path(BASE + "_hf", sym, d).read_text())
            p["level_age"] = {"join": G[f"{sym} {era} {f}"], "cancel": np.ones((2, NB)).tolist()}
            p["provenance"]["level_age_fit"] = {"training_days": tr, "iterations": it, "work": str(WORK)}
            o = DATA / "flow" / "params" / tag / sym / f"loo_{d}.json"
            o.parent.mkdir(parents=True, exist_ok=True)
            o.write_text(json.dumps(p))
            n += 1
    print("wrote", n, "parameter files to", tag)


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[0] == "sim":
        sim(int(a[1]), a[2], a[3])
    elif a[0] == "fit":
        fit(int(a[1]))
    elif a[0] == "params":
        params(int(a[1]), a[2])
    elif a[0] == "hfsim":
        hfsim(int(a[1]), a[2], a[3], int(a[4]), a[5])
    elif a[0] == "hffit":
        hffit(int(a[1]), a[2].split(","))
    elif a[0] == "hfparams":
        hfparams(int(a[1]), a[2], a[3].split(","))
    elif a[0] == "hftasks":
        for sym, era, f, tr, te in hf_units(a[1].split(",")):
            for d in tr:
                print(sym, era, f, d)
    elif a[0] == "tasks":
        for sym in SYMS:
            for era in ("A", "C"):
                for d in days_of(sym, era):
                    print(sym, d)
