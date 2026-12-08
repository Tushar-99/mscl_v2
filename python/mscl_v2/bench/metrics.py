"""Benchmark metrics (`benchmark_metrics.md`), first set: the Tier A book-state and order-flow metrics computable from
the flow tables, plus four Tier B order-flow metrics. Real and simulated units go through the same functions.

`unit_stats(unit, edges)` computes the statistic F(unit) of every metric; `distance(metric, Fa, Fb)` the distance
d(F(a), F(b)) of `benchmark_metrics.md` (shared conventions). Conventions fixed here (development version, Stage 7
increment 1; frozen before any confirmation run):

* Units are windows [t0, t1) (D-D: 09:45–15:45). Book-state metrics use the 100-ms grid (time-weighted); order-flow
  metrics use the flow rows (event-weighted).
* W1 is standardised by the IQR of the two samples pooled (SD, then 1, as fallbacks), so d(a, b) = d(b, a) and real-
  to-real and simulated-to-real distances use one rule. W1 is computed from 1,000 quantiles.
* Conditional distributions (by spread, queue or depth bin) are compared by total variation per bin; bins with fewer
  than `MIN_N` events in either unit are skipped; the distance is the mean over the remaining bins weighted by the
  pooled counts. No remaining bin → NaN ("insufficient data", never a pass).
* Bin edges that depend on the stock (queue-size and depth terciles) come from the stock's pooled real units
  (`stock_edges`) and are the same for every unit of the stock.
"""

from __future__ import annotations

import numpy as np

from .tables import ADD, CANCEL, END_CANCEL, END_REPLACE, MKT, NS, PCANCEL, TICK, Unit

MIN_N = 200
SPREAD_MAX = 30  # spread pmf support 1 … 30 ticks (≥ 30 pooled)
SHAPE = 20
OFF_LO, OFF_HI = -10, 20  # ADD offsets clipped (tails pooled)
SPREAD_BINS = [(1, 1), (2, 2), (3, 4), (5, 9), (10, 10**9)]
U_BINS = 10
SIZE_ATOMS = [1, 10, 40, 50, 100, 200, 300, 500, 1000]
AGE_GRID = np.logspace(-6, np.log10(3600), 60)  # seconds
SIGN_LAGS = np.unique(np.round(np.logspace(0, 3, 13)).astype(int))  # M-TM-02: 1, 2, 3, 6, 10, 18, … 1,000 trades

# (metric id, tier, short name)
METRICS = [
    ("M-BS-01", "A", "spread distribution by time of day"),
    ("M-BS-02", "A", "L1 queue size (log1p), each side"),
    ("M-BS-03", "A", "book shape d = 0…19 ticks"),
    ("M-BS-04", "A", "L1 imbalance"),
    ("M-BS-10", "A", "share of time with an empty side"),
    ("M-OF-05", "A/B", "ADD placement offset by spread bin"),
    ("M-OF-07", "A", "cancel queue-position profile at the best"),
    ("M-OF-11", "A", "sweep profile by opposite depth"),
    ("M-OF-01", "B", "event rates by type, side, 5-min bin"),
    ("M-OF-01s", "B", "intraday shape of event rates (each unit's rates over its own mean)"),
    ("M-OF-03", "B", "inter-arrival times (log10 s)"),
    ("M-OF-04", "B", "ADD and MKT size distributions"),
    ("M-OF-06", "B", "cancellation-lifetime survival (KM)"),
    ("M-TM-02", "B", "trade-sign autocorrelation, lags 1 … 1,000 trades"),
]

NS_MIN = 60 * NS
TOD_EDGES = [35_100 * NS, 37_800 * NS, 54_000 * NS, 56_700 * NS]  # 09:45, 10:30, 15:00, 15:45


# ---------------------------------------------------------------------------------------------- helpers


def _hist(x: np.ndarray, n: int) -> np.ndarray:
    return np.bincount(x.astype(np.int64), minlength=n)[:n].astype(float)


def _tv(a: np.ndarray, b: np.ndarray) -> float:
    sa, sb = a.sum(), b.sum()
    if sa == 0 or sb == 0:
        return float("nan")
    return 0.5 * float(np.abs(a / sa - b / sb).sum())


