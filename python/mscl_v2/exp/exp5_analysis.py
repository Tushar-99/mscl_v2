"""EXP-5 analysis (Stage 8 increment 6): cell tables, the acceptance rule of `execution_validation.md` §3 and the
Tier A metrics M-EX-01…05, naive-rule error map (§7), latency sensitivity (M-EX-08), E-4 marketable orders (§5).

Input: RAW/<arm>/<SYM>_<DATE>_s<I>of<N>.{entries.npy, sim.npy, json} from `exp5` (a stock-day counts only when all its
shards finished). Output: one JSON with every table and a Markdown summary beside it (OUT.md).

Definitions (fixed before the results; see reports/stage8_increment6.md §3):

* Entries with a price that would cross at arrival, failed or rejected runs are dropped. Sides are pooled.
* Cell = placement × Q × queue-ahead tercile × spread bin × volatility tercile (§3, "fine"); the "coarse" cell pools
  spread and volatility (placement × Q × queue-ahead tercile). Terciles of the queue ahead at arrival (per placement)
  and of the 5-min realised volatility are cut per stock-era over all its entries. Spread bins: 1, 2, ≥ 3 ticks.
  Inside-the-spread entries have no queue ahead (tercile 0).
* A cell-day is evaluated with ≥ 5 entries; a cell of a stock-era needs ≥ 3 evaluated days (≥ 3 day pairs).
* M-EX-01 (any and full fill by h): R = [p_strict, p_upper]; B = q90 over day pairs of |p_exact(i) − p_exact(j)|;
  p_sim = mean over entries of the share of seeds filled. Day passes if dist(p_sim, R) ≤ B.
* M-EX-02: survival of the time to first fill on the grid G (s); distance = mean squared difference over G; R2R band
  = q90 of the exact rule's day-pair distances.
* M-EX-03: fill ratio at h ∈ {10, 60} s in bins {0, (0, ½], (½, 1), 1}; total variation; R2R. Q > 1 lot only.
* M-EX-04: E[A(t_a + h) / A(t_a)] at h ∈ {0.1, 1, 10, 60} for orders with a queue ahead; mean absolute difference
  over h; R2R (replay: FIFO queue ahead; simulation: displayed quantity ahead in the engine's queue).
* M-EX-05: markouts ε(m_{t_f + h} − P) / m_{t_e} (bp) of first fills, h ∈ {0.1, 1, 10, 60}; W1 (entries weighted
  equally); R2R; ≥ 5 fills on each side.
* A cell × h passes when ≥ 90 % of its evaluated days pass (as written). Also reported: one-sided binomial p-value of
  H0 π ≥ 0.9 per cell × h, Holm-adjusted within M-EX, and TOST of the pooled day differences with margin B
  (day-bootstrap 90 % interval inside ±B).
* Naive rules (touch, trade-through, MBP power-law n = 1, 2, 3) are put through the same M-EX-01 rule.
"""

from __future__ import annotations

import json
import math
from collections import defaultdict
from pathlib import Path

import numpy as np

H = (0.1, 1.0, 10.0, 60.0)
G = np.array([0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 30, 45, 60.0])
MIN_N = 5
MIN_DAYS = 3
PLACES = ("join", "behind", "inside")
QNAMES = ("1 lot", "median ADD", "5x median ADD")
ERAS_A = ("2019", "2020", "2021")


def era_of(date: str) -> str:
    return "A" if date[:4] in ERAS_A else "C"


# ------------------------------------------------------------------------------------------------------------------
# loading


def load_arm(raw: Path, arm: str) -> tuple[dict, list]:
    """{(sym, date): (E, cE, R, cR, meta)} for complete stock-days; and the incomplete ones."""
    groups = defaultdict(dict)
    for f in sorted((raw / arm).glob("*.entries.npy")):
        stem = f.name[: -len(".entries.npy")]
        sym, date, sh = stem.split("_")
        i, n = (int(x) for x in sh[1:].split("of"))
        groups[(sym, date, n)][i] = f.parent / stem
    out, missing = {}, []
    for (sym, date, n), shards in sorted(groups.items()):
        done = [shards[i] for i in range(n) if i in shards and shards[i].with_suffix(".json").exists()]
        if len(done) < n:
            missing.append(f"{sym} {date}: {len(done)}/{n} shards")
            continue
        metas = [json.loads(s.with_suffix(".json").read_text()) for s in done]
        E = np.load(f"{done[0]}.entries.npy")
        R = np.concatenate([np.load(f"{s}.sim.npy") for s in done])
        m = metas[0]
        m["e4_sim"] = np.sum([np.array(x["e4_sim"]) for x in metas], axis=0).tolist()
        m["failed_runs"] = sum(x["failed_runs"] for x in metas)
        m["n_runs"] = sum(x["n_runs"] for x in metas)
        m["sim_s"] = sum(x["sim_s"] for x in metas)
        cE = {k: i for i, k in enumerate(m["entry_cols"])}
        cR = {k: i for i, k in enumerate(m["sim_cols"])}
        out[(sym, date)] = (E, cE, R, cR, m)
    return out, missing


