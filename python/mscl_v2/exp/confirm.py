"""Confirmation study (runs/confirm/PREREGISTRATION.md, frozen 10 Dec 2026 13:06 IST): the development findings on
instruments never used in development (OOI) and on later days (OOT, 16-18 Dec 2025), with one frozen recipe.

  python -m mscl_v2.exp.confirm prep SYM [--threads N]      M0/M1/M2/M3 leave-one-day-out fits (Stage 7 code) + BG
  python -m mscl_v2.exp.confirm sims SYM [--jobs N]         closed-loop moments of M0, M1, BG without M7, BG (screen days)
  python -m mscl_v2.exp.confirm oot SYM [--threads N]       fits on the 8 era-C development days for the OOT days + LL
  python -m mscl_v2.exp.confirm oot-sims SYM [--jobs N]     closed-loop moments on the OOT days (incl. FULL, both folds)
  python -m mscl_v2.exp.confirm analyze OUT                 tables and the pre-registered tests -> OUT.{json,md}

FULL (agents) is calibrated and evaluated by `abm_calib calibrate/evaluate` with ABM_MODEL=m3qdrkt ABM_BOUNDS=wide.
BG = params `m3qdrkt`: m3qdr with the capped prior a0 = 3 (`m3qdrc3`), the trade-gap refill iff the mean real spread
of the training days is below 1.5 ticks (`m3qdrk`), and the M7 market-order sizes of the training days.
"""
from __future__ import annotations

import argparse
import json
import pickle
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from ..bench.tables import load_unit
from ..calib import hawkes, m0, m1
from . import abm_calib as A
from . import m7
from .common import DATA, DEV, EXCLUDED, OOI, OOT_DAYS, load_pickle, real_stem, save_pickle
from .m0_screen import M0_COLS, SEEDS
from .m0_screen import days_with_tables as m0_days
from .m0_screen import params_path as m0_params_path
from .m1_screen import (bins_path, daystats_path, days_with_tables, ll23_path, ll_path, m1_params_path, params_path)

A0 = 3.0                 # capped prior of the cancellation hazards, every stock-era
REFILL_MAX_SPREAD = 1.5  # trade-gap refill iff the training days' mean real spread (ticks) is below this
CONF = DATA / "flow" / "stats" / "confirm"
BG_MODELS = ("m0", "m1", "m3qdrk", "m3qdrkt")  # closed-loop arms without agents
FULL_TAG = "abm_labc_m3qdrkt_wide"
BG_TAG = "abm_m3qdr_m3qdrkt_wide"
MOMENT_NAMES = ["addB", "addA", "canB", "canA", "mktB", "mktS", "L1b", "L1a", "sprd", "C1", "C10", "midchg", "rv"]


def stock_eras(syms) -> list[tuple[str, str]]:
    return [(s, e) for s in syms for e in ("A", "C") if (s, e) not in EXCLUDED and len(days_with_tables(s, e)) >= 3]


# ---------------------------------------------------------------------------------------------------------------- real
def real_mom(sym: str, d: str) -> np.ndarray:
    """13 closed-loop moments of a real day (cached)."""
    p = CONF / "realmom" / sym / f"{d}.json"
    if p.exists():
        return np.array(json.loads(p.read_text()))
    m = A.moments(real_stem(sym, d))
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(m.tolist()))
    return m


def refill_st(sym: str, d: str) -> dict:
    out = DATA / "flow" / "stats" / "refill2" / sym / f"{d}.pkl"
    if out.exists():
        return pickle.loads(out.read_bytes())
    u = load_unit(real_stem(sym, d), parts=("flow", "orders"))
    st = {"mkt": m1.refill_stats(u), "cancel": m1.refill_stats(u, opener=m1.CANCEL)}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(pickle.dumps(st))
    return st


