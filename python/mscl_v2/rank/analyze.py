"""Analysis of the ranking study (`reports/ranking_protocol.md` §5-6).

    python -m mscl_v2.rank.analyze RUN_DIR OUT.json [--exclude BKNG] [--only BKNG] [--arms ours,hqr,qr,pois]

Window cost c[w, a, s] = mean over seeds of (IS_buy + IS_sell) / 2 (bp; the side average removes the first-order
effect of the window's price drift). A window is kept only when every arm, seed, strategy and side has a finite cost.
Unit = stock-era: C[u, a, s] = mean of c over the unit's windows (units with fewer than MIN_WIN windows are dropped).

Per unit and simulator arm a (real = the replay with injection):
  rho     Spearman correlation of C[u, a, .] with C[u, real, .] over the strategies
  pde     pairwise difference error: RMS over strategy pairs of (C_a[s] - C_a[s']) - (C_real[s] - C_real[s']) (bp)
  regret  normalised regret of choosing argmin_s C_a: (C_real[chosen] - min C_real) / (mean C_real - min C_real)
  dec     decisive pairs: share of the pairs whose real difference has |paired t| > 2 over the unit's windows that
          the arm orders the same way
Stock = mean of its units. Summaries: mean over stocks, 95 % percentile bootstrap over stocks (2000, seed 0);
ours - baseline per stock with one-sided Wilcoxon signed-rank p (Holm over the baselines, per metric).
Secondary: split-half comparison with real data of other days (S1), per-strategy bias (S2), tick class (S4),
window-level correlation (S5)."""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from itertools import combinations
from pathlib import Path

import numpy as np
from scipy.stats import spearmanr, wilcoxon

from .strategies import STRATEGIES

STRATS = list(STRATEGIES)
MIN_WIN = 10
MIN_STATE = 30
B, SEED = 2000, 0
TICK = 100.0


def load(run_dir, arms, seeds, exclude=(), only=None):
    """{unit: {"days": [...], "k": [...], "c": {arm: array (W, S)}, "spread": array (W,)}}, and counts"""
    units = defaultdict(lambda: {"days": [], "k": [], "c": defaultdict(list), "spread": []})
    n_all = n_kept = 0
    era = {}
    from ..exp.common import ERAS
    for e, ds in ERAS.items():
        for d in ds:
            era[d] = e
    for f in sorted(Path(run_dir).glob("*.json")):
        d = json.loads(f.read_text())
        if d["sym"] in exclude or (only and d["sym"] not in only):
            continue
        n_all += 1
        v = defaultdict(dict)
        sp = []
        for r in d["rows"]:
            if r["is"] is not None and np.isfinite(r["is"]):
                v[(r["arm"], r["seed"], r["strat"])][r["side"]] = r["is"]
            if r["arm"] == "real" and r.get("spread0") is not None:
                sp.append(r["spread0"])
        c, ok = {}, True
        for a in ["real"] + list(arms):
            ss = (1,) if a == "real" else seeds
            m = np.full((len(ss), len(STRATS)), np.nan)
            for i, s in enumerate(ss):
                for j, st in enumerate(STRATS):
                    x = v.get((a, s, st), {})
                    if "B" in x and "S" in x:
                        m[i, j] = (x["B"] + x["S"]) / 2
            if not np.isfinite(m).all():
                ok = False
                break
            c[a] = m.mean(0)
        if not ok:
            continue
        n_kept += 1
        u = f"{d['sym']}_{era[d['day']]}"
        units[u]["days"].append(d["day"])
        units[u]["k"].append(d["k"])
        units[u]["spread"].append(np.median(sp) / TICK if sp else np.nan)
        for a, x in c.items():
            units[u]["c"][a].append(x)
    out = {}
    for u, x in units.items():
        if len(x["days"]) >= MIN_WIN:
            out[u] = {"days": np.array(x["days"]), "k": np.array(x["k"]), "spread": np.array(x["spread"]),
                      "c": {a: np.array(m) for a, m in x["c"].items()}}
    return out, n_all, n_kept, {u: len(x["days"]) for u, x in units.items() if len(x["days"]) < MIN_WIN}