# ------------------------------------------------------------------------------------------------------------------
# per-entry tables


def entry_frame(E, cE, R, cR):
    """Per-entry reference and simulated outcomes (simulated = mean over the entry's seeds)."""
    n = len(E)
    col = lambda k: E[:, cE[k]]  # noqa: E731
    ok_r = (R[:, cR["status"]] == 1) & (R[:, cR["rejected"]] == 0)
    R = R[ok_r]
    ent = R[:, cR["entry"]].astype(int)
    cnt = np.bincount(ent, minlength=n).astype(float)
    keep = (col("crossed") == 0) & (cnt > 0)
    q = col("q")
    f = {"n": n, "keep": keep, "nseeds": cnt}
    for k in ("side", "q_idx", "place", "lat_idx", "spread_ticks", "ahead0", "rv5_bps", "h_s", "deep", "sub",
              "price", "mid_dec", "stratum"):
        f[k] = col(k)

    def mean_by_entry(v):
        v = np.where(np.isfinite(v), v, 0.0)
        return np.bincount(ent, weights=v, minlength=n) / np.maximum(cnt, 1)

    first_s, full_s = R[:, cR["first"]], R[:, cR["full"]]
    for h in H + (300.0,):
        f[f"sim_any_{h:g}"] = mean_by_entry((first_s <= h).astype(float))
        f[f"sim_full_{h:g}"] = mean_by_entry((full_s <= h).astype(float))
        for r in ("strict", "exact", "upper", "mbp1", "mbp2", "mbp3"):
            f[f"{r}_any_{h:g}"] = (col(f"{r}_first") <= h).astype(float)
            f[f"{r}_full_{h:g}"] = (col(f"{r}_full") <= h).astype(float)
        f[f"touch_any_{h:g}"] = (col("touch") <= h).astype(float)
        f[f"through_any_{h:g}"] = (col("through") <= h).astype(float)
    # survival on G
    f["sim_surv"] = np.stack([mean_by_entry((first_s > t).astype(float)) for t in G], axis=1)
    f["exact_surv"] = np.stack([(col("exact_first") > t).astype(float) for t in G], axis=1)
    # fill ratio bins at 10 and 60 s
    for h in (10.0, 60.0):
        rs = R[:, cR[f"filled_{h:g}"]] / q[ent]
        re_ = col(f"exact_filled_{h:g}") / q
        f[f"sim_ratio_{h:g}"] = np.stack([mean_by_entry(b) for b in _ratio_bins(rs)], axis=1)
        f[f"exact_ratio_{h:g}"] = np.stack(_ratio_bins(re_), axis=1)
    # queue advance
    a0s = R[:, cR["ahead_0"]]
    for h in H:
        v = np.where(a0s > 0, R[:, cR[f"ahead_{h:g}"]] / np.where(a0s > 0, a0s, 1), np.nan)
        okv = np.isfinite(v)
        f[f"sim_adv_{h:g}"] = np.bincount(ent[okv], weights=v[okv], minlength=n) / np.maximum(
            np.bincount(ent[okv], minlength=n), 1)
        f[f"sim_adv_n_{h:g}"] = np.bincount(ent[okv], minlength=n)
        a0 = col("ahead0")
        f[f"exact_adv_{h:g}"] = np.where(a0 > 0, col(f"ahead_{h:g}") / np.where(a0 > 0, a0, 1), np.nan)
    # markouts (bp of the decision mid): replay per entry, simulation per run (entry weights 1 / seeds)
    eps = col("side")
    px = col("price")
    md = col("mid_dec")
    f["mk_ref"] = {}
    f["mk_sim"] = {}
    for h in H:
        f["mk_ref"][h] = eps * (col(f"mk_{h:g}") - px) / md * 1e4
        v = eps[ent] * (R[:, cR[f"mk_{h:g}"]] - px[ent]) / md[ent] * 1e4
        f["mk_sim"][h] = (ent, v)
    return f


