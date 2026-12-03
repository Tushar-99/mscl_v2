"""Estimator of M1, the order-level queue-reactive baseline (`crates/mscl-flow/src/m1.rs`, `order_flow_models.md` §5
"M1 as implemented"), from flow tables. Real and simulated units go through the same code.

Per unit (stock-day window) `day_stats` reduces the tables to sufficient statistics; `fit` pools them over days:

* **State cells** (`bins`): spread bin × bid-queue quintile × ask-queue quintile. Per stock and era, the queue edges
  are time-weighted quintiles of the displayed L1 queue and the spread edges time-weighted sextiles of the spread in
  ticks (duplicates dropped, so a large-tick stock gets bins 1 and ≥ 2), plus a bin for a side empty.
* **Seasonality × queue-reactive baselines** (`parameter_estimation.md` §2–3). For ADD (displayed, not a replace leg,
  of the population, inside the offset support) and MKT (aggressor side known), per side,
  E N(d, c, b) = μ(c) s(b) T(d, c, b): T is the exact occupation time of state cell c in 5-min bin b on day d (the
  flow rows carry the state before every book change), s(b) the seasonality (mean 1). Fitted by iterative
  proportional fitting (the Poisson MLE) pooled over days. **No day effects**: with a day effect u(d), days that
  occupy different cells (AMD 2025–26: spreads of 4–9 ticks in Dec 2025, ≥ 10 in May–Jun 2026) confound u(d) with
  μ(c), and the simulated average day (u = 1) matches neither group (`reports/stage7_increment2.md`). Cells with
  < 60 s exposure or < 50 events are merged with a neighbour first (far queue, then near queue, then spread); merges
  are logged.
* **ADD offsets** from the same-side best: categorical on [OFF_LO, D1], truncated at each add to the non-crossing
  values δ ≥ 1 − spread; MLE by the fixed point p(δ) ∝ n(δ) / Σ_s N_s 1{δ ≥ 1 − s} / Z_s (Z_s the mass inside the
  truncation). D1 covers 99.5 % of the adds.
* **Sizes** (empirical), **MKT walk** k = levels consumed − 1 (0 for hidden-only groups).
* **Replace marks**: probability per side (replace legs / cancels of the population), price change Δ (ticks, + = more
  aggressive) by the same truncated MLE (Δ ≤ ticks to the opposite best − 1), same-size share.
* **Cancellation C2**: additive competing risks on the population's orders, h = h_P(age bin | side, birth class) +
  h_R(drift bucket | side), h_R = 0 at drift 0. Sufficient statistics: cancels by (class, age bin, drift bucket), the
  planned exposure by (class, age bin) from the order lifetimes, the reactive exposure by drift from the observer.
  EM over the latent cause (π = h_P / (h_P + h_R)); both M-steps are counts / exposure.
* **Hidden adds** (first pass; increment 4 calibrates by simulated moments, eq. 9): placement j ticks inside the
  same-side best from the hidden executions (mixed groups and hidden-only groups at the touch → j = 0; hidden-only
  groups strictly inside → j); rate = hidden volume executed / (mean size × Σ_j w_j × executed share of displayed
  orders born at −j); sizes = the displayed add sizes (AS-32). Hidden executions at the exact midpoint (side unknown,
  AS-30) are not targeted (midpoint pegs, GAP-8).

`heldout_ll` compares M1 with M0 on a held-out day, component by component, on common event sets (see its docstring).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from ..bench.tables import ADD, CANCEL, END_CANCEL, END_REPLACE, MKT, NS, T_0945, TICK, Unit
from .m0 import code_identity

# ---------------------------------------------------------------------------------------------- design constants

Q_BINS = 5
N_SPREAD_Q = 6  # spread sextiles
SEASON_FROM, SEASON_STEP, N_SEASON = T_0945, 300 * NS, 72
OFF_LO, OFF_HI = -49, 200  # offset support stored per day; the fit uses [OFF_LO, D1]
S_CAP = 1 - OFF_LO  # spreads ≥ S_CAP truncate nothing inside the support
MAX_DIST = 200
AGE_EDGES = np.concatenate([[0.0], 10.0 ** (np.arange(-24, 19) / 4.0)])  # 0, 1 µs … 10^4.5 s
AGE_EDGES_NS = np.round(AGE_EDGES * NS).astype(np.int64)
N_AGE = len(AGE_EDGES)
BIRTH_EDGES = [0, 1, 2, 5, 20]  # δ < 0 inside, 0, 1, 2–4, 5–19, ≥ 20
N_BIRTH = len(BIRTH_EDGES) + 1
N_CLASS = 2 * N_BIRTH
DRIFT_EDGES = [-1, 0, 1, 2, 4]  # ≤ −2, −1, 0 (no reactive hazard), 1, 2–3, ≥ 4
N_DRIFT = len(DRIFT_EDGES) + 1
ANCHOR = int(np.searchsorted(DRIFT_EDGES, 0, side="right"))
DRIFT_MAX = 20  # observer histogram ±20
WALK_MAX = 10
DP_LO, DP_HI = -20, 20
H_MAX = 6  # hidden placement j = 0 … H_MAX − 1
MIN_EXPOSURE, MIN_EVENTS = 60.0, 50
QGRID = np.unique(np.round(np.logspace(0, 7, 400)).astype(np.int64))  # queue-occupation histogram grid (shares)


def n_spread(bins: dict) -> int:
    """Spread bins incl. the one for a side empty."""
    return len(bins["spread"]) + 2


def n_cells(bins: dict) -> int:
    return n_spread(bins) * Q_BINS * Q_BINS


def spread_bin(s: np.ndarray, spread_edges: list[int]) -> np.ndarray:
    """Spread in ticks (NaN = a side empty) → bin, as `m1::spread_bin`."""
    out = np.full(len(s), len(spread_edges) + 1)
    f = np.isfinite(s)
    out[f] = np.searchsorted(np.asarray(spread_edges), s[f], side="right")
    return out


def cells(f: dict, bins: dict) -> np.ndarray:
    qe = np.asarray(bins["queue"])
    sp = (f["ask"] - f["bid"]) / TICK
    qb = np.searchsorted(qe, f["qb"], side="right")
    qa = np.searchsorted(qe, f["qa"], side="right")
    return spread_bin(sp, bins["spread"]) * Q_BINS * Q_BINS + qb * Q_BINS + qa


def season_bin(ts: np.ndarray) -> np.ndarray:
    return np.clip((ts - SEASON_FROM) // SEASON_STEP, 0, N_SEASON - 1).astype(int)


def birth_class(off: np.ndarray, repl: np.ndarray) -> np.ndarray:
    o = np.where(np.isfinite(off), off, -1)
    return np.searchsorted(BIRTH_EDGES, o, side="right") + N_BIRTH * repl.astype(int)


def drift_bucket(d: np.ndarray) -> np.ndarray:
    return np.searchsorted(DRIFT_EDGES, d, side="right")


def age_bin(age_ns: np.ndarray) -> np.ndarray:
    """Left-continuous: an end exactly at an edge belongs to the bin before it (where its exposure is)."""
    return np.clip(np.searchsorted(AGE_EDGES_NS, age_ns, side="left") - 1, 0, N_AGE - 1)


# ---------------------------------------------------------------------------------------------- per-day statistics


def queue_occupation(u: Unit) -> np.ndarray:
    """Seconds with the displayed L1 queue (either side) in each QGRID bin: the input of the stock's queue edges."""
    f = u.flow
    ts = f["ts"]
    dt = np.diff(np.concatenate([[u.t0], ts])).astype(float) / NS
    h = np.zeros(len(QGRID) + 1)
    for q in (f["qb"], f["qa"]):
        np.add.at(h, np.searchsorted(QGRID, q, side="right"), dt)
    return h