def load_place(run_dir, arms, seeds, exclude=(), only=None):
    """Part A: one file per stock-day; 'window' = entry. Same structure as `load`; `spread` in ticks at entry (real)."""
    from ..exp.common import ERAS
    era = {d: e for e, ds in ERAS.items() for d in ds}
    units = defaultdict(lambda: {"days": [], "k": [], "c": defaultdict(list), "spread": []})
    n_all = n_kept = 0
    for f in sorted(Path(run_dir).glob("*.json")):
        d = json.loads(f.read_text())
        if d["sym"] in exclude or (only and d["sym"] not in only):
            continue
        v = defaultdict(dict)
        sp = {}
        for r in d["rows"]:
            if r["is"] is not None and np.isfinite(r["is"]):
                v[(r["e"], r["arm"], r["seed"], r["tac"])][r["side"]] = r["is"]
            if r["arm"] == "real" and r.get("spread0") is not None:
                sp[r["e"]] = r["spread0"] / TICK
        for e in range(len(d["entries"])):
            n_all += 1
            c, ok = {}, True
            for a in ["real"] + list(arms):
                ss = (1,) if a == "real" else seeds
                m = np.full((len(ss), len(STRATS)), np.nan)
                for i, s_ in enumerate(ss):
                    for j, st in enumerate(STRATS):
                        x = v.get((e, a, s_, st), {})
                        if "B" in x and "S" in x:
                            m[i, j] = (x["B"] + x["S"]) / 2
                if not np.isfinite(m).all():
                    ok = False
                    break
                c[a] = m.mean(0)
            if not ok:
                continue
            n_kept += 1
            u = f"{d['sym']}_{era[d['day']]}"
            units[u]["days"].append(d["day"])
            units[u]["k"].append(e)
            units[u]["spread"].append(sp.get(e, np.nan))
            for a, x in c.items():
                units[u]["c"][a].append(x)
    out = {}
    for u, x in units.items():
        if len(x["days"]) >= MIN_WIN:
            out[u] = {"days": np.array(x["days"]), "k": np.array(x["k"]), "spread": np.array(x["spread"]),
                      "c": {a: np.array(m) for a, m in x["c"].items()}}
    return out, n_all, n_kept, {u: len(x["days"]) for u, x in units.items() if len(x["days"]) < MIN_WIN}


def state_rho(U, arms):
    """S9 (Part A): rho by the spread at entry (1 tick / 2 ticks or more), units with at least MIN_STATE entries in the
    state; does the simulator rank the tactics right in each state?"""
    res = {}
    for st, f in (("one_tick", lambda s: s <= 1.0), ("wider", lambda s: s >= 2.0)):
        M = {}
        for u, x in U.items():
            m = np.array([f(v) if np.isfinite(v) else False for v in x["spread"]])
            if m.sum() < MIN_STATE:
                continue
            R = x["c"]["real"][m].mean(0)
            M[u] = {a: {"rho": rho(x["c"][a][m].mean(0), R), "pde": pde(x["c"][a][m].mean(0), R)} for a in arms}
        res[st] = {"units": sorted(M), "rho": {a: boot_mean(list(by_stock(M, a, "rho").values())) for a in arms},
                   "pde": {a: boot_mean(list(by_stock(M, a, "pde").values())) for a in arms}}
    return res


def rho(x, y):
    if np.ptp(x) == 0 or np.ptp(y) == 0:
        return np.nan
    return float(spearmanr(x, y).statistic)


def pde(x, y):
    d = [(x[i] - x[j]) - (y[i] - y[j]) for i, j in combinations(range(len(x)), 2)]
    return float(np.sqrt(np.mean(np.square(d))))