def _tv_binned(a: np.ndarray, b: np.ndarray) -> float:
    """a, b: [bins, categories] counts. Weighted mean TV over bins with ≥ MIN_N events in both."""
    num = den = 0.0
    for i in range(a.shape[0]):
        na, nb = a[i].sum(), b[i].sum()
        if na < MIN_N or nb < MIN_N:
            continue
        w = na + nb
        num += w * _tv(a[i], b[i])
        den += w
    return num / den if den else float("nan")


_QL = (np.arange(1000) + 0.5) / 1000


def _qs(x: np.ndarray) -> np.ndarray:
    return np.quantile(x, _QL) if len(x) else np.full(len(_QL), np.nan)


def _w1_std(qa: np.ndarray, qb: np.ndarray, scale: float) -> float:
    if not (np.isfinite(qa).all() and np.isfinite(qb).all()):
        return float("nan")
    return float(np.mean(np.abs(qa - qb)) / scale)


def _scale(qa: np.ndarray, qb: np.ndarray) -> float:
    q = np.concatenate([qa, qb])
    iqr = np.quantile(q, 0.75) - np.quantile(q, 0.25)
    if iqr > 0:
        return float(iqr)
    sd = float(np.std(q))
    return sd if sd > 0 else 1.0


def _bin_of(x: np.ndarray, edges: list[float]) -> np.ndarray:
    return np.searchsorted(np.asarray(edges), x, side="right")


def _km(t: np.ndarray, event: np.ndarray, grid: np.ndarray) -> np.ndarray:
    """Kaplan–Meier survival on `grid` (right-continuous) from times t and event indicators."""
    if len(t) == 0:
        return np.full(len(grid), np.nan)
    o = np.argsort(t, kind="stable")
    t, e = t[o], event[o].astype(float)
    n = len(t)
    at_risk = n - np.arange(n)
    # group ties: survival multiplies (1 - d/n) at each distinct time
    uniq, first = np.unique(t, return_index=True)
    d = np.add.reduceat(e, first)
    s = np.cumprod(1.0 - d / at_risk[first])
    idx = np.searchsorted(uniq, grid, side="right") - 1
    return np.where(idx >= 0, s[np.clip(idx, 0, None)], 1.0)


# ---------------------------------------------------------------------------------------------- statistics


def stock_edges(units: list[Unit]) -> dict:
    """Stock-specific bin edges from pooled real units: terciles of the level size of cancels at the best (M-OF-07)
    and of the opposite L1 queue before aggressor groups (M-OF-11)."""
    lv, opp = [], []
    for u in units:
        f = u.flow
        c = ((f["kind"] == CANCEL) | (f["kind"] == PCANCEL)) & (f["off"] == 0) & np.isfinite(f["level"])
        lv.append(f["level"][c])
        m = (f["kind"] == MKT) & (f["side"] != 0)
        opp.append(np.where(f["side"][m] > 0, f["qa"][m], f["qb"][m]))
    lv, opp = np.concatenate(lv), np.concatenate(opp)
    return {
        "of07_level": np.quantile(lv, [1 / 3, 2 / 3]).tolist() if len(lv) else [0.0, 0.0],
        "of11_opp": np.quantile(opp, [1 / 3, 2 / 3]).tolist() if len(opp) else [0.0, 0.0],
    }


def _size_cat(q: np.ndarray) -> np.ndarray:
    """Size categories: the atoms, then log-decade buckets for the other sizes."""
    cat = np.full(len(q), -1)
    for i, a in enumerate(SIZE_ATOMS):
        cat[q == a] = i
    other = cat < 0
    dec = np.clip(np.floor(np.log10(np.maximum(q[other], 1))).astype(int), 0, 4)
    cat[other] = len(SIZE_ATOMS) + dec
    return cat