# ---------------------------------------------------------------------------------------------------------------- BG
def build_bg(sym: str, d: str, train: list[str]) -> dict:
    """m3qdrc3 -> m3qdrk -> m3qdrkt for the fold (sym, held-out day d, training days train), from params m3qdr."""
    out_t = params_path("m3qdrkt", sym, d)
    p = json.loads(params_path("m3qdr", sym, d).read_text())
    # 1. capped prior a0 = 3 (cancellation part refitted from the training days' day statistics; Stage 7 incr. 4)
    ds = [load_pickle(daystats_path(sym, x)) for x in train]
    Nc, EP, ER, EB, NcD, ED = (sum(getattr(x, a) for x in ds) for a in ("Nc", "EP", "ER", "EB", "NcD", "ED"))
    c2 = [m1.em_c2(Nc[k], EP[k], ER[k], EB[k], size=True, NcD=NcD[k], ED=ED[k], prior_cap=A0) for k in range(2)]
    c = p["cancel"]
    c["planned"] = [c2[k]["planned"].tolist() for k in range(2)]
    c["reactive"] = [c2[k]["reactive"].tolist() for k in range(2)]
    c["best"] = {"planned": [c2[k]["planned_best"].tolist() for k in range(2)], "mult": [c2[k]["mult"].tolist() for k in range(2)]}
    c["away"] = [c2[k]["dist_mult"].tolist() for k in range(2)]
    p["provenance"]["cancel_refit"] = {"prior_cap": A0, "training_days": train}
    params_path("m3qdrc3", sym, d).parent.mkdir(parents=True, exist_ok=True)
    params_path("m3qdrc3", sym, d).write_text(json.dumps(p))
    # 2. refill rule on the training days' mean real spread
    spread = float(np.mean([real_mom(sym, x)[8] for x in train]))
    refill = spread < REFILL_MAX_SPREAD
    if refill:
        st = [refill_st(sym, x) for x in train]
        p["refill"] = m1.refill_params([x["mkt"] for x in st])
        p["refill_cancel"] = m1.refill_params([x["cancel"] for x in st])
    p["provenance"]["m3qdrk"] = {"prior_cap": A0, "refill": refill, "training_mean_spread_ticks": spread,
                                 "refill_max_spread": REFILL_MAX_SPREAD, "training_days": train}
    params_path("m3qdrk", sym, d).parent.mkdir(parents=True, exist_ok=True)
    params_path("m3qdrk", sym, d).write_text(json.dumps(p))
    # 3. M7 sizes from the same training days (m7 reads provenance.days / left_out)
    if out_t.exists():
        out_t.unlink()
    info = m7.build_one(params_path("m3qdrk", sym, d), out_t, rate=False, threads=1)
    assert sorted(info["training_days"]) == sorted(train), (sym, d, info["training_days"], train)
    return {"sym": sym, "day": d, "refill": refill, "spread": spread}


def prep(sym: str, threads: int) -> None:
    from . import m0_screen, m1_screen
    t0 = time.time()
    m0_screen.prep(sym)
    print(f"{sym}: M0 done {time.time() - t0:.0f}s", flush=True)
    m1_screen.prep(sym)
    print(f"{sym}: M1 done {time.time() - t0:.0f}s", flush=True)
    m1_screen.prep23(sym, threads)
    print(f"{sym}: M2/M3 done {time.time() - t0:.0f}s", flush=True)
    for s, era in stock_eras([sym]):
        days = days_with_tables(s, era)
        for d in days:
            r = build_bg(s, d, [x for x in days if x != d])
            print(f"{s} {era} {d}: BG refill {r['refill']} (training spread {r['spread']:.2f} ticks)", flush=True)
    print(f"{sym}: prep done {time.time() - t0:.0f}s", flush=True)


# ---------------------------------------------------------------------------------------------------------------- sims
def mom_path(arm: str, sym: str, d: str, seed: int) -> Path:
    return CONF / "mom" / arm / sym / f"{d}_s{seed}.json"


def _sim(args) -> tuple:
    arm, model, config, sym, d, seed, x, tail, anchors = args
    out = mom_path(arm, sym, d, seed)
    if out.exists():
        return arm, sym, d, seed, "exists"
    A.MODEL = model  # run_day reads params_path(A.MODEL, sym, d); --model A.MODEL[:2]
    work = DATA / "flow" / "sim_conf"
    work.mkdir(parents=True, exist_ok=True)
    t = time.time()
    try:
        m = A.simulate(sym, d, np.array(x) if x is not None else A.X0, tail, seed, work, config, anchors)
    except Exception as e:  # noqa: BLE001 - recorded, the analysis lists it as missing
        return arm, sym, d, seed, f"FAILED {e!r}"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"moments": m.tolist(), "seconds": round(time.time() - t, 1), "model": model,
                               "config": config}))
    return arm, sym, d, seed, f"{time.time() - t:.0f}s"