def spread_occupation(u: Unit) -> np.ndarray:
    """Seconds with the spread at s ticks (index s; last = ≥), from the observer's exact exposure."""
    return np.asarray(u.summary["exposure"]["spread"], dtype=float)


def spread_edges_from(hists: list[np.ndarray]) -> list[int]:
    """Time-weighted sextiles of the spread: edge k = the smallest spread s ≥ 2 with a share ≥ k/6 of two-sided time
    below s; duplicates dropped."""
    h = np.sum(hists, axis=0)
    below = np.cumsum(h) / h.sum()  # below[s] = share with spread ≤ s
    out: list[int] = []
    for k in range(1, N_SPREAD_Q):
        s = int(np.searchsorted(below, k / N_SPREAD_Q)) + 1  # share(< s) = below[s − 1] ≥ k/6
        s = max(s, 2)
        if not out or s > out[-1]:
            out.append(s)
    return out


def bins_from(units_q: list[np.ndarray], units_s: list[np.ndarray]) -> dict:
    return {"queue": queue_edges_from(units_q), "spread": spread_edges_from(units_s)}


def queue_edges_from(hists: list[np.ndarray]) -> list[int]:
    """Time-weighted quintiles of the L1 queue, pooled over days and both sides, as strictly ascending integers."""
    h = np.sum(hists, axis=0)
    c = np.cumsum(h) / h.sum()
    lo = np.concatenate([[0], QGRID])
    e = [int(lo[np.searchsorted(c, q)]) for q in np.arange(1, Q_BINS) / Q_BINS]
    out: list[int] = []
    for x in e:
        out.append(max(x, out[-1] + 1) if out else max(x, 1))
    return out


@dataclass
class DayStatsM1:
    name: str
    secs: float
    T: np.ndarray  # [cell, season bin] occupation seconds
    N_add: np.ndarray  # [side, cell, bin]
    N_mkt: np.ndarray
    off: np.ndarray  # [side, spread 1…S_CAP (index s − 1), δ − OFF_LO] non-replace population adds
    add_sizes: tuple  # (values, counts)
    mkt_sizes: tuple
    walk: np.ndarray  # [WALK_MAX + 1]
    repl: np.ndarray  # [side, 3]: cancels, replaces, same size
    dp: np.ndarray  # [side, dmax index 0…(DP_HI − DP_LO + 1), Δ − DP_LO]; dmax index DP_HI − DP_LO + 1 = unbounded
    Nc: np.ndarray  # [side, class, age bin, drift bucket]
    EP: np.ndarray  # [side, class, age bin]
    ER: np.ndarray  # [side, drift bucket]
    hid: dict
    m0c: dict  # statistics of the common-event-set M0 (held-out comparison)
    rows_per_bin: np.ndarray  # all rows per season bin (reference rate)
    dropped: dict = field(default_factory=dict)
    input_sha256: str | None = None