def _ratio_bins(r):
    r = np.where(np.isfinite(r), r, 0.0)
    return [(r <= 0).astype(float), ((r > 0) & (r <= 0.5)).astype(float), ((r > 0.5) & (r < 1)).astype(float),
            (r >= 1).astype(float)]


# ------------------------------------------------------------------------------------------------------------------
# cells


def terciles(x):
    x = x[np.isfinite(x)]
    if len(x) < 3:
        return np.array([np.inf, np.inf])
    return np.quantile(x, [1 / 3, 2 / 3])


def assign_cells(days: dict):
    """Adds 'ahead_t', 'vol_t', 'spread_b' to every frame; terciles per stock-era (ahead per placement)."""
    by_se = defaultdict(list)
    for (sym, date), f in days.items():
        by_se[(sym, era_of(date))].append(f)
    for fs in by_se.values():
        vol = np.concatenate([f["rv5_bps"][f["keep"]] for f in fs])
        vq = terciles(vol)
        aq = {}
        for p in (0, 1):
            a = np.concatenate([f["ahead0"][f["keep"] & (f["place"] == p)] for f in fs])
            aq[p] = terciles(a)
        for f in fs:
            f["vol_t"] = np.searchsorted(vq, f["rv5_bps"], side="right")
            at = np.zeros(f["n"], int)
            for p in (0, 1):
                m = f["place"] == p
                at[m] = np.searchsorted(aq[p], f["ahead0"][m], side="right")
            f["ahead_t"] = at
            s = np.round(f["spread_ticks"])
            f["spread_b"] = np.where(s <= 1, 0, np.where(s == 2, 1, 2))


def cell_key(f, fine: bool):
    base = [f["place"].astype(int), f["q_idx"].astype(int), f["ahead_t"].astype(int)]
    if fine:
        base += [f["spread_b"].astype(int), f["vol_t"].astype(int)]
    return [tuple(x) for x in np.stack(base, axis=1)]


def cell_name(c):
    s = f"{PLACES[c[0]]} / {QNAMES[c[1]]} / ahead T{c[2] + 1}"
    if len(c) > 2 + 1:
        s += f" / spread {('1', '2', '≥3')[c[3]]} / vol T{c[4] + 1}"
    return s


def q90_pairs(vals):
    v = [x for x in vals if x is not None and np.isfinite(x)]
    if len(v) < MIN_DAYS:
        return np.nan
    d = [abs(v[i] - v[j]) for i in range(len(v)) for j in range(i + 1, len(v))]
    return float(np.quantile(d, 0.9))


def dist_to_interval(x, lo, hi):
    lo, hi = min(lo, hi), max(lo, hi)
    return max(lo - x, 0.0, x - hi)


def binom_p_low(k, n, p0=0.9):
    """P(X ≤ k) for X ~ Bin(n, p0): evidence that the pass rate is below p0."""
    return float(sum(math.comb(n, i) * p0 ** i * (1 - p0) ** (n - i) for i in range(k + 1)))


def holm(ps):
    ps = np.asarray(ps, float)
    if not len(ps):
        return ps
    o = np.argsort(ps)
    m = len(ps)
    adj = np.empty(m)
    run = 0.0
    for r, i in enumerate(o):
        run = max(run, (m - r) * ps[i])
        adj[i] = min(1.0, run)
    return adj


def tost(diffs, margin, rng):
    d = np.asarray([x for x in diffs if np.isfinite(x)])
    if len(d) < MIN_DAYS or not np.isfinite(margin):
        return None
    bs = rng.choice(d, size=(2000, len(d)), replace=True).mean(axis=1)
    lo, hi = np.quantile(bs, [0.05, 0.95])
    return {"mean": float(d.mean()), "ci90": [float(lo), float(hi)], "equivalent": bool(lo > -margin and hi < margin)}


# ------------------------------------------------------------------------------------------------------------------
# metrics


def _per_cell_day(days, fine, value_fn):
    """{(sym, era, cell): {date: value}} where value_fn(f, idx) returns a value for the entries idx of a cell-day."""
    out = defaultdict(dict)
    for (sym, date), f in days.items():
        keys = cell_key(f, fine)
        groups = defaultdict(list)
        for i, k in enumerate(keys):
            if f["keep"][i]:
                groups[k].append(i)
        for k, idx in groups.items():
            if len(idx) < MIN_N:
                continue
            v = value_fn(f, np.array(idx))
            if v is not None:
                out[(sym, era_of(date), k)][date] = v
    return out