def regret(x, y):
    den = y.mean() - y.min()
    return float((y[np.argmin(x)] - y.min()) / den) if den > 0 else np.nan


def decisive(cw_a_mean, cw_real):
    """cw_real: (W, S) window costs; cw_a_mean: (S,) the arm's unit means"""
    agree = n = 0
    for i, j in combinations(range(cw_real.shape[1]), 2):
        dd = cw_real[:, i] - cw_real[:, j]
        sd = dd.std(ddof=1)
        if sd == 0:
            continue
        t = dd.mean() / (sd / np.sqrt(len(dd)))
        if abs(t) > 2:
            n += 1
            agree += np.sign(cw_a_mean[i] - cw_a_mean[j]) == np.sign(dd.mean())
    return float(agree / n) if n else np.nan, n


def unit_metrics(U, arms):
    M = {}
    for u, x in U.items():
        R = x["c"]["real"].mean(0)
        M[u] = {}
        for a in arms:
            A = x["c"][a].mean(0)
            dec, nd = decisive(A, x["c"]["real"])
            M[u][a] = {"rho": rho(A, R), "pde": pde(A, R), "regret": regret(A, R), "dec": dec, "n_dec": nd}
        M[u]["_n"] = len(x["days"])
    return M


def by_stock(M, arm, key):
    S = defaultdict(list)
    for u, m in M.items():
        v = m[arm][key] if isinstance(m.get(arm), dict) else m.get(arm, {}).get(key, np.nan)
        if v is not None and np.isfinite(v):
            S[u.rsplit("_", 1)[0]].append(v)
    return {s: float(np.mean(v)) for s, v in S.items()}


def boot_mean(vals, b=B, seed=SEED):
    v = np.array(vals, float)
    v = v[np.isfinite(v)]
    if len(v) == 0:
        return {"mean": np.nan, "lo": np.nan, "hi": np.nan, "n": 0}
    rng = np.random.default_rng(seed)
    bs = v[rng.integers(0, len(v), (b, len(v)))].mean(1)
    return {"mean": float(v.mean()), "lo": float(np.percentile(bs, 2.5)), "hi": float(np.percentile(bs, 97.5)),
            "n": int(len(v))}


def holm(ps):
    order = np.argsort(ps)
    adj, run = np.empty(len(ps)), 0.0
    for r, i in enumerate(order):
        run = max(run, min(1.0, (len(ps) - r) * ps[i]))
        adj[i] = run
    return adj.tolist()


def compare(M, arms, key, better):
    """ours vs each other arm, per stock; better = 'higher' or 'lower'"""
    base = [a for a in arms if a != "ours"]
    so = by_stock(M, "ours", key)
    res, ps = {}, []
    for b in base:
        sb = by_stock(M, b, key)
        common = sorted(set(so) & set(sb))
        d = np.array([so[s] - sb[s] for s in common])
        if better == "lower":
            d = -d  # positive = ours better
        p = float(wilcoxon(d, alternative="greater").pvalue) if len(d) and np.any(d != 0) else np.nan
        res[b] = {"diff_ours_better": boot_mean(d), "wins": int((d > 0).sum()), "n": len(d), "p": p}
        ps.append(p if np.isfinite(p) else 1.0)
    for b, h in zip(base, holm(np.array(ps))):
        res[b]["p_holm"] = h
    return res


def split_half(U, arms):
    """S1: per unit, days split by alternating chronological order; each half's real ranking predicted by the arm
    on the same half's windows, or by the real windows of the other half."""
    out = defaultdict(dict)
    for u, x in U.items():
        days = sorted(set(x["days"].tolist()))
        if len(days) < 4:
            continue
        half = {d: i % 2 for i, d in enumerate(days)}
        h = np.array([half[d] for d in x["days"]])
        vals = defaultdict(lambda: defaultdict(list))
        for g in (0, 1):
            R = x["c"]["real"][h == g].mean(0)
            Ro = x["c"]["real"][h != g].mean(0)
            for key, f in (("rho", rho), ("pde", pde), ("regret", regret)):
                vals["hist"][key].append(f(Ro, R))
                for a in arms:
                    vals[a][key].append(f(x["c"][a][h == g].mean(0), R))
        for a, kv in vals.items():
            out[u][a] = {k: float(np.nanmean(v)) for k, v in kv.items()}
    return out