def _occupation(u: Unit, cell: np.ndarray, nc: int) -> np.ndarray:
    """T[cell, bin]: the state before row k holds over (t_{k−1}, t_k]; the interval after the last row (to t1) gets
    the last row's state (sub-millisecond on real days). Intervals are split at season-bin edges."""
    ts = u.flow["ts"].astype(np.int64)
    a = np.concatenate([[u.t0], ts])
    b = np.concatenate([ts, [u.t1]])
    c = np.concatenate([cell, cell[-1:]]) if len(cell) else np.array([0])
    T = np.zeros((nc, N_SEASON))
    ba, bb = season_bin(a), season_bin(np.maximum(b - 1, a))
    same = ba == bb
    np.add.at(T, (c[same], ba[same]), (b[same] - a[same]) / NS)
    for i in np.where(~same)[0]:
        lo = a[i]
        while lo < b[i]:
            j = season_bin(np.array([lo]))[0]
            edge = SEASON_FROM + (j + 1) * SEASON_STEP if j < N_SEASON - 1 else b[i]
            hi = min(b[i], edge)
            T[c[i], j] += (hi - lo) / NS
            lo = hi
    return T


def day_stats(u: Unit, bins: dict, name: str | None = None) -> DayStatsM1:
    """`u` must be loaded with `orders_alive=True` and its exposure window must equal the unit window."""
    acc = u.summary["config"]
    if (acc["acc_from"], acc["acc_to"]) != (u.t0, u.t1):
        raise ValueError(f"{u.stem}: exposure window {acc['acc_from']}..{acc['acc_to']} ≠ unit {u.t0}..{u.t1}")
    x = u.summary["exposure"]
    f, o = u.flow, u.orders
    kind, side = f["kind"], f["side"]
    sidx = np.where(side > 0, 0, 1)
    cell = cells(f, bins)
    sb = season_bin(f["ts"])
    nc = n_cells(bins)
    dropped: dict = {}

    T = _occupation(u, cell, nc)
    # ADD arrivals: non-replace population adds inside the offset support (own side empty → offset unknown, kept)
    off = f["off"]
    is_add = (kind == ADD) & ~f["repl"].astype(bool) & f["pop"].astype(bool)
    ok_off = ~np.isfinite(off) | ((off >= OFF_LO) & (off <= OFF_HI))
    dropped["adds_outside_offset_support"] = int((is_add & ~ok_off).sum())
    dropped["adds_not_population"] = int(((kind == ADD) & ~f["repl"].astype(bool) & ~f["pop"].astype(bool)).sum())
    a = is_add & ok_off
    N_add = np.zeros((2, nc, N_SEASON))
    np.add.at(N_add, (sidx[a], cell[a], sb[a]), 1)
    mk = (kind == MKT) & (side != 0)
    dropped["mkt_unknown_side"] = int(((kind == MKT) & (side == 0)).sum())
    N_mkt = np.zeros((2, nc, N_SEASON))
    np.add.at(N_mkt, (sidx[mk], cell[mk], sb[mk]), 1)

    # offsets by spread (adds with both sides present and a known offset)
    sp = (f["ask"] - f["bid"]) / TICK
    ao = a & np.isfinite(off) & np.isfinite(sp)
    offc = np.zeros((2, S_CAP, OFF_HI - OFF_LO + 1))
    np.add.at(offc, (sidx[ao], np.clip(sp[ao], 1, S_CAP).astype(int) - 1, (off[ao] - OFF_LO).astype(int)), 1)
    # sizes, walk
    add_sizes = np.unique(f["qty"][a].astype(np.int64), return_counts=True)
    mkt_sizes = np.unique(f["qty"][mk].astype(np.int64), return_counts=True)
    walk = np.bincount(np.clip(f["levels"][mk].astype(int) - 1, 0, WALK_MAX), minlength=WALK_MAX + 1)[: WALK_MAX + 1]

    # replace pairs: cancel leg (replace, population) immediately followed by the add leg
    can = (kind == CANCEL) & f["pop"].astype(bool)
    repl = np.zeros((2, 3))
    np.add.at(repl[:, 0], sidx[can], 1)
    i = np.where(can[:-1] & f["repl"][:-1].astype(bool) & (kind[1:] == ADD) & f["repl"][1:].astype(bool))[0]
    np.add.at(repl[:, 1], sidx[i], 1)
    np.add.at(repl[:, 2], sidx[i], (f["qty"][i + 1] == f["qty"][i]).astype(float))
    sg = side[i]
    dprice = (f["price"][i + 1] - f["price"][i]) / TICK * sg
    opp = np.where(sg > 0, f["ask"][i], f["bid"][i])
    dmax = np.where(np.isfinite(opp), np.abs(opp - f["price"][i]) / TICK - 1, np.inf)
    nd = DP_HI - DP_LO + 1
    dmax_idx = np.where(np.isfinite(dmax) & (dmax < DP_HI), np.clip(dmax - DP_LO, 0, nd - 1), nd).astype(int)
    dp = np.zeros((2, nd + 1, nd))
    np.add.at(dp, (sidx[i], dmax_idx, (np.clip(dprice, DP_LO, DP_HI) - DP_LO).astype(int)), 1)

    # C2 on the population's orders alive in the window
    po = o["pop"].astype(bool) & np.isfinite(o["birth"])
    birth = o["birth"][po].astype(np.int64)
    end = o["end_ts"][po].astype(np.int64)
    osd = np.where(o["side"][po] > 0, 0, 1)
    cls = birth_class(o["off"][po], o["repl_born"][po])
    ended = ((o["end"][po] == END_CANCEL) | (o["end"][po] == END_REPLACE)) & (end >= u.t0) & (end < u.t1)
    dr = o["drift_end"][po]
    dropped["cancels_unknown_drift"] = int((ended & ~np.isfinite(dr)).sum())
    ev = ended & np.isfinite(dr)
    Nc = np.zeros((2, N_CLASS, N_AGE, N_DRIFT))
    np.add.at(Nc, (osd[ev], cls[ev], age_bin(end[ev] - birth[ev]), drift_bucket(dr[ev])), 1)
    EP = np.zeros((2, N_CLASS, N_AGE))
    lo, hi = np.maximum(birth, u.t0), np.minimum(end, u.t1)
    alive = hi > lo
    for j in range(N_AGE):
        a0 = birth + AGE_EDGES_NS[j]
        a1 = birth + AGE_EDGES_NS[j + 1] if j + 1 < N_AGE else np.full_like(birth, np.iinfo(np.int64).max)
        ov = np.clip(np.minimum(a1, hi) - np.maximum(a0, lo), 0, None)
        m = alive & (ov > 0)
        np.add.at(EP[:, :, j], (osd[m], cls[m]), ov[m] / NS)
    ER = np.zeros((2, N_DRIFT))
    d = np.arange(-DRIFT_MAX, DRIFT_MAX + 1)
    for k in range(2):
        np.add.at(ER[k], drift_bucket(d), np.asarray(x["pop_drift"][k]))

    # hidden executions (first pass)
    hq = f["hid_qty"].astype(float)
    vq = f["vis_qty"].astype(float)
    rest = np.where(side > 0, 1, 0)  # resting side index (aggressor buy → ask side)
    inside = np.where(side > 0, (f["ask"] - f["price"]) / TICK, (f["price"] - f["bid"]) / TICK)
    hv = np.zeros((2, H_MAX))
    mixed = mk & (vq > 0) & (hq > 0)
    np.add.at(hv[:, 0], rest[mixed], hq[mixed])
    ho = mk & (vq == 0) & (hq > 0) & np.isfinite(inside)
    j = np.round(inside[ho])
    on_grid = np.abs(inside[ho] - j) < 1e-9
    jj = np.clip(j, 0, H_MAX - 1).astype(int)
    np.add.at(hv, (rest[ho][on_grid], jj[on_grid]), hq[ho][on_grid])
    hid = {
        "volume_by_j": hv.tolist(),
        "hidden_only_at_touch_volume": [float(hq[ho][on_grid & (jj == 0)][rest[ho][on_grid & (jj == 0)] == k].sum()) for k in (0, 1)],
        "hidden_off_grid_volume": float(hq[ho][~on_grid].sum()),
        "hidden_unknown_side_volume": float(hq[(kind == MKT) & (side == 0)].sum()),
        "hidden_volume": float(hq[kind == MKT].sum()),
        "mkt_volume": float(f["qty"][kind == MKT].sum()),
    }
    # executed share of displayed orders by birth offset −j (j = 0 … H_MAX − 1), population orders born in the window
    bo = po.copy()
    bo[po] = (birth >= u.t0) & (birth < u.t1)
    exq = np.zeros((2, H_MAX, 2))
    oo = o["off"][bo]
    jb = -oo
    okj = np.isfinite(jb) & (jb >= 0) & (jb < H_MAX)
    sdb = np.where(o["side"][bo] > 0, 0, 1)
    np.add.at(exq, (sdb[okj], jb[okj].astype(int), 0), o["exec_qty"][bo][okj].astype(float))
    np.add.at(exq, (sdb[okj], jb[okj].astype(int), 1), o["qty"][bo][okj].astype(float))
    hid["exec_qty_qty_by_j"] = exq.tolist()

    # common-event-set M0 statistics: cancels of the population by current distance from the opposite best
    dopp = f["dopp"]
    cpop = can
    di = np.where(np.isfinite(dopp), np.clip(dopp, 0, MAX_DIST + 1), MAX_DIST + 2).astype(int)
    N0c = np.zeros((2, MAX_DIST + 3))
    np.add.at(N0c, (sidx[cpop], di[cpop]), 1)
    E0c = np.zeros((2, MAX_DIST + 3))
    for k in range(2):
        E0c[k, : MAX_DIST + 2] = np.asarray(x["pop_orders"][k])
        E0c[k, MAX_DIST + 2] = x["pop_noref"][k]
    m0c = {"cancel_n": N0c, "cancel_e": E0c}

    rows_per_bin = np.bincount(sb, minlength=N_SEASON)[:N_SEASON].astype(float)
    return DayStatsM1(
        name=name or str(u.stem),
        secs=x["secs"],
        T=T,
        N_add=N_add,
        N_mkt=N_mkt,
        off=offc,
        add_sizes=add_sizes,
        mkt_sizes=mkt_sizes,
        walk=walk.astype(float),
        repl=repl,
        dp=dp,
        Nc=Nc,
        EP=EP,
        ER=ER,
        hid=hid,
        m0c=m0c,
        rows_per_bin=rows_per_bin,
        dropped=dropped,
        input_sha256=u.summary.get("input", {}).get("sha256"),
    )