def run_tasks(tasks: list, jobs: int) -> None:
    with ProcessPoolExecutor(jobs) as ex:
        for r in ex.map(_sim, tasks):
            print(*r, flush=True)


def sims(sym: str, jobs: int) -> None:
    tasks = []
    for s, era in stock_eras([sym]):
        for d in days_with_tables(s, era):
            for seed in SEEDS:
                for arm in BG_MODELS:
                    tasks.append((arm, arm, "m3qdr", s, d, seed, None, 1.5, None))
    run_tasks(tasks, jobs)


# ---------------------------------------------------------------------------------------------------------------- OOT
def oot_days(sym: str) -> list[str]:
    return [d for d in OOT_DAYS if Path(f"{real_stem(sym, d)}.flow.json").exists()]


def oot(sym: str, threads: int) -> None:
    """Fits on the 8 full era-C development days, written as the parameters of each OOT day (provenance left_out =
    the OOT day), and the held-out LL of each OOT day."""
    era = "C"
    if (sym, era) in EXCLUDED:
        return
    days = oot_days(sym)
    train = days_with_tables(sym, era)
    if not days or len(train) < 3:
        print(f"{sym}: no OOT days or training days", flush=True)
        return
    bins = json.loads(bins_path(sym, era).read_text())["bins"]
    t0 = time.time()
    # M0 on the M0 development days of era C (as in m0_screen.prep: all era-C days with tables)
    tr0 = m0_days(sym, era)
    ds0 = [m0.day_stats(load_unit(real_stem(sym, x), parts=("flow",), flow_cols=M0_COLS), f"{sym} {x}") for x in tr0]
    dmax = m0.choose_d(ds0)
    ds = {x: load_pickle(daystats_path(sym, x)) for x in train}
    evs = {}
    for x in train:
        u = load_unit(real_stem(sym, x), parts=("flow", "orders"), orders_alive=True)
        evs[x] = hawkes.events(u, bins)
        del u
    for d in days:
        u = load_unit(real_stem(sym, d), parts=("flow", "orders"), orders_alive=True)
        ds[d] = m1.day_stats(u, bins, f"{sym} {d}")
        evs[d] = hawkes.events(u, bins)
        del u
        save_pickle(ds[d], daystats_path(sym, d))
    print(f"{sym}: OOT day statistics {time.time() - t0:.0f}s", flush=True)
    tr = [ds[x] for x in train]
    p2 = m1.fit(tr, bins, model="m2", provenance={"purpose": "OOT", "era": era, "symbol": sym})
    h = hawkes.em([evs[x] for x in train], np.stack([ds[x].T for x in train]), p2, iters=800, threads=threads,
                  verbose=100, accel="squarem")
    print(f"{sym}: OOT excitation {h['iterations']} iterations {time.time() - t0:.0f}s", flush=True)
    for d in days:
        prov = {"left_out": d, "era": era, "symbol": sym, "purpose": "OOT: fitted on the era-C development days"}
        p0 = m0.fit(ds0, d=dmax, provenance=dict(prov))
        m0_params_path(sym, d).parent.mkdir(parents=True, exist_ok=True)
        m0.save(p0, m0_params_path(sym, d))
        p1 = m1.fit(tr, bins, provenance=dict(prov))
        m1.save(p1, m1_params_path(sym, d))
        p2d = m1.fit(tr, bins, model="m2", provenance=dict(prov))
        p2qdr = m1.fit(tr, bins, model="m2qdr", provenance=dict(prov))
        m1.save(p2qdr, params_path("m2qdr", sym, d))
        p3 = hawkes.add_to_params(p2qdr, h)
        m1.save(p3, params_path("m3qdr", sym, d))
        # held-out LL of the OOT day (as m1_screen.prep / prep23)
        sm = m1.fit_smoothed(tr, p1["provenance"]["d1"])
        ll = m1.heldout_ll(sm, ds[d])
        ll_path(sym, d).parent.mkdir(parents=True, exist_ok=True)
        ll_path(sym, d).write_text(json.dumps(ll, default=float) + "\n")
        a2 = hawkes.arrival_ll(evs[d], ds[d].T, p2d)
        a3 = hawkes.arrival_ll(evs[d], ds[d].T, hawkes.add_to_params(p2d, h))
        ll23 = {"arrival": {"m2": a2["ll"], "m3": a3["ll"], "n": a2["n"]}}
        ll23_path(sym, d).parent.mkdir(parents=True, exist_ok=True)
        ll23_path(sym, d).write_text(json.dumps(ll23, default=float) + "\n")
        r = build_bg(sym, d, train)
        print(f"{sym} {d}: OOT fits; LL M1-M0 " + ", ".join(
            f"{k} {(v['m1'] - v['m0']) / max(v['n'], 1):+.3f}" for k, v in ll.items() if isinstance(v, dict))
            + f"; arrivals M3-M2 {(a3['ll'] - a2['ll']) / max(a2['n'], 1):+.3f}; BG refill {r['refill']}", flush=True)
    for d in days + train:
        real_mom(sym, d)
    print(f"{sym}: OOT done {time.time() - t0:.0f}s", flush=True)