def unit_stats(u: Unit, edges: dict) -> dict:
    F: dict = {"secs": u.secs}
    g = u.grid
    bid, ask = g["bid"].astype(float), g["ask"].astype(float)
    two = np.isfinite(bid) & np.isfinite(ask)
    F["bs10"] = float(np.mean(~two)) if len(bid) else float("nan")
    sp = np.clip(np.round((ask[two] - bid[two]) / TICK), 0, SPREAD_MAX).astype(int)
    tod = _bin_of(g["ts"][two], TOD_EDGES[1:-1])
    F["bs01"] = np.stack([_hist(sp[tod == k], SPREAD_MAX + 1) for k in range(3)])
    vb0, va0 = g["vb0"][two].astype(float), g["va0"][two].astype(float)
    F["bs02"] = (_qs(np.log1p(vb0)), _qs(np.log1p(va0)))
    vb = np.stack([g[f"vb{d}"][two] for d in range(SHAPE)]).astype(float)
    va = np.stack([g[f"va{d}"][two] for d in range(SHAPE)]).astype(float)
    F["bs03"] = np.concatenate([vb.mean(axis=1), va.mean(axis=1)]) if two.any() else np.full(2 * SHAPE, np.nan)
    with np.errstate(invalid="ignore"):
        imb = (vb0 - va0) / (vb0 + va0)
    F["bs04"] = _qs(imb[np.isfinite(imb)])

    f = u.flow
    kind, side = f["kind"], f["side"]
    fb, fa = f["bid"], f["ask"]
    ftwo = np.isfinite(fb) & np.isfinite(fa)
    fsp = np.where(ftwo, (fa - fb) / TICK, np.nan)
    # M-OF-05: ADD offsets by spread bin
    m = (kind == ADD) & ftwo & np.isfinite(f["off"])
    off = np.clip(f["off"][m], OFF_LO, OFF_HI).astype(int) - OFF_LO
    sb = np.full(m.sum(), -1)
    for i, (lo, hi) in enumerate(SPREAD_BINS):
        sb[(fsp[m] >= lo) & (fsp[m] <= hi)] = i
    F["of05"] = np.stack([_hist(off[sb == i], OFF_HI - OFF_LO + 1) for i in range(len(SPREAD_BINS))])
    # M-OF-07: relative queue position of cancels at the best, by level-size tercile
    c = ((kind == CANCEL) | (kind == PCANCEL)) & (f["off"] == 0) & np.isfinite(f["level"]) & (f["level"] > 0)
    uu = np.clip((f["ahead"][c] / f["level"][c] * U_BINS).astype(int), 0, U_BINS - 1)
    lb = _bin_of(f["level"][c], edges["of07_level"])
    F["of07"] = np.stack([_hist(uu[lb == i], U_BINS) for i in range(3)])
    # M-OF-11: levels consumed by aggressor groups, by opposite L1 depth tercile
    mk = (kind == MKT) & (side != 0)
    lev = np.clip(f["levels"][mk], 0, 4).astype(int)
    opp = np.where(side[mk] > 0, f["qa"][mk], f["qb"][mk]).astype(float)
    ob = _bin_of(opp, edges["of11_opp"])
    F["of11"] = np.stack([_hist(lev[ob == i], 5) for i in range(3)])
    # M-OF-01: counts per (type, side, 5-min bin) per second
    nb = max(int(np.ceil((u.t1 - u.t0) / (5 * NS_MIN))), 1)
    tb = np.clip(((f["ts"] - u.t0) // (5 * NS_MIN)).astype(int), 0, nb - 1)
    rates = []
    for k in (ADD, CANCEL, MKT):
        for s in (1, -1):
            sel = (kind == k) & (side == s)
            rates.append(np.bincount(tb[sel], minlength=nb)[:nb] / 300.0)
    F["of01"] = np.log1p(np.array(rates))
    # M-OF-01s: the shape only (Stage 7 increment 2): log of each bin's count over the unit's mean count per bin, per
    # (type, side), with 0.5 added to both, so a model without seasonality cannot pass on the level alone
    cnt = np.array(rates) * 300.0
    F["of01s"] = np.log((cnt + 0.5) / (cnt.mean(axis=1, keepdims=True) + 0.5))
    # M-OF-03: inter-arrival times of all rows (1 ns floor)
    ts = np.sort(f["ts"])
    gaps = np.maximum(np.diff(ts), 1) / NS
    F["of03"] = _qs(np.log10(gaps))
    # M-OF-04: sizes
    F["of04"] = np.stack(
        [_hist(_size_cat(f["qty"][kind == ADD]), len(SIZE_ATOMS) + 5), _hist(_size_cat(f["qty"][mk]), len(SIZE_ATOMS) + 5)]
    )
    # M-OF-06: cancellation lifetimes (cancel or replace = event; execution or end = censored)
    o = u.orders
    age = (o["end_ts"] - o["birth"]) / NS
    ev = (o["end"] == END_CANCEL) | (o["end"] == END_REPLACE)
    F["of06"] = _km(age, ev, AGE_GRID)
    F["fleeting"] = [float(1 - _km(age, ev, np.array([h]))[0]) for h in (1e-3, 1e-2, 1.0)]
    # M-TM-02: autocorrelation of the signs of the aggressor groups (side known) at SIGN_LAGS
    F["tm02"] = sign_acf(side[mk].astype(float))
    return F


def sign_acf(e: np.ndarray) -> np.ndarray:
    """C(ℓ) = corr(ε_t, ε_{t+ℓ}) of a sign sequence at SIGN_LAGS (NaN where the sequence is too short)."""
    out = np.full(len(SIGN_LAGS), np.nan)
    if len(e) < 3:
        return out
    x = e - e.mean()
    v = float((x * x).mean())
    if v <= 0:
        return out
    for i, lag in enumerate(SIGN_LAGS):
        if lag < len(x):
            out[i] = float((x[:-lag] * x[lag:]).mean() / v)
    return out


def merge(stats: list[dict]) -> dict:
    """Average several simulated units of the same (stock, day) window (seeds): counts are summed, quantile
    functions, curves and shares averaged."""
    if len(stats) == 1:
        return stats[0]
    out: dict = {}
    for k, v in stats[0].items():
        vals = [s[k] for s in stats]
        if k in ("bs01", "of05", "of07", "of11", "of04"):
            out[k] = np.sum(vals, axis=0)
        elif k == "bs02":
            out[k] = (np.mean([x[0] for x in vals], axis=0), np.mean([x[1] for x in vals], axis=0))
        else:
            out[k] = np.mean(np.array(vals, dtype=float), axis=0)
    return out


# ---------------------------------------------------------------------------------------------- distances


def distance(metric: str, a: dict, b: dict) -> float:
    if metric == "M-BS-01":
        ds = [_tv(a["bs01"][k], b["bs01"][k]) for k in range(3)]
        return float(np.nanmean(ds)) if np.isfinite(ds).any() else float("nan")
    if metric == "M-BS-02":
        return 0.5 * sum(_w1_std(a["bs02"][s], b["bs02"][s], _scale(a["bs02"][s], b["bs02"][s])) for s in (0, 1))
    if metric == "M-BS-03":
        return float(np.mean((np.log1p(a["bs03"]) - np.log1p(b["bs03"])) ** 2))
    if metric == "M-BS-04":
        return _w1_std(a["bs04"], b["bs04"], _scale(a["bs04"], b["bs04"]))
    if metric == "M-BS-10":
        return abs(a["bs10"] - b["bs10"])
    if metric == "M-OF-05":
        return _tv_binned(a["of05"], b["of05"])
    if metric == "M-OF-07":
        return _tv_binned(a["of07"], b["of07"])
    if metric == "M-OF-11":
        return _tv_binned(a["of11"], b["of11"])
    if metric == "M-OF-01":
        n = min(a["of01"].shape[1], b["of01"].shape[1])
        return float(np.sqrt(np.mean((a["of01"][:, :n] - b["of01"][:, :n]) ** 2)))
    if metric == "M-OF-01s":
        n = min(a["of01s"].shape[1], b["of01s"].shape[1])
        return float(np.sqrt(np.mean((a["of01s"][:, :n] - b["of01s"][:, :n]) ** 2)))
    if metric == "M-OF-03":
        return _w1_std(a["of03"], b["of03"], _scale(a["of03"], b["of03"]))
    if metric == "M-OF-04":
        return 0.5 * (_tv(a["of04"][0], b["of04"][0]) + _tv(a["of04"][1], b["of04"][1]))
    if metric == "M-OF-06":
        return float(np.mean((a["of06"] - b["of06"]) ** 2))
    if metric == "M-TM-02":
        if "tm02" not in a or "tm02" not in b:
            return float("nan")  # statistics from before the metric existed
        d = a["tm02"] - b["tm02"]
        return float(np.sqrt(np.nanmean(d * d))) if np.isfinite(d).any() else float("nan")
    raise KeyError(metric)


def sim_distance(metric: str, sim: dict, real: dict) -> float:
    """Distance of a simulated unit from its real unit. M-BS-10 is one-sided: more empty-side time than the real
    day counts, less does not (`benchmark_metrics.md`)."""
    if metric == "M-BS-10":
        return max(0.0, sim["bs10"] - real["bs10"])
    return distance(metric, sim, real)