# ---------------------------------------------------------------------------------------------- estimators


def _neighbours(c: int, order: list[int], ns: int) -> list[list[int]]:
    """Cells adjacent to c along each dimension in `order` (0 = spread, 1 = bid queue, 2 = ask queue); `ns` spread
    bins (the last, a side empty, is adjacent to the widest)."""
    s, b, a = c // (Q_BINS * Q_BINS), (c // Q_BINS) % Q_BINS, c % Q_BINS
    out = []
    for dim in order:
        nb = []
        for step in (-1, 1):
            v = [s, b, a]
            v[dim] += step
            if 0 <= v[dim] < (ns if dim == 0 else Q_BINS):
                nb.append(v[0] * Q_BINS * Q_BINS + v[1] * Q_BINS + v[2])
        out.append(nb)
    return out


def merge_cells(T: np.ndarray, N: np.ndarray, order: list[int]) -> tuple[np.ndarray, list]:
    ns = len(T) // (Q_BINS * Q_BINS)
    """Group label per cell so that every group has ≥ MIN_EXPOSURE s and ≥ MIN_EVENTS events: the failing group with
    the least exposure is merged into the neighbour group (first dimension of `order` with any neighbour; the
    neighbour with the most exposure). Returns labels and the merge log."""
    nc = len(T)
    lab = np.arange(nc)
    log = []
    while True:
        g = np.unique(lab)
        if len(g) == 1:
            break
        gt = {k: T[lab == k].sum() for k in g}
        gn = {k: N[lab == k].sum() for k in g}
        bad = [k for k in g if gt[k] < MIN_EXPOSURE or gn[k] < MIN_EVENTS]
        if not bad:
            break
        k = min(bad, key=lambda z: (gt[z], z))
        members = np.where(lab == k)[0]
        target = None
        for d in range(len(order)):
            cand = {lab[n] for c in members for n in _neighbours(int(c), order, ns)[d] if lab[n] != k}
            if cand:
                target = max(cand, key=lambda z: (gt[z], -z))
                break
        if target is None:  # isolated (cannot happen on the full grid)
            target = max((z for z in g if z != k), key=lambda z: (gt[z], -z))
        lab[lab == k] = target
        log.append({"from": [int(c) for c in members], "into": int(target), "exposure_s": float(gt[k]), "events": int(gn[k])})
    return lab, log