def dev_selection() -> dict:
    """Development configuration of each development stock in era C (Experiment 15 selection)."""
    return json.loads((DATA.parent / "runs" / "stage8_inc8" / "selection.json").read_text())


def full_arms(sym: str) -> list[tuple]:
    """(arm, model, calibration json) of FULL for a stock in era C: the frozen recipe for OOI instruments, the
    development selection for the development stocks."""
    arms = []
    if sym in DEV:
        # Experiment 15 selection (M7 adopted) or, where absent (INTC C, NVDA C), the Stage 7 selection: Experiment 12
        # = background m3qdr with labc at the default bounds (reports/stage7_increment10.md §2)
        s = dev_selection().get(f"{sym}/C", {"model": "m3qdr", "tag": ""})
        model, tag = s["model"], s["tag"]
        for fold in (0, 1):
            cal = DATA / "flow" / "abm" / f"{sym}_C_{fold}_labc{tag}" / "calibration.json"
            arms.append((f"full_f{fold}", model, cal))
    else:
        for fold in (0, 1):
            cal = DATA / "flow" / "abm" / f"{sym}_C_{fold}_labc_m3qdrkt_wide" / "calibration.json"
            arms.append((f"full_f{fold}", "m3qdrkt", cal))
    return arms


def oot_sims(sym: str, jobs: int) -> None:
    days = oot_days(sym)
    tasks = []
    for d in days:
        for seed in SEEDS:
            for arm in BG_MODELS:
                if params_path(arm, sym, d).exists() or (arm == "m0" and m0_params_path(sym, d).exists()):
                    tasks.append((f"oot_{arm}", arm, "m3qdr", sym, d, seed, None, 1.5, None))
            for arm, model, cal in full_arms(sym):
                if not cal.exists() or not params_path(model, sym, d).exists():
                    print(f"{sym} {d}: {arm} missing {cal if not cal.exists() else params_path(model, sym, d)}", flush=True)
                    continue
                c = json.loads(cal.read_text())
                tasks.append((f"oot_{arm}", model, "labc", sym, d, seed, c["x"], c["tail"], c.get("anchors")))
                tasks.append((f"oot_bg_{arm}", model, "m3qdr", sym, d, seed, None, 1.5, None))
    run_tasks(tasks, jobs)


def oot_dev_params(sym: str) -> None:
    """For a development stock: the era-C development background variants for the OOT days (m3qdrx = capped prior
    with the stock-era's cross-validated a0 (Stage 7 incr. 4; no refill in era C), m3qdrxt / m3qdrt = + M7)."""
    a0_cv = {("AMD", "C"): 1.0, ("MSFT", "C"): 0.3, ("INTC", "C"): 10.0, ("NVDA", "C"): 3.0}
    train = days_with_tables(sym, "C")
    for d in oot_days(sym):
        p = json.loads(params_path("m3qdr", sym, d).read_text())
        ds = [load_pickle(daystats_path(sym, x)) for x in train]
        Nc, EP, ER, EB, NcD, ED = (sum(getattr(x, a) for x in ds) for a in ("Nc", "EP", "ER", "EB", "NcD", "ED"))
        a0 = a0_cv[(sym, "C")]
        c2 = [m1.em_c2(Nc[k], EP[k], ER[k], EB[k], size=True, NcD=NcD[k], ED=ED[k], prior_cap=a0) for k in range(2)]
        c = p["cancel"]
        c["planned"] = [c2[k]["planned"].tolist() for k in range(2)]
        c["reactive"] = [c2[k]["reactive"].tolist() for k in range(2)]
        c["best"] = {"planned": [c2[k]["planned_best"].tolist() for k in range(2)], "mult": [c2[k]["mult"].tolist() for k in range(2)]}
        c["away"] = [c2[k]["dist_mult"].tolist() for k in range(2)]
        p["provenance"]["m3qdrx"] = {"cancel_from": f"m3qdrc{a0:g}", "prior_cap": a0, "refill": False, "training_days": train}
        params_path("m3qdrx", sym, d).parent.mkdir(parents=True, exist_ok=True)
        params_path("m3qdrx", sym, d).write_text(json.dumps(p))
        for src, dst in (("m3qdrx", "m3qdrxt"), ("m3qdr", "m3qdrt")):
            out = params_path(dst, sym, d)
            if out.exists():
                out.unlink()
            m7.build_one(params_path(src, sym, d), out, rate=False, threads=1)
        print(f"{sym} {d}: development variants m3qdrx (a0 {a0:g}), m3qdrxt, m3qdrt", flush=True)