def evaluate_r2r(cells, day_pass, ref_val, sim_val, tost_margin=True, rng=None):
    """Generic per (stock-era, cell): band from ref values, per-day pass; returns rows."""
    rows = []
    for (sym, era, c), dd in sorted(cells.items()):
        if len(dd) < MIN_DAYS:
            continue
        band = q90_pairs([ref_val(v) for v in dd.values()])
        if not np.isfinite(band):
            continue
        passes = [bool(day_pass(v, band)) for v in dd.values()]
        k, n = sum(passes), len(passes)
        row = {"symbol": sym, "era": era, "cell": list(map(int, c)), "name": cell_name(c), "days": n, "pass_days": k,
               "frac": k / n, "pass": k / n >= 0.9, "band": band, "p_binom": binom_p_low(k, n)}
        if tost_margin and rng is not None:
            row["tost"] = tost([sim_val(v) - ref_val(v) for v in dd.values()], band, rng)
        rows.append(row)
    return rows


def m_ex_01(days, fine, rng, kind="any", sim="sim"):
    out = {}
    for h in H:
        def val(f, idx, h=h):
            g = lambda r: float(np.mean(f[f"{r}_{kind}_{h:g}"][idx]))  # noqa: E731
            return {"strict": g("strict"), "exact": g("exact"), "upper": g("upper"), "sim": g(sim),
                    "touch": g("touch") if kind == "any" else np.nan, "through": g("through") if kind == "any" else np.nan,
                    "mbp1": g("mbp1"), "mbp2": g("mbp2"), "mbp3": g("mbp3"), "n": len(idx)}
        cells = _per_cell_day(days, fine, val)
        rows = evaluate_r2r(cells, lambda v, b: dist_to_interval(v["sim"], v["strict"], v["upper"]) <= b,
                            lambda v: v["exact"], lambda v: v["sim"], rng=rng)
        # pooled values for the tables
        for r in rows:
            dd = cells[(r["symbol"], r["era"], tuple(r["cell"]))]
            for k in ("strict", "exact", "upper", "sim", "touch", "through", "mbp1", "mbp2", "mbp3"):
                r[k] = float(np.nanmean([v[k] for v in dd.values()]))
            # naive rules through the same acceptance rule
            for nv in ("touch", "through", "mbp1", "mbp2", "mbp3"):
                if kind == "full" and nv in ("touch", "through"):
                    continue
                ps = [dist_to_interval(v[nv], v["strict"], v["upper"]) <= r["band"] for v in dd.values()]
                r[f"{nv}_frac"] = sum(ps) / len(ps)
        out[h] = rows
    return out


def m_ex_02(days, fine, rng):
    def val(f, idx):
        return {"sim": f["sim_surv"][idx].mean(axis=0), "exact": f["exact_surv"][idx].mean(axis=0)}
    cells = _per_cell_day(days, fine, val)
    rows = []
    for (sym, era, c), dd in sorted(cells.items()):
        if len(dd) < MIN_DAYS:
            continue
        ex = [v["exact"] for v in dd.values()]
        d = [float(np.mean((ex[i] - ex[j]) ** 2)) for i in range(len(ex)) for j in range(i + 1, len(ex))]
        band = float(np.quantile(d, 0.9))
        ds = [float(np.mean((v["sim"] - v["exact"]) ** 2)) for v in dd.values()]
        k = sum(x <= band for x in ds)
        rows.append({"symbol": sym, "era": era, "cell": list(map(int, c)), "name": cell_name(c), "days": len(ds),
                     "pass_days": int(k), "frac": k / len(ds), "pass": k / len(ds) >= 0.9, "band": band,
                     "dist": float(np.mean(ds)), "p_binom": binom_p_low(int(k), len(ds)),
                     "surv_sim": np.mean([v["sim"] for v in dd.values()], axis=0).round(4).tolist(),
                     "surv_exact": np.mean(ex, axis=0).round(4).tolist()})
    return rows