def ipf(N: np.ndarray, T: np.ndarray, lab: np.ndarray, day_effects: bool = False, tol: float = 1e-10, iters: int = 2000) -> dict:
    """N, T: [day, cell, bin]. E N = μ(group(c)) s(b) u(d) T, with u ≡ 1 unless `day_effects`. Returns μ per cell,
    s (mean 1), u (mean 1), log-lik."""
    nd, nc, nb = T.shape
    groups, gi = np.unique(lab, return_inverse=True)
    G = np.zeros((nc, len(groups)))
    G[np.arange(nc), gi] = 1.0
    Ng = np.einsum("dcb,cg->g", N, G)
    Nb, Nd = N.sum(axis=(0, 1)), N.sum(axis=(1, 2))
    mu = np.full(len(groups), Ng.sum() / max(T.sum(), 1e-12))
    s, uu = np.ones(nb), np.ones(nd)
    prev = -np.inf
    for it in range(iters):
        Tc = np.einsum("dcb,b,d->c", T, s, uu) @ G
        mu = np.where(Tc > 0, Ng / np.where(Tc > 0, Tc, 1), 0.0)
        mc = mu[gi]
        Tb = np.einsum("dcb,c,d->b", T, mc, uu)
        s = np.where(Tb > 0, Nb / np.where(Tb > 0, Tb, 1), 0.0)
        if day_effects:
            Td = np.einsum("dcb,c,b->d", T, mc, s)
            uu = np.where(Td > 0, Nd / np.where(Td > 0, Td, 1), 0.0)
        ms, mu_ = s.mean(), uu.mean()
        if ms > 0 and mu_ > 0:
            s, uu, mu = s / ms, uu / mu_, mu * ms * mu_
        lam = mu[gi][None, :, None] * s[None, None, :] * uu[:, None, None]
        with np.errstate(divide="ignore", invalid="ignore"):
            ll = float(np.sum(np.where(N > 0, N * np.log(np.where(lam > 0, lam, 1.0)), 0.0)) - np.sum(lam * T))
        if abs(ll - prev) <= tol * max(1.0, abs(ll)):
            break
        prev = ll
    return {"mu": mu[gi], "season": s, "day": uu, "loglik": ll, "iterations": it + 1}


def truncated_categorical(counts: np.ndarray, lo_index: np.ndarray, tol: float = 1e-12, iters: int = 5000) -> np.ndarray:
    """MLE of p over categories 0…K−1 when observation group g only allows categories ≥ lo_index[g] (counts[g, k]).
    Fixed point p_k ∝ n_k / Σ_g N_g 1{k ≥ lo_g} / Z_g."""
    n = counts.sum(axis=0)
    Ng = counts.sum(axis=1)
    K = counts.shape[1]
    allowed = np.arange(K)[None, :] >= lo_index[:, None]
    p = (n + 1e-300) / max(n.sum(), 1)
    for _ in range(iters):
        Z = (allowed * p[None, :]).sum(axis=1)
        den = (allowed * (Ng / np.where(Z > 0, Z, 1))[:, None]).sum(axis=0)
        new = np.where(den > 0, n / np.where(den > 0, den, 1), 0.0)
        new /= new.sum()
        if np.max(np.abs(new - p)) < tol:
            p = new
            break
        p = new
    return p


def truncated_categorical_upper(counts: np.ndarray, hi_index: np.ndarray) -> np.ndarray:
    """As `truncated_categorical`, group g allowing categories ≤ hi_index[g] (reversed problem)."""
    K = counts.shape[1]
    return truncated_categorical(counts[:, ::-1], (K - 1) - hi_index)[::-1]


def choose_d1(off: np.ndarray, coverage: float = 0.995) -> int:
    n = off.sum(axis=(0, 1))
    c = np.cumsum(n) / max(n.sum(), 1)
    return int(np.clip(np.searchsorted(c, coverage) + OFF_LO, 1, OFF_HI))