# ---------------------------------------------------------------------------------------------------------------- analysis
def _load_mom(arm: str, sym: str, d: str) -> np.ndarray | None:
    ms = []
    for seed in SEEDS:
        p = mom_path(arm, sym, d, seed)
        if p.exists():
            ms.append(json.loads(p.read_text())["moments"])
    return np.mean(ms, axis=0) if len(ms) == len(SEEDS) else None


def _load_stat_mom(tag: str, sym: str, d: str) -> np.ndarray | None:
    from .m1_screen import sim_stats_path
    ms = []
    for seed in SEEDS:
        p = sim_stats_path(tag, sym, d, seed)
        if p.exists():
            ms.append(load_pickle(p)["moments"])
    return np.mean(ms, axis=0) if len(ms) == len(SEEDS) else None


def _J(sims: dict, real: dict, sd: np.ndarray) -> tuple[float, np.ndarray] | tuple[None, None]:
    days = [d for d in real if d in sims and sims[d] is not None]
    if len(days) < len(real):
        return None, None
    z = np.array([(sims[d] - real[d]) / sd for d in days])
    return float(np.mean(z ** 2)), z.mean(axis=0)


def _ll_summary(paths_m1: list[Path], paths_23: list[Path], seed: int = 7) -> dict:
    """Per-event held-out LL gains, pooled over days, with a day-bootstrap 95 % interval."""
    rng = np.random.default_rng(seed)
    out = {}
    d1, n1, d3, n3 = [], [], [], []
    for p in paths_m1:
        ll = json.loads(p.read_text())
        dd = sum(v["m1"] - v["m0"] for v in ll.values() if isinstance(v, dict) and "m0" in v and "m1" in v)
        nn = sum(v["n"] for v in ll.values() if isinstance(v, dict) and "m0" in v and "m1" in v)
        d1.append(dd), n1.append(nn)
    for p in paths_23:
        a = json.loads(p.read_text())["arrival"]
        d3.append(a["m3"] - a["m2"]), n3.append(a["n"])
    for key, dd, nn in (("ll1", d1, n1), ("ll3", d3, n3)):
        if not dd:
            continue
        dd, nn = np.array(dd, float), np.array(nn, float)
        est = dd.sum() / nn.sum()
        if len(dd) > 1:
            b = rng.integers(0, len(dd), (2000, len(dd)))
            bs = dd[b].sum(axis=1) / nn[b].sum(axis=1)
            lo, hi = np.percentile(bs, [2.5, 97.5])
        else:
            lo = hi = float("nan")
        out[key] = {"per_event": float(est), "ci": [float(lo), float(hi)], "days": len(dd)}
    return out


def _wilcoxon_less(a: np.ndarray, b: np.ndarray) -> dict:
    """One-sided H1: a < b (paired)."""
    from scipy import stats
    d = np.asarray(a) - np.asarray(b)
    if len(d) == 0:
        return {"n": 0}
    r = stats.wilcoxon(d, alternative="less", zero_method="wilcox")
    return {"n": int(len(d)), "wins": int(np.sum(d < 0)), "p": float(r.pvalue), "median_diff": float(np.median(d)),
            "hodges_lehmann": float(np.median([(x + y) / 2 for i, x in enumerate(d) for y in d[i:]]))}