def bias(U, arms):
    """S2: per strategy, mean over windows of c_a - c_real, stock-clustered bootstrap"""
    res = {}
    for a in arms:
        per = defaultdict(lambda: defaultdict(list))
        for u, x in U.items():
            d = (x["c"][a] - x["c"]["real"]).mean(0)
            for j, s in enumerate(STRATS):
                per[s][u.rsplit("_", 1)[0]].append(d[j])
        res[a] = {s: boot_mean([np.mean(v) for v in per[s].values()]) for s in STRATS}
    res["real_level"] = {}
    per = defaultdict(lambda: defaultdict(list))
    for u, x in U.items():
        for j, s in enumerate(STRATS):
            per[s][u.rsplit("_", 1)[0]].append(x["c"]["real"][:, j].mean())
    res["real_level"] = {s: boot_mean([np.mean(v) for v in per[s].values()]) for s in STRATS}
    return res


def window_corr(U, arms):
    """S5: per strategy, Pearson correlation over all windows of c_a and c_real (after removing unit means)"""
    res = {}
    for a in arms:
        r = []
        for j in range(len(STRATS)):
            xa = np.concatenate([x["c"][a][:, j] - x["c"][a][:, j].mean() for x in U.values()])
            xr = np.concatenate([x["c"]["real"][:, j] - x["c"]["real"][:, j].mean() for x in U.values()])
            r.append(float(np.corrcoef(xa, xr)[0, 1]))
        res[a] = {"median": float(np.median(r)), "by_strategy": dict(zip(STRATS, r))}
    return res


def summarise(M, arms):
    S = {}
    for key in ("rho", "pde", "regret", "dec"):
        S[key] = {a: boot_mean(list(by_stock(M, a, key).values())) for a in arms}
    return S


def analyse(run_dir, arms=("ours", "hqr", "qr", "pois"), seeds=None, exclude=("BKNG",), only=None, part="B"):
    global STRATS
    if seeds is None:
        seeds = (1, 2, 3, 4) if part == "A" else (1, 2)
    if part == "A":
        from .place import TACTICS
        STRATS = list(TACTICS)
        U, n_all, n_kept, dropped = load_place(run_dir, arms, seeds, exclude, only)
    else:
        STRATS = list(STRATEGIES)
        U, n_all, n_kept, dropped = load(run_dir, arms, seeds, exclude, only)
    M = unit_metrics(U, arms)
    res = {"part": part, "windows_read": n_all, "windows_kept": n_kept, "units": len(U), "units_dropped": dropped,
           "stocks": len({u.rsplit("_", 1)[0] for u in U}), "strategies": STRATS,
           "summary": summarise(M, arms), "unit_metrics": M}
    if "ours" in arms and len(arms) > 1:
        res["primary"] = {"rho": compare(M, arms, "rho", "higher"), "pde": compare(M, arms, "pde", "lower"),
                          "regret": compare(M, arms, "regret", "lower"), "dec": compare(M, arms, "dec", "higher")}
    SH = split_half(U, arms)
    res["split_half"] = {a: {k: boot_mean(list(by_stock({u: {a: v[a]} for u, v in SH.items()}, a, k).values()))
                             for k in ("rho", "pde", "regret")} for a in ["hist"] + list(arms)}
    if "ours" in arms:
        dd = {}
        for k, better in (("rho", 1), ("pde", -1), ("regret", -1)):
            so = by_stock({u: {"ours": v["ours"]} for u, v in SH.items()}, "ours", k)
            sh = by_stock({u: {"hist": v["hist"]} for u, v in SH.items()}, "hist", k)
            common = sorted(set(so) & set(sh))
            dd[k] = boot_mean([better * (so[s] - sh[s]) for s in common])
        res["split_half"]["ours_minus_hist_ours_better"] = dd
    res["bias"] = bias(U, arms)
    res["window_corr"] = window_corr(U, arms)
    tick = {u: float(np.nanmedian(x["spread"])) for u, x in U.items()}
    res["tick_class"] = {}
    for cls, f in (("large_tick", lambda s: s <= 1.5), ("small_tick", lambda s: s > 1.5)):
        Mc = {u: m for u, m in M.items() if f(tick[u])}
        res["tick_class"][cls] = {"units": sorted(Mc), "summary": summarise(Mc, arms) if Mc else None}
    res["unit_spread_ticks"] = tick
    if part == "A":
        res["state"] = state_rho(U, arms)
    if "primary" in res:
        res["rule"] = rule(res)
    return res