def em_c2(Nc: np.ndarray, EP: np.ndarray, ER: np.ndarray, tol: float = 1e-11, iters: int = 20000) -> dict:
    """One side. Nc [class, age, drift], EP [class, age], ER [drift]. h = h_P(class, age) + h_R(drift), h_R(ANCHOR) = 0."""
    nP = Nc.sum(axis=2)
    hP = np.where(EP > 0, nP / np.where(EP > 0, EP, 1), 0.0)
    hR = np.zeros(N_DRIFT)
    nR = Nc.sum(axis=(0, 1))
    hR = np.where(ER > 0, 0.1 * nR / np.where(ER > 0, ER, 1), 0.0)
    hR[ANCHOR] = 0.0
    prev = -np.inf
    for it in range(iters):
        tot = hP[:, :, None] + hR[None, None, :]
        with np.errstate(divide="ignore", invalid="ignore"):
            pi = np.where(tot > 0, hP[:, :, None] / tot, 1.0)
        pi[:, :, ANCHOR] = 1.0
        hP = np.where(EP > 0, (Nc * pi).sum(axis=2) / np.where(EP > 0, EP, 1), 0.0)
        hR = np.where(ER > 0, (Nc * (1 - pi)).sum(axis=(0, 1)) / np.where(ER > 0, ER, 1), 0.0)
        hR[ANCHOR] = 0.0
        tot = hP[:, :, None] + hR[None, None, :]
        with np.errstate(divide="ignore"):
            ll = float(np.sum(np.where(Nc > 0, Nc * np.log(np.where(tot > 0, tot, 1.0)), 0.0)) - (hP * EP).sum() - (hR * ER).sum())
        if abs(ll - prev) <= tol * max(1.0, abs(ll)):
            break
        prev = ll
    return {"planned": hP, "reactive": hR, "loglik": ll, "iterations": it + 1}


def _pmf(hists: list[tuple]) -> dict:
    v = np.concatenate([h[0] for h in hists])
    c = np.concatenate([h[1] for h in hists]).astype(float)
    if not len(v):
        return {"values": [1], "probs": [1.0]}
    u, inv = np.unique(v, return_inverse=True)
    n = np.zeros(len(u))
    np.add.at(n, inv, c)
    return {"values": [int(a) for a in u], "probs": (n / n.sum()).tolist()}


MERGE_ORDER = {  # (far queue, near queue, spread) per (type, side); dims: 0 spread, 1 bid queue, 2 ask queue
    ("add", 0): [2, 1, 0],
    ("add", 1): [1, 2, 0],
    ("mkt", 0): [1, 2, 0],
    ("mkt", 1): [2, 1, 0],
}