def _sign_greater(x: np.ndarray) -> dict:
    from scipy import stats
    x = np.asarray(x)
    k, n = int(np.sum(x > 0)), int(np.sum(x != 0))
    return {"n": int(len(x)), "positive": k, "p": float(stats.binomtest(k, n, 0.5, alternative="greater").pvalue) if n else 1.0,
            "median": float(np.median(x)) if len(x) else float("nan")}


def _holm(ps: dict) -> dict:
    items = sorted(ps.items(), key=lambda kv: kv[1])
    m, out, run = len(items), {}, 0.0
    for i, (k, p) in enumerate(items):
        run = max(run, min(1.0, (m - i) * p))
        out[k] = run
    return out


def analyze(out: str) -> None:
    res = {"ooi": {}, "oot": {}, "missing": []}
    # ---------------- OOI
    rows = []
    for sym, era in stock_eras(OOI):
        days = days_with_tables(sym, era)
        real = {d: real_mom(sym, d) for d in days}
        sd = np.std(np.array(list(real.values())), axis=0, ddof=1)
        r = {"sym": sym, "era": era, "days": len(days)}
        r.update(_ll_summary([ll_path(sym, d) for d in days if ll_path(sym, d).exists()],
                             [ll23_path(sym, d) for d in days if ll23_path(sym, d).exists()]))
        for arm in BG_MODELS:
            J, z = _J({d: _load_mom(arm, sym, d) for d in days}, real, sd)
            r[f"J_{arm}"] = J
            r[f"rvz_{arm}"] = None if z is None else float(z[12])
        # FULL and BG alone on the fold test days (abm_calib evaluate)
        fs, bs = {}, {}
        for d in days:
            fs[d] = _load_stat_mom(FULL_TAG, sym, d)
            bs[d] = _load_stat_mom(BG_TAG, sym, d)
        Jf, zf = _J(fs, real, sd)
        Jb, _ = _J(bs, real, sd)
        r["J_full"], r["J_bg_eval"] = Jf, Jb
        r["rvz_full"] = None if zf is None else float(zf[12])
        r["refill"] = json.loads(params_path("m3qdrk", sym, days[0]).read_text())["provenance"]["m3qdrk"]["refill"] \
            if params_path("m3qdrk", sym, days[0]).exists() else None
        rows.append(r)
    res["ooi"]["rows"] = rows

    def tests(rows: list[dict]) -> dict:
        t = {}
        ll1 = [r["ll1"]["per_event"] for r in rows if "ll1" in r]
        ll3 = [r["ll3"]["per_event"] for r in rows if "ll3" in r]
        t["LL1"] = {**_sign_greater(ll1), "ci_above_0": sum(r["ll1"]["ci"][0] > 0 for r in rows if "ll1" in r)}
        t["LL3"] = {**_sign_greater(ll3), "ci_above_0": sum(r["ll3"]["ci"][0] > 0 for r in rows if "ll3" in r)}
        pairs = {"J-agents": ("J_full", "J_bg_eval"), "J-vs-M1": ("J_m3qdrkt", "J_m1"), "J-vs-M0": ("J_m3qdrkt", "J_m0"),
                 "J-M7": ("J_m3qdrkt", "J_m3qdrk")}
        for name, (a, b) in pairs.items():
            ok = [r for r in rows if r.get(a) is not None and r.get(b) is not None]
            t[name] = _wilcoxon_less(np.array([r[a] for r in ok]), np.array([r[b] for r in ok]))
            t[name]["units"] = [f"{r['sym']} {r['era']}" for r in ok]
        ps = {k: v["p"] for k, v in t.items() if "p" in v}
        for k, v in _holm(ps).items():
            t[k]["p_holm"] = v
            t[k]["confirmed"] = bool(v < 0.05)
        return t

    res["ooi"]["tests"] = tests(rows)
    # ---------------- OOT
    orow = []
    for sym in DEV + [s for s in OOI if (s, "C") not in EXCLUDED]:
        days = oot_days(sym)
        if not days:
            res["missing"].append(f"OOT {sym}: no tables")
            continue
        train = days_with_tables(sym, "C")
        sd = np.std(np.array([real_mom(sym, x) for x in train]), axis=0, ddof=1)
        real = {d: real_mom(sym, d) for d in days}
        r = {"sym": sym, "era": "OOT", "days": len(days), "dev": sym in DEV}
        r.update(_ll_summary([ll_path(sym, d) for d in days if ll_path(sym, d).exists()],
                             [ll23_path(sym, d) for d in days if ll23_path(sym, d).exists()]))
        for arm in BG_MODELS:
            J, z = _J({d: _load_mom(f"oot_{arm}", sym, d) for d in days}, real, sd)
            r[f"J_{arm}"] = J
            r[f"rvz_{arm}"] = None if z is None else float(z[12])
        jf, jb = [], []
        for fold in (0, 1):
            J1, _ = _J({d: _load_mom(f"oot_full_f{fold}", sym, d) for d in days}, real, sd)
            J2, _ = _J({d: _load_mom(f"oot_bg_full_f{fold}", sym, d) for d in days}, real, sd)
            if J1 is not None and J2 is not None:
                jf.append(J1), jb.append(J2)
        r["J_full"] = float(np.mean(jf)) if len(jf) == 2 else None
        r["J_bg_eval"] = float(np.mean(jb)) if len(jb) == 2 else None
        orow.append(r)
    res["oot"]["rows"] = orow
    res["oot"]["tests"] = tests(orow)
    Path(out + ".json").write_text(json.dumps(res, indent=1, default=float) + "\n")
    Path(out + ".md").write_text(render_md(res))
    print(render_md(res))