def m_ex_03(days, fine, rng):
    out = {}
    for h in (10.0, 60.0):
        def val(f, idx, h=h):
            idx = idx[f["q"][idx] > 100] if "q" in f else idx
            if len(idx) < MIN_N:
                return None
            return {"sim": f[f"sim_ratio_{h:g}"][idx].mean(axis=0), "exact": f[f"exact_ratio_{h:g}"][idx].mean(axis=0)}
        cells = _per_cell_day(days, fine, val)
        rows = []
        for (sym, era, c), dd in sorted(cells.items()):
            if c[1] == 0 or len(dd) < MIN_DAYS:
                continue
            ex = [v["exact"] for v in dd.values()]
            tv = lambda a, b: 0.5 * float(np.abs(a - b).sum())  # noqa: E731
            band = float(np.quantile([tv(ex[i], ex[j]) for i in range(len(ex)) for j in range(i + 1, len(ex))], 0.9))
            ds = [tv(v["sim"], v["exact"]) for v in dd.values()]
            k = sum(x <= band for x in ds)
            rows.append({"symbol": sym, "era": era, "cell": list(map(int, c)), "name": cell_name(c), "days": len(ds),
                         "pass_days": int(k), "frac": k / len(ds), "pass": k / len(ds) >= 0.9, "band": band,
                         "dist": float(np.mean(ds)), "p_binom": binom_p_low(int(k), len(ds)),
                         "ratio_sim": np.mean([v["sim"] for v in dd.values()], axis=0).round(4).tolist(),
                         "ratio_exact": np.mean(ex, axis=0).round(4).tolist()})
        out[h] = rows
    return out


def m_ex_04(days, fine, rng):
    def val(f, idx):
        idx = idx[(f["place"][idx] < 2) & (f["ahead0"][idx] > 0)]
        if len(idx) < MIN_N:
            return None
        s = np.array([np.nanmean(np.where(f[f"sim_adv_n_{h:g}"][idx] > 0, f[f"sim_adv_{h:g}"][idx], np.nan))
                      for h in H])
        e = np.array([np.nanmean(f[f"exact_adv_{h:g}"][idx]) for h in H])
        return {"sim": s, "exact": e}
    cells = _per_cell_day(days, fine, val)
    rows = []
    for (sym, era, c), dd in sorted(cells.items()):
        if c[0] == 2 or len(dd) < MIN_DAYS:
            continue
        ex = [v["exact"] for v in dd.values()]
        band = float(np.quantile([float(np.nanmean(np.abs(ex[i] - ex[j]))) for i in range(len(ex))
                                  for j in range(i + 1, len(ex))], 0.9))
        ds = [float(np.nanmean(np.abs(v["sim"] - v["exact"]))) for v in dd.values()]
        k = sum(x <= band for x in ds)
        rows.append({"symbol": sym, "era": era, "cell": list(map(int, c)), "name": cell_name(c), "days": len(ds),
                     "pass_days": int(k), "frac": k / len(ds), "pass": k / len(ds) >= 0.9, "band": band,
                     "dist": float(np.mean(ds)), "p_binom": binom_p_low(int(k), len(ds)),
                     "adv_sim": np.nanmean([v["sim"] for v in dd.values()], axis=0).round(4).tolist(),
                     "adv_exact": np.nanmean(ex, axis=0).round(4).tolist()})
    return rows


def _wq(x, w, qs):
    o = np.argsort(x)
    x, w = x[o], w[o]
    c = (np.cumsum(w) - 0.5 * w) / w.sum()
    return np.interp(qs, c, x)


def w1(xa, wa, xb, wb):
    qs = np.linspace(0.01, 0.99, 99)
    return float(np.mean(np.abs(_wq(xa, wa, qs) - _wq(xb, wb, qs))))