def fit(
    days: list[DayStatsM1],
    bins: dict,
    provenance: dict | None = None,
    d1: int | None = None,
    labels: dict | None = None,
) -> dict:
    """Pooled estimate over days → an `M1Params` JSON object (with a `diagnostics` entry in the provenance).
    `labels`: cell-merge labels per table ("add_0", …) to reuse (bootstrap draws), instead of merging afresh."""
    if not days:
        raise ValueError("no days")
    T = np.stack([d.T for d in days])
    diag: dict = {"merges": {}, "ipf": {}}
    rates, season = {}, {}
    for typ, key in (("add", "N_add"), ("mkt", "N_mkt")):
        for k in range(2):
            N = np.stack([getattr(d, key)[k] for d in days])
            if labels is not None:
                lab, log = np.asarray(labels[f"{typ}_{k}"]), []
            else:
                lab, log = merge_cells(T.sum(axis=(0, 2)), N.sum(axis=(0, 2)), MERGE_ORDER[(typ, k)])
            r = ipf(N, T, lab)
            rates[(typ, k)] = r["mu"]
            season[(typ, k)] = r["season"]
            diag["merges"][f"{typ}_{k}"] = {"groups": int(len(np.unique(lab))), "labels": lab.tolist(), "log": log}
            diag["ipf"][f"{typ}_{k}"] = {"iterations": r["iterations"], "loglik": r["loglik"], "day_effects": r["day"].tolist()}
    # offsets
    off = sum(d.off for d in days)
    d1 = d1 or choose_d1(off)
    K = d1 - OFF_LO + 1
    off_probs = []
    for k in range(2):
        c = off[k][:, :K]
        lo = np.array([max(0, (1 - s) - OFF_LO) for s in range(1, S_CAP + 1)])
        off_probs.append(truncated_categorical(c, lo).tolist())
    diag["adds_beyond_d1"] = int(off[:, :, K:].sum())
    # replace marks
    rp = sum(d.repl for d in days)
    dp = sum(d.dp for d in days)
    nd = DP_HI - DP_LO + 1
    hi = np.array([min(i, nd - 1) for i in range(nd + 1)])
    dprice = truncated_categorical_upper(dp.sum(axis=0), hi)
    # C2
    Nc, EP, ER = sum(d.Nc for d in days), sum(d.EP for d in days), sum(d.ER for d in days)
    c2 = [em_c2(Nc[k], EP[k], ER[k]) for k in range(2)]
    diag["c2"] = [{"iterations": c["iterations"], "loglik": c["loglik"]} for c in c2]
    diag["reactive_share"] = [
        float(1 - (Nc[k] * _pi(c2[k])).sum() / max(Nc[k].sum(), 1)) for k in range(2)
    ]
    # hidden first pass
    hv = np.sum([d.hid["volume_by_j"] for d in days], axis=0)
    exq = np.sum([d.hid["exec_qty_qty_by_j"] for d in days], axis=0)
    add_pmf = _pmf([d.add_sizes for d in days])
    mean_add = float(np.dot(add_pmf["values"], add_pmf["probs"]))
    secs = sum(d.secs for d in days)
    w = hv.sum(axis=0)
    placement = (w / w.sum()).tolist() if w.sum() > 0 else [1.0] + [0.0] * (H_MAX - 1)
    hrate = []
    for k in range(2):
        frac = np.where(exq[k, :, 1] > 0, exq[k, :, 0] / np.where(exq[k, :, 1] > 0, exq[k, :, 1], 1), 0.0)
        pj = np.asarray(placement)
        eff = float((pj * frac).sum())
        hrate.append(float(hv[k].sum() / secs / (mean_add * eff)) if eff > 0 else 0.0)
    hid_tot = sum(d.hid["hidden_volume"] for d in days)
    diag["hidden"] = {
        "volume_by_j": hv.tolist(),
        "share_of_mkt_volume": hid_tot / max(sum(d.hid["mkt_volume"] for d in days), 1),
        "share_targeted": float(hv.sum()) / max(hid_tot, 1),
        "hidden_only_at_touch_share": float(np.sum([d.hid["hidden_only_at_touch_volume"] for d in days])) / max(hid_tot, 1),
        "unknown_side_share": sum(d.hid["hidden_unknown_side_volume"] for d in days) / max(hid_tot, 1),
        "exec_fraction_by_j": [list(np.where(exq[k, :, 1] > 0, exq[k, :, 0] / np.maximum(exq[k, :, 1], 1), 0.0)) for k in range(2)],
    }
    rows = sum(d.rows_per_bin for d in days) / (len(days) * SEASON_STEP / NS)
    walk = sum(d.walk for d in days)
    prov = {
        "model": "m1",
        "estimator": "python/mscl_v2/calib/m1.py",
        "days": [d.name for d in days],
        "inputs_sha256": [d.input_sha256 for d in days],
        "seconds": secs,
        "d1": d1,
        "dropped": {k: int(sum(d.dropped.get(k, 0) for d in days)) for k in days[0].dropped},
        "replace_counts": rp.tolist(),
        "diagnostics": diag,
        "code": code_identity(),
    }
    prov.update(provenance or {})
    hadd_season = [season[("add", k)].tolist() for k in range(2)]
    return {
        "provenance": prov,
        "queue_edges": [int(q) for q in bins["queue"]],
        "spread_edges": [int(q) for q in bins["spread"]],
        "season": {
            "from": SEASON_FROM,
            "step": SEASON_STEP,
            "add": [season[("add", k)].tolist() for k in range(2)],
            "mkt": [season[("mkt", k)].tolist() for k in range(2)],
            "hadd": hadd_season,
        },
        "add_rate": [rates[("add", k)].tolist() for k in range(2)],
        "mkt_rate": [rates[("mkt", k)].tolist() for k in range(2)],
        "off_lo": OFF_LO,
        "off_probs": off_probs,
        "add_size": add_pmf,
        "mkt_size": _pmf([d.mkt_sizes for d in days]),
        "mkt_walk": (walk / walk.sum()).tolist(),
        "hidden": {"rate": hrate, "placement": placement, "size": add_pmf},
        "cancel": {
            "age_edges": AGE_EDGES.tolist(),
            "birth_edges": BIRTH_EDGES,
            "planned": [c2[k]["planned"].tolist() for k in range(2)],
            "drift_edges": DRIFT_EDGES,
            "reactive": [c2[k]["reactive"].tolist() for k in range(2)],
        },
        "replace": {
            "prob": [float(rp[k, 1] / max(rp[k, 0], 1)) for k in range(2)],
            "dprice_lo": DP_LO,
            "dprice_probs": dprice.tolist(),
            "same_size": [float(rp[k, 2] / max(rp[k, 1], 1)) for k in range(2)],
        },
        "ref_rate": rows.tolist(),
        "max_dist": MAX_DIST,
    }


def _pi(c2: dict) -> np.ndarray:
    hP, hR = c2["planned"], c2["reactive"]
    tot = hP[:, :, None] + hR[None, None, :]
    with np.errstate(divide="ignore", invalid="ignore"):
        pi = np.where(tot > 0, hP[:, :, None] / tot, 1.0)
    pi[:, :, ANCHOR] = 1.0
    return pi


def merge_labels(params: dict) -> dict:
    return {k: v["labels"] for k, v in params["provenance"]["diagnostics"]["merges"].items()}


def bootstrap(days: list[DayStatsM1], bins: dict, b: int, seed: int, point: dict) -> list[dict]:
    """Day-block bootstrap draws with the point fit's queue edges, offset support and cell merges in every draw (so
    each parameter keeps its meaning across draws)."""
    d1, lab = point["provenance"]["d1"], merge_labels(point)
    rng = np.random.default_rng(seed)
    out = []
    for _ in range(b):
        idx = rng.integers(0, len(days), len(days))
        out.append(fit([days[i] for i in idx], bins, provenance={"bootstrap_days": idx.tolist()}, d1=d1, labels=lab))
    return out


def save(params: dict, path: str | Path) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(params, indent=1, default=float) + "\n")


# ---------------------------------------------------------------------------------------------- held-out comparison

PSEUDO = 0.5  # pseudo-count of the smoothed fits used only in the likelihood comparison