def rule(res, alpha=0.05):
    """Decision rule of reports/ranking_protocol.md section 6 (confirmation set)."""
    s, pr = res["summary"], res["primary"]
    out = {"P1": bool(s["rho"]["ours"]["lo"] > 0), "P4": bool(s["regret"]["ours"]["hi"] < 0.5)}
    for name, key in (("P2", "rho"), ("P3", "pde")):
        out[name + "_by_baseline"] = {b: bool(v["p_holm"] < alpha and v["diff_ours_better"]["lo"] > 0)
                                      for b, v in pr[key].items()}
        out[name] = all(out[name + "_by_baseline"].values())
    out["all"] = all(out[k] for k in ("P1", "P2", "P3", "P4"))
    return out


def main(argv):
    run_dir, out = argv[0], argv[1]
    kw = {}
    i = 2
    while i < len(argv):
        if argv[i] == "--exclude":
            kw["exclude"] = tuple(argv[i + 1].split(","))
        elif argv[i] == "--only":
            kw["only"] = tuple(argv[i + 1].split(","))
            kw["exclude"] = ()
        elif argv[i] == "--arms":
            kw["arms"] = tuple(argv[i + 1].split(","))
        elif argv[i] == "--part":
            kw["part"] = argv[i + 1]
        elif argv[i] == "--seeds":
            kw["seeds"] = tuple(int(s) for s in argv[i + 1].split(","))
        i += 2
    res = analyse(run_dir, **kw)
    Path(out).write_text(json.dumps(res, indent=1, default=lambda x: None))
    s = res["summary"]
    print("windows", res["windows_kept"], "/", res["windows_read"], "units", res["units"], "stocks", res["stocks"])
    for key in s:
        print(key, " ".join(f"{a} {v['mean']:.3f} [{v['lo']:.3f}, {v['hi']:.3f}]" for a, v in s[key].items()))
    if "primary" in res:
        for key, cmp_ in res["primary"].items():
            print("ours vs", key, " ".join(f"{b}: {v['diff_ours_better']['mean']:+.3f} [{v['diff_ours_better']['lo']:+.3f},"
                                           f" {v['diff_ours_better']['hi']:+.3f}] {v['wins']}/{v['n']} pH {v['p_holm']:.3g}"
                                           for b, v in cmp_.items()))
    if "rule" in res:
        print("rule", res["rule"])
    sh = res["split_half"]
    print("split-half", " ".join(f"{a}: rho {v['rho']['mean']:.3f} pde {v['pde']['mean']:.2f}" for a, v in sh.items()
                                if a != "ours_minus_hist_ours_better"))
    if "ours_minus_hist_ours_better" in sh:
        print("ours - hist (ours better +)", {k: (round(v["mean"], 3), round(v["lo"], 3), round(v["hi"], 3))
                                              for k, v in sh["ours_minus_hist_ours_better"].items()})


if __name__ == "__main__":
    main(sys.argv[1:])