def render_md(res: dict) -> str:
    L = ["# Confirmation study: results", "",
         "Generated by `python -m mscl_v2.exp.confirm analyze`; design in `runs/confirm/PREREGISTRATION.md`.", ""]
    f = lambda v, k=2: "–" if v is None else f"{v:.{k}f}"  # noqa: E731
    for part, title in (("ooi", "Out-of-instrument (20 instruments, leave-one-day-out)"), ("oot", "Out-of-time (16–18 Dec 2025)")):
        rows = res[part].get("rows", [])
        L += [f"## {title}", "", "| Stock-era | LL M1−M0 / event [95 % CI] | LL M3−M2 / arrival | J M0 | J M1 | J BG−M7 | J BG | J BG (eval days) | J FULL | rv z BG | rv z FULL |",
              "|---|---|---|---|---|---|---|---|---|---|---|"]
        for r in rows:
            l1 = r.get("ll1"); l3 = r.get("ll3")
            L.append(f"| {r['sym']} {r['era']} | " + (f"{l1['per_event']:+.2f} [{l1['ci'][0]:+.2f}, {l1['ci'][1]:+.2f}]" if l1 else "–")
                     + " | " + (f"{l3['per_event']:+.2f} [{l3['ci'][0]:+.2f}, {l3['ci'][1]:+.2f}]" if l3 else "–")
                     + f" | {f(r.get('J_m0'))} | {f(r.get('J_m1'))} | {f(r.get('J_m3qdrk'))} | {f(r.get('J_m3qdrkt'))} | "
                     f"{f(r.get('J_bg_eval'))} | {f(r.get('J_full'))} | {f(r.get('rvz_m3qdrkt'), 1)} | {f(r.get('rvz_full'), 1)} |")
        L += ["", "| Test | Units | Wins / positive | Median difference | p | p (Holm) | Confirmed |", "|---|---|---|---|---|---|---|"]
        for k, v in res[part].get("tests", {}).items():
            L.append(f"| {k} | {v.get('n')} | {v.get('wins', v.get('positive'))} | {f(v.get('median_diff', v.get('median')), 3)} | "
                     f"{v.get('p', float('nan')):.2g} | {v.get('p_holm', float('nan')):.2g} | {v.get('confirmed')} |")
        L.append("")
    if res.get("missing"):
        L += ["## Missing", ""] + [f"* {m}" for m in res["missing"]]
    return "\n".join(L) + "\n"


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    for c in ("prep", "sims", "oot", "oot-sims", "oot-dev"):
        a = sub.add_parser(c)
        a.add_argument("sym")
        a.add_argument("--threads", type=int, default=8)
        a.add_argument("--jobs", type=int, default=8)
    a = sub.add_parser("analyze")
    a.add_argument("out")
    x = ap.parse_args(argv)
    if x.cmd == "prep":
        prep(x.sym, x.threads)
    elif x.cmd == "sims":
        sims(x.sym, x.jobs)
    elif x.cmd == "oot":
        oot(x.sym, x.threads)
    elif x.cmd == "oot-dev":
        oot_dev_params(x.sym)
    elif x.cmd == "oot-sims":
        oot_sims(x.sym, x.jobs)
    else:
        analyze(x.out)


if __name__ == "__main__":
    sys.exit(main())