def m_ex_05(days, fine, rng):
    out = {}
    for h in H:
        def val(f, idx, h=h):
            r = f["mk_ref"][h][idx]
            r = r[np.isfinite(r)]
            ent, v = f["mk_sim"][h]
            sel = np.isin(ent, idx) & np.isfinite(v)
            if len(r) < MIN_N or sel.sum() < MIN_N:
                return None
            return {"ref": r, "sim": v[sel], "w": 1.0 / f["nseeds"][ent[sel]]}
        cells = _per_cell_day(days, fine, val)
        rows = []
        for (sym, era, c), dd in sorted(cells.items()):
            if len(dd) < MIN_DAYS:
                continue
            rs = [v["ref"] for v in dd.values()]
            band = float(np.quantile([w1(rs[i], np.ones(len(rs[i])), rs[j], np.ones(len(rs[j])))
                                      for i in range(len(rs)) for j in range(i + 1, len(rs))], 0.9))
            ds = [w1(v["sim"], v["w"], v["ref"], np.ones(len(v["ref"]))) for v in dd.values()]
            k = sum(x <= band for x in ds)
            rows.append({"symbol": sym, "era": era, "cell": list(map(int, c)), "name": cell_name(c), "days": len(ds),
                         "pass_days": int(k), "frac": k / len(ds), "pass": k / len(ds) >= 0.9, "band": band,
                         "dist": float(np.mean(ds)), "p_binom": binom_p_low(int(k), len(ds)),
                         "mean_ref": float(np.mean(np.concatenate(rs))),
                         "mean_sim": float(np.average(np.concatenate([v["sim"] for v in dd.values()]),
                                                      weights=np.concatenate([v["w"] for v in dd.values()])))})
        out[h] = rows
    return out


def latency_table(days):
    """M-EX-08: P(any fill ≤ h) by entry latency, join orders, pooled per stock-era."""
    acc = defaultdict(lambda: defaultdict(list))
    for (sym, date), f in days.items():
        for li in range(3):
            m = f["keep"] & (f["lat_idx"] == li) & (f["place"] == 0)
            if m.sum() < MIN_N:
                continue
            for h in H:
                acc[(sym, era_of(date))][(li, h)].append(
                    (float(np.mean(f[f"exact_any_{h:g}"][m])), float(np.mean(f[f"sim_any_{h:g}"][m]))))
    rows = []
    for (sym, era), d in sorted(acc.items()):
        for (li, h), v in sorted(d.items()):
            v = np.array(v)
            rows.append({"symbol": sym, "era": era, "latency_ns": (0, 50_000, 1_000_000)[li], "h": h,
                         "exact": float(v[:, 0].mean()), "sim": float(v[:, 1].mean()), "days": len(v)})
    return rows


def e4_tables(metas):
    """Per stock-era and size bucket: real vs simulated walk-the-book cost, levels, hidden share, post-trade drift;
    day pass if |sim − real| ≤ q90 of real day-pair differences."""
    acc = defaultdict(lambda: defaultdict(list))
    for (sym, date), m in metas.items():
        r = np.array(m["e4_real"]).reshape(5, 10)
        s = np.array(m["e4_sim"]).reshape(5, 10)
        for b in range(5):
            acc[(sym, era_of(date))][b].append((r[b], s[b]))
    rows = []
    for (sym, era), d in sorted(acc.items()):
        for b, v in sorted(d.items()):
            def stats(x):
                n = x[0]
                return {"n": float(n), "cost": x[1] / n if n else np.nan, "levels": x[3] / n if n else np.nan,
                        "hidden": x[5] / x[4] if x[4] else np.nan, "post1": x[6] / x[7] if x[7] else np.nan,
                        "post10": x[8] / x[9] if x[9] else np.nan}
            rs = [stats(x[0]) for x in v]
            ss = [stats(x[1]) for x in v]
            row = {"symbol": sym, "era": era, "bucket": b, "days": len(v)}
            for k in ("cost", "levels", "hidden", "post1"):
                rv = [x[k] for x in rs]
                sv = [x[k] for x in ss]
                band = q90_pairs(rv)
                ok = [abs(a - b_) <= band for a, b_ in zip(sv, rv) if np.isfinite(a) and np.isfinite(b_)]
                row[k] = {"real": float(np.nanmean(rv)), "sim": float(np.nanmean(sv)), "band": band,
                          "frac": (sum(ok) / len(ok)) if ok else np.nan}
            row["n_real"] = float(np.sum([x["n"] for x in rs]))
            row["n_sim"] = float(np.sum([x["n"] for x in ss]))
            rows.append(row)
    return rows


def summarise(rows_by):
    """Counts of cells × h passing (as written), by Q index; and Holm over all tests."""
    out = {}
    for name, rows in rows_by.items():
        byq = defaultdict(lambda: [0, 0])
        for r in rows:
            q = r["cell"][1]
            byq[q][0] += int(r["pass"])
            byq[q][1] += 1
        out[name] = {QNAMES[q]: {"pass": v[0], "cells": v[1], "frac": v[0] / v[1] if v[1] else np.nan}
                     for q, v in sorted(byq.items())}
    return out