def fit_smoothed(days: list[DayStatsM1], d1: int) -> dict:
    """Training-day fits of the components of both models on the common event sets, with PSEUDO pseudo-counts so
    no held-out event has probability 0. M1: QR × seasonality (IPF), truncated offsets, C2 (EM). M0 (common-event-set
    version of the increment-1 baseline): constant rates for ADD and MKT, add placement ∝ λ(i) by distance i from
    the opposite best, per-order cancel rate θ(i) by current distance (with classes beyond 200 and no reference)."""
    T = np.stack([d.T for d in days])
    m1: dict = {"rate": {}, "season": {}}
    m0: dict = {"rate": {}}
    secs = T.sum()
    for typ, key in (("add", "N_add"), ("mkt", "N_mkt")):
        for k in range(2):
            N = np.stack([getattr(d, key)[k] for d in days])
            lab, _ = merge_cells(T.sum(axis=(0, 2)), N.sum(axis=(0, 2)), MERGE_ORDER[(typ, k)])
            r = ipf(N + PSEUDO / N[0].size, T, lab)
            m1["rate"][(typ, k)], m1["season"][(typ, k)] = r["mu"], r["season"]
            m0["rate"][(typ, k)] = (N.sum() + PSEUDO) / secs
    off = sum(d.off for d in days)
    K = d1 - OFF_LO + 1
    m1["off"] = []
    m0["place"] = []
    for k in range(2):
        c = off[k][:, :K] + PSEUDO / K
        lo = np.array([max(0, (1 - s) - OFF_LO) for s in range(1, S_CAP + 1)])
        m1["off"].append(truncated_categorical(c, lo))
        # M0 placement by distance i = δ + s (1 … MAX_DIST)
        li = np.zeros(MAX_DIST + 1)
        for s in range(1, S_CAP + 1):
            dd = np.arange(K) + OFF_LO + s
            ok = (dd >= 1) & (dd <= MAX_DIST)
            np.add.at(li, dd[ok], off[k][s - 1, :K][ok])
        li[1:] += PSEUDO / MAX_DIST
        m0["place"].append(li / li[1:].sum())
    Nc, EP, ER = sum(d.Nc for d in days), sum(d.EP for d in days), sum(d.ER for d in days)
    m1["c2"] = []
    for k in range(2):
        nrm = PSEUDO / Nc[k].size
        m1["c2"].append(em_c2(Nc[k] + nrm * (EP[k][:, :, None] > 0), EP[k], ER[k]))
    n0 = sum(d.m0c["cancel_n"] for d in days)
    e0 = sum(d.m0c["cancel_e"] for d in days)
    m0["theta"] = np.where(e0 > 0, (n0 + PSEUDO * (e0 > 0)) / np.where(e0 > 0, e0, 1), 0.0)
    return {"m1": m1, "m0": m0, "d1": d1}


def heldout_ll(sm: dict, day: DayStatsM1) -> dict:
    """Log-likelihood of one held-out day under both smoothed fits, per component (nats; the same events for both):
    * `mkt`: MKT arrival times by side;
    * `add_time`: ADD arrival times by side (non-replace population adds inside the support);
    * `add_place`: price of those adds given the state (spread ≤ S_CAP − 1, both sides present);
    * `cancel`: which population order is cancelled when (all cancels of the population incl. replace legs);
    with the event counts. Day effects are not used (u = 1)."""
    m1, m0, d1 = sm["m1"], sm["m0"], sm["d1"]
    out: dict = {}
    T = day.T
    secs = T.sum()
    for typ, key in (("mkt", "N_mkt"), ("add_time", "N_add")):
        t = "mkt" if typ == "mkt" else "add"
        a = b = n = 0.0
        for k in range(2):
            N = getattr(day, key)[k]
            lam = m1["rate"][(t, k)][:, None] * m1["season"][(t, k)][None, :]
            with np.errstate(divide="ignore"):
                a += float(np.sum(np.where(N > 0, N * np.log(np.where(lam > 0, lam, 1e-300)), 0.0)) - np.sum(lam * T))
            r0 = m0["rate"][(t, k)]
            b += float(N.sum() * np.log(r0) - r0 * secs)
            n += float(N.sum())
        out[typ] = {"m1": a, "m0": b, "n": n}
    K = d1 - OFF_LO + 1
    a = b = n = 0.0
    for k in range(2):
        p1 = m1["off"][k]
        c1 = np.cumsum(p1[::-1])[::-1]  # mass of δ ≥ index
        for s in range(1, S_CAP):
            cnt = day.off[k][s - 1, :K]
            if cnt.sum() == 0:
                continue
            j0 = max(0, (1 - s) - OFF_LO)
            dd = np.arange(K) + OFF_LO + s
            ok = (cnt > 0) & (np.arange(K) >= j0) & (dd >= 1) & (dd <= MAX_DIST)
            a += float(np.sum(cnt[ok] * (np.log(p1[ok]) - np.log(c1[j0]))))
            b += float(np.sum(cnt[ok] * np.log(m0["place"][k][dd[ok]])))
            n += float(cnt[ok].sum())
    out["add_place"] = {"m1": a, "m0": b, "n": n}
    a = b = n = 0.0
    for k in range(2):
        c = m1["c2"][k]
        tot = c["planned"][:, :, None] + c["reactive"][None, None, :]
        Nc = day.Nc[k]
        a += float(np.sum(np.where(Nc > 0, Nc * np.log(np.where(tot > 0, tot, 1e-300)), 0.0)))
        a -= float((c["planned"] * day.EP[k]).sum() + (c["reactive"] * day.ER[k]).sum())
        th = m0["theta"][k]
        n0, e0 = day.m0c["cancel_n"][k], day.m0c["cancel_e"][k]
        b += float(np.sum(np.where(n0 > 0, n0 * np.log(np.where(th > 0, th, 1e-300)), 0.0)) - np.sum(th * e0))
        n += float(Nc.sum())
        out.setdefault("cancel_check", []).append([float(Nc.sum()), float(n0.sum())])
    out["cancel"] = {"m1": a, "m0": b, "n": n}
    return out