def analyze(raw: Path, out: Path) -> None:
    rng = np.random.default_rng(20261209)
    res = {"definitions": __doc__, "arms": {}}
    md = ["# EXP-5 results (generated by mscl_v2.exp.exp5_analysis)", ""]
    for arm in ("main", "bg"):
        loaded, missing = load_arm(raw, arm)
        if not loaded:
            res["arms"][arm] = {"stock_days": 0, "missing": missing}
            continue
        days, metas = {}, {}
        for k, (E, cE, R, cR, m) in loaded.items():
            f = entry_frame(E, cE, R, cR)
            f["q"] = E[:, cE["q"]]
            days[k], metas[k] = f, m
        assign_cells(days)
        A = {"stock_days": len(days), "missing": missing,
             "runs": int(sum(m["n_runs"] for m in metas.values())),
             "failed_runs": int(sum(m["failed_runs"] for m in metas.values())),
             "cpu_hours": float(sum(m["sim_s"] * m.get("procs", 1) for m in metas.values()) / 3600),
             "entries": int(sum(f["keep"].sum() for f in days.values())),
             "dropped_crossed": int(sum((~f["keep"]).sum() for f in days.values()))}
        tests = {}
        for fine in (True, False):
            lvl = "fine" if fine else "coarse"
            t01a = m_ex_01(days, fine, rng, "any")
            t01f = m_ex_01(days, fine, rng, "full")
            tests[lvl] = {"M-EX-01 any": [r | {"h": h} for h, rows in t01a.items() for r in rows],
                          "M-EX-01 full": [r | {"h": h} for h, rows in t01f.items() for r in rows]}
            if arm == "main":
                tests[lvl]["M-EX-02"] = m_ex_02(days, fine, rng)
                tests[lvl]["M-EX-03"] = [r | {"h": h} for h, rows in m_ex_03(days, fine, rng).items() for r in rows]
                tests[lvl]["M-EX-04"] = m_ex_04(days, fine, rng)
                tests[lvl]["M-EX-05"] = [r | {"h": h} for h, rows in m_ex_05(days, fine, rng).items() for r in rows]
            # Holm within M-EX (all cells × h of all metrics of this level)
            allp = [(name, i, r["p_binom"]) for name, rows in tests[lvl].items() for i, r in enumerate(rows)]
            adj = holm([p for _, _, p in allp])
            for (name, i, _), a in zip(allp, adj):
                tests[lvl][name][i]["p_holm"] = float(a)
                tests[lvl][name][i]["rejected_holm"] = bool(a < 0.05)
            A[f"summary_{lvl}"] = summarise(tests[lvl])
            A[f"holm_rejections_{lvl}"] = {n: int(sum(r["rejected_holm"] for r in rows)) for n, rows in tests[lvl].items()}
        A["tests"] = tests
        if arm == "main":
            A["latency"] = latency_table(days)
            A["e4"] = e4_tables(metas)
        res["arms"][arm] = A
        md += [f"## Arm {arm}: {len(days)} stock-days, {A['runs']} runs ({A['failed_runs']} failed), "
               f"{A['entries']} entries ({A['dropped_crossed']} dropped), {A['cpu_hours']:.0f} CPU-h", ""]
        if missing:
            md += [f"Incomplete: {', '.join(missing)}", ""]
        for lvl in ("fine", "coarse"):
            md += [f"### Cells × horizons passing (≥ 90 % of days), {lvl} cells", "",
                   "| Metric | " + " | ".join(QNAMES) + " | Holm rejections |", "|---|---|---|---|---|"]
            for name, byq in A[f"summary_{lvl}"].items():
                cells = [f"{byq[q]['pass']} / {byq[q]['cells']}" if q in byq else "–" for q in QNAMES]
                md.append(f"| {name} | " + " | ".join(cells) + f" | {A[f'holm_rejections_{lvl}'][name]} |")
            md.append("")
    out.write_text(json.dumps(_clean(res)) + "\n")
    out.with_suffix(".md").write_text("\n".join(md) + "\n")
    print("\n".join(md))


def _clean(x):
    if isinstance(x, dict):
        return {str(k): _clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_clean(v) for v in x]
    if isinstance(x, np.ndarray):
        return _clean(x.tolist())
    if isinstance(x, (np.floating, float)):
        return None if not np.isfinite(x) else float(x)
    if isinstance(x, (np.integer,)):
        return int(x)
    if isinstance(x, np.bool_):
        return bool(x)
    return x
