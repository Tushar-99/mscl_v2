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
N_IMB = 5
SIZE_EDGES = np.array([125, 250, 500, 1000, 2000, 4000, 8000])  # own L1 size bins (`observe::SIZE_EDGES`)
N_SIZE = len(SIZE_EDGES) + 1
N_ZP = 3 * N_IMB  # at-best cells queue third × imbalance bin (`observe::imb_bin`)
N_Z = N_ZP * N_SIZE  # × own L1 size bin: z = (third · N_IMB + imbalance) · N_SIZE + size bin (`observe::N_Z`)
N_ZC = 1 + N_Z  # cancellation cells: 0 = not at the best
KAPPA_H = 1.0  # order-seconds: Gamma prior weight of the stratified planned hazards (M2), see `pooled_hazard`
A0_H = 10.0  # pseudo-cancels: cap of that weight per cell, the capped prior (`em_c2(prior_cap=…)`, increment 4)
E_MIN = 1.0  # order-seconds of pooled exposure below which an age bin borrows the next younger bin's hazard


DIST_EDGES = np.array([2, 3, 5, 10, 20, 50])  # ticks behind the same-side best (`observe::DIST_EDGES`)
N_DIST = len(DIST_EDGES) + 1


def dist_bin(d: np.ndarray) -> np.ndarray:
    """Distance bin of an order d ≥ 1 ticks behind its side's best (`observe::dist_bin`)."""
    return np.searchsorted(DIST_EDGES, np.asarray(d), side="right")


def size_bin(q: np.ndarray) -> np.ndarray:
    """Own L1 size bin (`observe::size_bin`)."""
    return np.searchsorted(SIZE_EDGES, np.asarray(q), side="right")


def collapse_size(Nc: np.ndarray | None = None, EB: np.ndarray | None = None):
    """Sum the at-best cells over the size bins: Nc cells 1 + N_Z → 1 + N_ZP (cell axis last), EB z N_Z → N_ZP."""
    N = None if Nc is None else np.concatenate([Nc[..., :1], Nc[..., 1:].reshape(Nc.shape[:-1] + (N_ZP, N_SIZE)).sum(-1)], axis=-1)
    E = None if EB is None else EB.reshape(EB.shape[:-1] + (N_ZP, N_SIZE)).sum(-1)
    return N, E
KAPPA_OFF = 100.0  # prior weight of the pooled offset law in the conditional (M2) offset laws, eq. 7
TPL_MIN, TPL_MAX = 30, 300  # market-order templates per mark state: fewer → pooled; more → subsampled


def n_spread(bins: dict) -> int:
    """Spread bins incl. the one for a side empty."""
    return len(bins["spread"]) + 2


def n_q(bins: dict) -> int:
    """Queue bins per side (quantile bins of the displayed L1 queue)."""
    return len(bins["queue"]) + 1


def n_cells(bins: dict) -> int:
    return n_spread(bins) * n_q(bins) * n_q(bins)


def imb_bin(own: np.ndarray, opp: np.ndarray) -> np.ndarray:
    """`observe::imb_bin` in exact integer arithmetic: (o − p)/(o + p) cut at −3/5, −1/5, 1/5, 3/5."""
    o, p_ = np.asarray(own, dtype=np.int64), np.asarray(opp, dtype=np.int64)
    d, s_ = 5 * (o - p_), o + p_
    return sum((d >= k * s_).astype(int) for k in (-3, -1, 1, 3))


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
    nq = n_q(bins)
    return spread_bin(sp, bins["spread"]) * nq * nq + qb * nq + qa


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


def queue_edges_from(hists: list[np.ndarray], n_bins: int = Q_BINS) -> list[int]:
    """Time-weighted quantile bins (n_bins) of the L1 queue, pooled over days and both sides, as strictly ascending
    integers."""
    h = np.sum(hists, axis=0)
    c = np.cumsum(h) / h.sum()
    lo = np.concatenate([[0], QGRID])
    e = [int(lo[np.searchsorted(c, q)]) for q in np.arange(1, n_bins) / n_bins]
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
    Nc: np.ndarray  # [side, class, age bin, drift bucket, at-best cell] (cell 0 = not at the best, then 1 + z)
    EP: np.ndarray  # [side, class, age bin]
    ER: np.ndarray  # [side, drift bucket]
    EB: np.ndarray  # [side, class, age bin, z]: at-best exposure (the joint exposure of the M2 modulation)
    off_q: np.ndarray  # [side, own-queue bin, spread 1…S_CAP, δ − OFF_LO]: `off` by own-queue bin (M2 marks)
    mkt_tpl: np.ndarray  # [n, 5] float32: side, mark state z, r = visible / opposite L1, levels, hidden (M2 marks)
    hid: dict
    m0c: dict  # statistics of the common-event-set M0 (held-out comparison)
    rows_per_bin: np.ndarray  # all rows per season bin (reference rate)
    dropped: dict = field(default_factory=dict)
    input_sha256: str | None = None
    bins: dict | None = None
    repl_loc: np.ndarray | None = None  # [side, location 0 best / 1 one behind / 2 further, (cancels, replaces)]
    dp_loc: np.ndarray | None = None  # [side, location, dmax index, Δ − DP_LO]
    NcD: np.ndarray | None = None  # [side, class, age bin, drift bucket, distance bin]: cancels behind the best
    ED: np.ndarray | None = None  # [side, class, age bin, distance bin]: exposure behind the best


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
    qe = np.asarray(bins["queue"])
    own_q = np.where(side > 0, f["qb"], f["qa"])
    off_q = np.zeros((2, n_q(bins), S_CAP, OFF_HI - OFF_LO + 1))
    np.add.at(off_q, (sidx[ao], np.searchsorted(qe, own_q[ao], side="right"), np.clip(sp[ao], 1, S_CAP).astype(int) - 1,
                      (off[ao] - OFF_LO).astype(int)), 1)
    # market-order templates: mark state z = spread bin × opposite-queue bin (two-sided book, opposite queue > 0)
    opp_q = np.where(side > 0, f["qa"], f["qb"]).astype(float)
    tm = mk & np.isfinite(sp) & (opp_q > 0)
    z = spread_bin(sp[tm], bins["spread"]) * n_q(bins) + np.searchsorted(qe, opp_q[tm], side="right")
    mkt_tpl = np.stack([sidx[tm], z, f["vis_qty"][tm] / opp_q[tm], f["levels"][tm], f["hid_qty"][tm]], axis=1).astype(np.float32)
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
    # the same by the order's location when cancelled (`m1::replace_loc`: 0 at the best, 1 one tick behind, 2 further)
    loc_of = lambda ix: np.where(f["off"][ix] == 0, 0, np.where(f["off"][ix] == 1, 1, 2))  # noqa: E731
    ci = np.where(can)[0]
    repl_loc = np.zeros((2, 3, 2))  # [side, location, (cancels, replaces)]
    np.add.at(repl_loc[:, :, 0], (sidx[ci], loc_of(ci)), 1)
    np.add.at(repl_loc[:, :, 1], (sidx[i], loc_of(i)), 1)
    dp_loc = np.zeros((2, 3, nd + 1, nd))
    np.add.at(dp_loc, (sidx[i], loc_of(i), dmax_idx, (np.clip(dprice, DP_LO, DP_HI) - DP_LO).astype(int)), 1)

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
    # queue cell at the cancel, from the cancel row: the k-th order ending by cancel or replace in the window is the
    # k-th CANCEL row of the window (both are written when the delete resolves)
    oend = np.where(((o["end"] == END_CANCEL) | (o["end"] == END_REPLACE)) & (o["end_ts"] >= u.t0) & (o["end_ts"] < u.t1))[0]
    crow = np.where(kind == CANCEL)[0]
    if len(oend) != len(crow) or not np.array_equal(o["end_ts"][oend].astype(np.int64), f["ts"][crow].astype(np.int64)):
        raise ValueError(f"{u.stem}: lifetimes and cancel rows do not align")
    at_best = f["off"][crow] == 0
    third = np.minimum(3 * np.nan_to_num(f["n_ahead"][crow]) // np.maximum(np.nan_to_num(f["n_level"][crow]), 1), 2).astype(int)
    sgc = side[crow]
    own = np.where(sgc > 0, f["qb"][crow], f["qa"][crow]).astype(np.int64)
    opp = np.where(sgc > 0, f["qa"][crow], f["qb"][crow]).astype(np.int64)
    qc_row = np.where(at_best, 1 + (third * N_IMB + imb_bin(own, opp)) * N_SIZE + size_bin(own), 0)
    qcell_all = np.zeros(len(o["end"]), dtype=int)
    qcell_all[oend] = qc_row
    qcell = qcell_all[po]
    Nc = np.zeros((2, N_CLASS, N_AGE, N_DRIFT, N_ZC))
    np.add.at(Nc, (osd[ev], cls[ev], age_bin(end[ev] - birth[ev]), drift_bucket(dr[ev]), qcell[ev]), 1)
    # cancels behind the best by distance bin (ticks behind the same-side best before the cancel)
    dcell_all = np.full(len(o["end"]), -1)
    behind = ~at_best & np.isfinite(f["off"][crow]) & (f["off"][crow] >= 1)
    dcell_all[oend[behind]] = dist_bin(f["off"][crow][behind])
    dcell = dcell_all[po]
    evd = ev & (dcell >= 0)
    dropped["cancels_away_unknown_distance"] = int((ev & (qcell == 0) & (dcell < 0)).sum())
    NcD = np.zeros((2, N_CLASS, N_AGE, N_DRIFT, N_DIST))
    np.add.at(NcD, (osd[evd], cls[evd], age_bin(end[evd] - birth[evd]), drift_bucket(dr[evd]), dcell[evd]), 1)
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
    EB = np.zeros((2, N_CLASS, N_AGE, N_Z))
    ED = np.zeros((2, N_CLASS, N_AGE, N_DIST))
    for k in range(2):
        pb = x.get("pop_best_age")
        if pb is not None:
            EB[k] = np.asarray(pb[k]).reshape(N_CLASS, N_AGE, N_Z)
        pa = x.get("pop_away_age")
        if pa is not None:
            ED[k] = np.asarray(pa[k]).reshape(N_CLASS, N_AGE, N_DIST)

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
        repl_loc=repl_loc,
        dp_loc=dp_loc,
        Nc=Nc,
        NcD=NcD,
        ED=ED,
        EP=EP,
        ER=ER,
        EB=EB,
        off_q=off_q,
        mkt_tpl=mkt_tpl,
        hid=hid,
        m0c=m0c,
        rows_per_bin=rows_per_bin,
        dropped=dropped,
        input_sha256=u.summary.get("input", {}).get("sha256"),
        bins=dict(bins),
    )


# ---------------------------------------------------------------------------------------------- estimators


def _neighbours(c: int, order: list[int], ns: int, nq: int) -> list[list[int]]:
    """Cells adjacent to c along each dimension in `order` (0 = spread, 1 = bid queue, 2 = ask queue); `ns` spread
    bins (the last, a side empty, is adjacent to the widest)."""
    s, b, a = c // (nq * nq), (c // nq) % nq, c % nq
    out = []
    for dim in order:
        nb = []
        for step in (-1, 1):
            v = [s, b, a]
            v[dim] += step
            if 0 <= v[dim] < (ns if dim == 0 else nq):
                nb.append(v[0] * nq * nq + v[1] * nq + v[2])
        out.append(nb)
    return out


def merge_cells(T: np.ndarray, N: np.ndarray, order: list[int], nq: int = Q_BINS) -> tuple[np.ndarray, list]:
    """Group label per cell so that every group has ≥ MIN_EXPOSURE s and ≥ MIN_EVENTS events: the failing group with
    the least exposure is merged into the neighbour group (first dimension of `order` with any neighbour; the
    neighbour with the most exposure). Returns labels and the merge log. `nq` queue bins per side."""
    nc = len(T)
    ns = nc // (nq * nq)
    lab = np.arange(nc)
    gt = {k: float(T[k]) for k in range(nc)}
    gn = {k: float(N[k]) for k in range(nc)}
    members = {k: [k] for k in range(nc)}
    nbrs = [_neighbours(c, order, ns, nq) for c in range(nc)]
    log = []
    while len(members) > 1:
        bad = [k for k in members if gt[k] < MIN_EXPOSURE or gn[k] < MIN_EVENTS]
        if not bad:
            break
        k = min(bad, key=lambda z: (gt[z], z))
        target = None
        for d in range(len(order)):
            cand = {lab[n] for c in members[k] for n in nbrs[c][d] if lab[n] != k}
            if cand:
                target = max(cand, key=lambda z: (gt[z], -z))
                break
        if target is None:  # isolated (cannot happen on the full grid)
            target = max((z for z in members if z != k), key=lambda z: (gt[z], -z))
        log.append({"from": [int(c) for c in members[k]], "into": int(target), "exposure_s": gt[k], "events": int(gn[k])})
        for c in members[k]:
            lab[c] = target
        members[target] += members.pop(k)
        gt[target] += gt.pop(k)
        gn[target] += gn.pop(k)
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


def truncated_categorical(counts: np.ndarray, lo_index: np.ndarray, tol: float = 1e-12, iters: int = 5000,
                          prior: np.ndarray | None = None, kappa: float = 0.0) -> np.ndarray:
    """MLE of p over categories 0…K−1 when observation group g only allows categories ≥ lo_index[g] (counts[g, k]).
    Fixed point p_k ∝ n_k / Σ_g N_g 1{k ≥ lo_g} / Z_g. With a Dirichlet prior of mean `prior` and weight `kappa`, the
    MAP: p_k = (n_k + κ prior_k) / (Σ_g N_g 1{k ≥ lo_g} / Z_g + κ)."""
    n = counts.sum(axis=0)
    if prior is not None and kappa > 0:
        return _truncated_map(counts, lo_index, np.asarray(prior, float)[: counts.shape[1]], kappa, tol, iters)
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


def _truncated_map(counts, lo_index, prior, kappa, tol, iters):
    n = counts.sum(axis=0)
    Ng = counts.sum(axis=1)
    K = counts.shape[1]
    prior = prior / prior.sum()
    allowed = np.arange(K)[None, :] >= lo_index[:, None]
    p = (n + kappa * prior) / (n.sum() + kappa)
    for _ in range(iters):
        Z = (allowed * p[None, :]).sum(axis=1)
        den = (allowed * (Ng / np.where(Z > 0, Z, 1))[:, None]).sum(axis=0) + kappa
        new = (n + kappa * prior) / den
        new /= new.sum()
        if np.max(np.abs(new - p)) < tol:
            return new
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


def pooled_hazard(N: np.ndarray, E: np.ndarray) -> np.ndarray:
    """Prior mean of a stratified planned hazard by age: cancels over exposure pooled across birth classes (N, E
    [class, age]); an age bin with less than E_MIN order-seconds or no cancels takes the next younger bin's value (the
    oldest bins of rare classes are empty, and a zero there makes an order at the best immortal in simulation)."""
    Nt, Et = N.sum(axis=0), E.sum(axis=0)
    ok = (Et >= E_MIN) & (Nt > 0)
    h = np.zeros(len(Et))
    if not ok.any():
        return h
    last = Nt[ok][0] / Et[ok][0]
    for a in range(len(Et)):
        if ok[a]:
            last = Nt[a] / Et[a]
        h[a] = last
    return h


FOLLOW_STEP = 300 * NS  # strata of the follow ratio: 5-minute bins of the window …
N_FOLLOW_T = 72  # … up to six hours


def follow_stats(u: Unit, bins: dict) -> tuple[np.ndarray, np.ndarray]:
    """Arrivals and exposure by the direction of the last mid move (EV-18) from one day's flow rows, for the `follow`
    covariate of the arrival baseline: N [intensity (ADD bid, ADD ask, MKT buy, MKT sell), cell, follow / against]
    (adds: non-replace population adds; market orders with a known side) and T [cell, up / down] (seconds; the state
    before row k holds since row k − 1, as in the generator's compensators), both also by 5-minute season bin (the
    strata of `follow_factors`: the time of day moves both the activity and the share of up and down moves). Rows
    before the first mid move are left out."""
    f = u.flow
    ts = np.clip(f["ts"], u.t0, u.t1)
    c = cells(f, bins) * N_FOLLOW_T + np.clip((ts - u.t0) // FOLLOW_STEP, 0, N_FOLLOW_T - 1)
    md = f["mid_dir"].astype(int)
    nc = n_cells(bins) * N_FOLLOW_T
    T = np.zeros((nc, 2))
    dt = np.diff(ts, prepend=ts[:1]) / NS
    k = md != 0
    np.add.at(T, (c[k], (md[k] < 0).astype(int)), dt[k])
    N = np.zeros((4, nc, 2))
    w = (f["ts"] >= u.t0) & (f["ts"] < u.t1) & (md != 0)
    for i, (kind, sg) in enumerate(((ADD, 1), (ADD, -1), (MKT, 1), (MKT, -1))):
        m = w & (f["kind"] == kind) & (f["side"] == sg)
        if kind == ADD:
            m &= f["pop"] & ~f["repl"]
        j = ((f["side"][m] > 0) != (md[m] > 0)).astype(int)  # 0 follows the last move, 1 against
        np.add.at(N[i], (c[m], j), 1)
    return N, T


def follow_factors(stats: list[tuple[np.ndarray, np.ndarray]]) -> list[list[float]]:
    """`M1Params.follow` from pooled `follow_stats`: per intensity the Mantel–Haenszel rate ratio ψ of following
    against opposing arrivals within strata of the baseline's cell × 5-minute bin, as multipliers [ψ, 1] / (s ψ + 1 − s), s the time share of
    the following state, so the time-averaged baseline the cell rates were fitted as is unchanged."""
    N = sum(x[0] for x in stats)
    T = sum(x[1] for x in stats)
    out = []
    for i in range(4):
        up_side = i % 2 == 0
        Tf, Ta = (T[:, 0], T[:, 1]) if up_side else (T[:, 1], T[:, 0])
        tt = Tf + Ta
        ok = tt > 0
        num = np.sum(N[i, ok, 0] * Ta[ok] / tt[ok])
        den = np.sum(N[i, ok, 1] * Tf[ok] / tt[ok])
        psi = num / den if den > 0 and num > 0 else 1.0
        sh = Tf.sum() / max(tt.sum(), 1e-12)
        z = sh * psi + 1 - sh
        out.append([float(psi / z), float(1 / z)])
    return out


REFILL_W = 5e-3  # s: refills of a trade-opened gap are the first inside-spread adds of each kind within 5 ms (EV-19)
REFILL_DMAX = 8  # placement δ support 0 … REFILL_DMAX − 1 ticks from the cleared level
REFILL_NQ = 41  # delay quantiles at levels 0, 1/40, …, 1


def refill_stats(u: Unit, W: float = REFILL_W, opener: int = MKT) -> dict:
    """Trade-opened gaps of one day (EV-19): a market order with a known side whose execution group clears the
    opposite best level P* and leaves a spread of ≥ 2 ticks (`opener` CANCEL: a cancellation that clears one side's
    best level, the other side unchanged; the side the mid moved toward plays the aggressor's). For each, the delay of the first inside-spread add of each
    kind within W (follow: the aggressor's side; against: the cleared side), NaN when none came, and the censoring time
    (the first quote change by anything but such an add; W if none); the placement δ (ticks from P* toward the add's
    own side) and size of every refill; the lifetime (s) and planned-end flag (cancel or replace; execution and the
    session end censor) of every refill order, from the orders table."""
    f, o = u.flow, u.orders
    w = (f["ts"] >= u.t0) & (f["ts"] < u.t1)
    g = {k: v[w] for k, v in f.items()}
    b, a, ts, kind, side, price = g["bid"], g["ask"], g["ts"], g["kind"], g["side"], g["price"]
    ba, aa = np.r_[b[1:], np.nan], np.r_[a[1:], np.nan]
    T = float(TICK)
    trig, rows = [], {0: [], 1: []}
    cand = np.where((kind == opener) & (side != 0) & np.isfinite(b) & np.isfinite(a) & np.isfinite(ba) & np.isfinite(aa))[0]
    for k in cand:
        if opener == MKT:
            s = int(side[k])
            moved = aa[k] > a[k] if s > 0 else ba[k] < b[k]
        else:
            s = 1 if aa[k] > a[k] else -1
            moved = (aa[k] > a[k] and ba[k] == b[k]) or (ba[k] < b[k] and aa[k] == a[k])
        P = a[k] if s > 0 else b[k]
        if not moved or aa[k] - ba[k] < 2 * T:
            continue
        first = [np.nan, np.nan]
        cens = W
        bb, aq = ba[k], aa[k]
        j = k + 1
        while j < len(ts) and (ts[j] - ts[k]) / NS <= W:
            dt = (ts[j] - ts[k]) / NS
            inside = kind[j] == ADD and bb < price[j] < aq
            if inside:
                kk = 0 if side[j] == s else 1
                if np.isnan(first[kk]):
                    first[kk] = dt
                    rows[kk].append((j, (P - price[j]) / T * (s if kk == 0 else -s)))
            if ba[j] != bb or aa[j] != aq:
                if not inside or aa[j] - ba[j] < 2 * T:
                    cens = dt
                    break
                bb, aq = ba[j], aa[j]
            j += 1
        trig.append((first[0], first[1], cens))
    # refill orders: match flow rows to the orders table by (birth, side, price)
    key = {(int(t_), int(s_), int(p_)): i for i, (t_, s_, p_) in enumerate(zip(o["birth"], o["side"], o["price"]))}
    life = {0: [], 1: []}
    off = {0: [], 1: []}
    size = {0: [], 1: []}
    for kk in (0, 1):
        for j, d in rows[kk]:
            off[kk].append(d)
            size[kk].append(int(g["qty"][j]))
            i = key.get((int(ts[j]), int(side[j]), int(price[j])))
            if i is not None:
                end = int(o["end"][i])
                life[kk].append(((o["end_ts"][i] - o["birth"][i]) / NS, end in (END_CANCEL, END_REPLACE)))
    return {"trig": np.array(trig, dtype=float).reshape(-1, 3), "off": [np.array(off[k]) for k in (0, 1)],
            "size": [np.array(size[k], dtype=np.int64) for k in (0, 1)],
            "life": [np.array(life[k], dtype=float).reshape(-1, 2) for k in (0, 1)], "window_s": W}


def _km_first(t_ev: np.ndarray, t_cens: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Kaplan–Meier of a latent time from event times (NaN = no event) and censoring times: (times, F(t))."""
    ev = ~np.isnan(t_ev)
    t = np.where(ev, t_ev, t_cens)
    o = np.lexsort((~ev, t))  # events before censorings at tied times
    t, ev = t[o], ev[o]
    n = len(t)
    at = n - np.arange(n)
    S = np.cumprod(np.where(ev, 1 - 1 / at, 1.0))
    return t[ev], 1 - S[ev]


def refill_params(stats: list[dict]) -> dict:
    """`M1Params.refill` from pooled `refill_stats` (EV-19)."""
    W = stats[0]["window_s"]
    tr = np.concatenate([s["trig"] for s in stats])
    out = {"window_s": W, "prob": [], "delay_q": [], "offset": [], "size": [], "hazard": []}
    lv = np.linspace(0, 1, REFILL_NQ)
    for k in (0, 1):
        # latent delay of kind k: censored by the other kind's refill and by any other quote change
        cens = np.fmin(tr[:, 2], np.where(np.isnan(tr[:, 1 - k]), np.inf, tr[:, 1 - k]))
        tk = np.where(tr[:, k] <= cens, tr[:, k], np.nan)
        times, F = _km_first(tk, cens)
        pw = float(F[-1]) if len(F) else 0.0
        out["prob"].append(pw)
        q = np.interp(lv * pw, np.r_[0.0, F], np.r_[times[:1] if len(times) else [0.0], times]) if pw > 0 else np.zeros(REFILL_NQ)
        out["delay_q"].append([float(x) for x in np.maximum.accumulate(np.clip(q, 0, W))])
        d = np.clip(np.round(np.concatenate([s["off"][k] for s in stats])).astype(int), 0, REFILL_DMAX - 1)
        c = np.bincount(d, minlength=REFILL_DMAX).astype(float) + 1e-9
        out["offset"].append([float(x) for x in c / c.sum()])
        sz = np.concatenate([s["size"][k] for s in stats])
        vals, cnt = np.unique(sz, return_counts=True)
        out["size"].append({"values": [int(x) for x in vals], "probs": [float(x) for x in cnt / cnt.sum()]})
        out["hazard"].append(_life_hazard(np.concatenate([s["life"][k] for s in stats])))
    return out


def _life_hazard(lf: np.ndarray) -> list[float]:
    """Planned hazard by age bin (AGE_EDGES) from lifetimes [s, planned-end flag] (occurrence / exposure)."""
    N, E = np.zeros(N_AGE), np.zeros(N_AGE)
    L, ev = lf[:, 0], lf[:, 1] > 0
    hi = np.r_[AGE_EDGES[1:], np.inf]
    for j in range(N_AGE):
        E[j] = np.clip(L - AGE_EDGES[j], 0, hi[j] - AGE_EDGES[j]).sum()
    jb = np.clip(np.searchsorted(AGE_EDGES, L, side="right") - 1, 0, N_AGE - 1)
    np.add.at(N, jb[ev], 1)
    return [float(x) for x in pooled_hazard(N[None], E[None])]


BURST_EDGES = np.array([0.0, 5e-5, 1e-4, 2e-4, 5e-4, 1e-3, 2e-3, 5e-3, 1e-2, 2e-2, 5e-2, 0.1, 1.0])  # level age (s)


def burst_stats(u: Unit) -> dict:
    """New best levels of one day (EV-20): an add strictly inside the spread. Per side and level-age bin, the adds
    joining the level (same side and price) while it is still the best, and the level's exposure (s alive in the bin,
    up to 1 s); the sizes and lifetimes [s, planned-end flag] (orders table) of the joiners in the first 10 ms. EV-21:
    the opposing market orders hitting the level (NH, same bins) and, for hits in the first 10 ms, r = executed
    size / the level's displayed queue before the hit."""
    f, o = u.flow, u.orders
    key = {(int(t_), int(s_), int(p_)): i for i, (t_, s_, p_) in enumerate(zip(o["birth"], o["side"], o["price"]))}
    life = []
    w = (f["ts"] >= u.t0) & (f["ts"] < u.t1)
    g = {k: v[w] for k, v in f.items()}
    b, a, ts, kind, side, price, qty = g["bid"], g["ask"], g["ts"], g["kind"], g["side"], g["price"], g["qty"]
    ba, aa = np.r_[b[1:], np.nan], np.r_[a[1:], np.nan]
    H = BURST_EDGES[-1]
    nb = len(BURST_EDGES) - 1
    N, E, NH = np.zeros((2, nb)), np.zeros((2, nb)), np.zeros((2, nb))
    sizes, hit_r = [], []
    qb, qa = g["qb"], g["qa"]
    own_b = np.where(side > 0, b, a)
    opp_b = np.where(side > 0, a, b)
    ins = (kind == ADD) & np.isfinite(b) & np.isfinite(a) & (side != 0) & (side * (price - own_b) > 0) & (side * (opp_b - price) > 0)
    for k in np.where(ins)[0]:
        s, P = int(side[k]), price[k]
        si = 0 if s > 0 else 1
        j, tend = k + 1, H
        while j < len(ts):
            dt = (ts[j] - ts[k]) / NS
            if dt > H:
                break
            if kind[j] == ADD and side[j] == s and price[j] == P:
                N[si, min(np.searchsorted(BURST_EDGES, dt, side="right") - 1, nb - 1)] += 1
                if dt <= 1e-2:
                    sizes.append(int(qty[j]))
                    i = key.get((int(ts[j]), int(side[j]), int(price[j])))
                    if i is not None:
                        life.append(((o["end_ts"][i] - o["birth"][i]) / NS, int(o["end"][i]) in (END_CANCEL, END_REPLACE)))
            if kind[j] == MKT and side[j] == -s:
                NH[si, min(np.searchsorted(BURST_EDGES, dt, side="right") - 1, nb - 1)] += 1
                q = qb[j] if s > 0 else qa[j]
                if dt <= 1e-2 and q > 0:
                    hit_r.append(min(float(qty[j]) / float(q), 1.0))
            if (ba[j] if s > 0 else aa[j]) != P:
                tend = dt
                break
            j += 1
        else:
            tend = min(H, (ts[-1] - ts[k]) / NS)
        E[si] += np.clip(tend - BURST_EDGES[:-1], 0, np.diff(BURST_EDGES))
    return {"N": N, "E": E, "sizes": np.array(sizes, dtype=np.int64), "life": np.array(life, dtype=float).reshape(-1, 2),
            "NH": NH, "hit_r": np.array(hit_r, dtype=float)}


def burst_params(stats: list[dict]) -> dict:
    """`M1Params.burst` from pooled `burst_stats`: per side the joiner intensity by level age minus the late rate
    (the last bin, 0.1–1 s, standing in for the stationary joining the baseline already makes), floored at 0."""
    N = sum(s["N"] for s in stats)
    E = sum(s["E"] for s in stats)
    lam = N / np.maximum(E, 1e-12)
    rate = np.maximum(lam - lam[:, -1:], 0.0)
    rate[:, -1] = 0.0
    sz = np.concatenate([s["sizes"] for s in stats])
    vals, cnt = np.unique(sz, return_counts=True)
    return {"age_edges": [float(x) for x in BURST_EDGES], "rate": [[float(x) for x in r] for r in rate],
            "size": {"values": [int(x) for x in vals], "probs": [float(x) for x in cnt / cnt.sum()]},
            "hazard": _life_hazard(np.concatenate([s["life"] for s in stats])), **_hit_params(stats, E)}


def _hit_params(stats: list[dict], E: np.ndarray) -> dict:
    """EV-21 part of `burst_params`: the hit intensity by level age minus the late rate, and REFILL_NQ quantiles of
    r (floored at 1e-6). Absent when the statistics predate EV-21."""
    if not all("NH" in s for s in stats):
        return {}
    lam = sum(s["NH"] for s in stats) / np.maximum(E, 1e-12)
    rate = np.maximum(lam - lam[:, -1:], 0.0)
    rate[:, -1] = 0.0
    r = np.concatenate([s["hit_r"] for s in stats])
    if len(r) < 2:
        return {}
    q = np.maximum.accumulate(np.clip(np.quantile(r, np.linspace(0, 1, REFILL_NQ)), 1e-6, 1.0))
    return {"hit_rate": [[float(x) for x in v] for v in rate], "hit_r": [float(x) for x in q]}


def em_c2(Nc: np.ndarray, EP: np.ndarray, ER: np.ndarray, EB: np.ndarray | None = None, tol: float = 1e-11,
          iters: int = 20000, size: bool = False, NcD: np.ndarray | None = None, ED: np.ndarray | None = None,
          prior_cap: float | None = None) -> dict:
    """One side. Nc [class, age, drift] or [class, age, drift, cell] (cell 0 = away from the best, 1 + z at it), EP
    [class, age] (all), ER [drift], EB [class, age, z] (at the best); NcD [class, age, drift, d], ED [class, age, d]
    (behind the best by distance bin, for the distance covariate).
    * M1 (no EB): h = h_P(class, age) + h_R(drift).
    * M2: stratified proportional hazards, h = h_P(class, age) + h_R(drift) away from the best and
      h_B(class, age) · r(z) + h_R(drift) at it, z = queue third × imbalance (N_ZP cells; full-size inputs are summed
      over the size bins), r with exposure-weighted mean 1 (identifies h_B).
    * M2q (`size`): r(z) = r_p(third × imbalance) · r_s(own L1 size bin), Cox main effects on the N_Z cells, each
      factor with exposure-weighted mean 1; `mult` is the full N_Z table.
    * distance covariate (NcD, ED given): away from the best h = h_P(class, age) · g(d) + h_R(drift), d = distance
      bin behind the same-side best, g with exposure-weighted mean 1 (`dist_mult`).
    h_R(ANCHOR) = 0. ECM: the E-step splits each cancel between the planned and the reactive part; h_P, g, h_B, the r
    factors and h_R are then updated in turn, each in closed form.
    The stratified models are MAP estimates: h_P(c, a) and h_B(c, a) have Gamma priors of weight KAPPA_H
    order-seconds around the class-pooled hazards of their stratum (`pooled_hazard`), Gamma–Poisson shrinkage of rates
    [clayton1987empirical]: cells with much exposure are left to their data, cells without exposure get the pooled
    value instead of 0.
    `prior_cap` (a0, pseudo-cancels): the capped prior, weight min(KAPPA_H, a0 / h0) order-seconds per cell. A weight in
    order-seconds is worth κ·h0 pseudo-cancels, about 10⁴ at sub-millisecond ages, where an order spends almost no time
    (cells with 0.1 order-seconds and thousands of cancels): there the plain prior pulls the hazard of fleeting orders
    down by up to 60 % (`exp/m3_recovery`, `exp/prior_cap`). Capped, no cell's prior is worth more than a0 cancels; old
    ages, where κ·h0 < a0, keep the plain prior."""
    if Nc.ndim == 4 and EB is None:
        Nc = Nc.sum(axis=3)
    if Nc.ndim == 3:
        Nc = Nc[..., None]
    if EB is not None and EB.shape[-1] == N_Z and not size:
        Nc, EB = collapse_size(Nc, EB)
    strat = Nc.shape[3] > 1
    dist = NcD is not None
    if dist:
        assert strat and ED is not None
        NA, EA = NcD, ED  # away cells by distance bin
    elif strat:
        NA, EA = Nc[..., :1], np.maximum(EP - EB.sum(axis=2), 0.0)[..., None]
    else:
        NA, EA = Nc, EP[..., None]
    NB = Nc[..., 1:] if strat else None  # at-best cells by z
    nd = NA.shape[3]
    g = np.ones(nd)
    wd = EA.sum(axis=(0, 1))
    hP = np.where(EA.sum(axis=2) > 0, NA.sum(axis=(2, 3)) / np.where(EA.sum(axis=2) > 0, EA.sum(axis=2), 1), 0.0)
    if strat:
        nz = NB.shape[3]
        Eb = EB.sum(axis=2)
        hB = np.where(Eb > 0, NB.sum(axis=(2, 3)) / np.where(Eb > 0, Eb, 1), 0.0)
        r = np.ones(nz)
        wz = EB.sum(axis=(0, 1))
        if size:
            assert EB.shape[-1] == N_Z and nz == N_Z
            EB4 = EB.reshape(EB.shape[:2] + (N_ZP, N_SIZE))
            rp, rs = np.ones(N_ZP), np.ones(N_SIZE)
            wp, ws = EB4.sum(axis=(0, 1, 3)), EB4.sum(axis=(0, 1, 2))
    hR = np.where(ER > 0, 0.1 * (NA.sum(axis=(0, 1, 3)) + (NB.sum(axis=(0, 1, 3)) if strat else 0)) / np.where(ER > 0, ER, 1), 0.0)
    hR[ANCHOR] = 0.0
    kap = kapB = KAPPA_H if strat else 0.0
    if strat:
        h0A = pooled_hazard(NA.sum(axis=(2, 3)), EA.sum(axis=2))[None, :]
        h0B = pooled_hazard(NB.sum(axis=(2, 3)), EB.sum(axis=2))[None, :]
        if prior_cap is not None:
            assert prior_cap > 0
            kap, kapB = (np.minimum(KAPPA_H, prior_cap / np.where(h0 > 0, h0, prior_cap / KAPPA_H)) for h0 in (h0A, h0B))

    def log_prior():
        if not strat:
            return 0.0
        with np.errstate(divide="ignore", invalid="ignore"):
            lpA = np.where(h0A > 0, kap * h0A * np.log(np.where(hP > 0, hP, 1e-300)), 0.0) - kap * hP
            lpB = np.where(h0B > 0, kapB * h0B * np.log(np.where(hB > 0, hB, 1e-300)), 0.0) - kapB * hB
        return float(lpA.sum() + lpB.sum())

    def split(N, lp):
        """E-step on cells: counts N [c, a, drift, cell], planned rate lp [c, a, cell] → planned share of N, log λ term."""
        tot = lp[:, :, None, :] + hR[None, None, :, None]
        with np.errstate(divide="ignore", invalid="ignore"):
            pi = np.where(tot > 0, lp[:, :, None, :] / np.where(tot > 0, tot, 1.0), 1.0)
            lg = float(np.sum(np.where(N > 0, N * np.log(np.where(tot > 0, tot, 1.0)), 0.0)))
        return N * pi, lg

    prev = -np.inf
    for it in range(iters):
        nPA, _ = split(NA, hP[:, :, None] * g[None, None, :])
        if strat:
            nPB, _ = split(NB, hB[:, :, None] * r[None, None, :])
            hP = (nPA.sum(axis=(2, 3)) + kap * h0A) / ((EA * g[None, None, :]).sum(axis=2) + kap)
            if dist:
                dd = (hP[:, :, None] * EA).sum(axis=(0, 1))
                g = np.maximum(np.where(dd > 0, nPA.sum(axis=(0, 1, 2)) / np.where(dd > 0, dd, 1), 1.0), 1e-6)
                sc = (g * wd).sum() / max(wd.sum(), 1e-300)
                g, hP = g / sc, hP * sc
            den = (EB * r[None, None, :]).sum(axis=2)
            hB = (nPB.sum(axis=(2, 3)) + kapB * h0B) / (den + kapB)
            if size:
                nb4 = nPB.sum(axis=2).reshape(hB.shape + (N_ZP, N_SIZE))
                dp_ = np.einsum("ca,capq,q->p", hB, EB4, rs)
                rp = np.maximum(np.where(dp_ > 0, nb4.sum(axis=(0, 1, 3)) / np.where(dp_ > 0, dp_, 1), 1.0), 1e-6)
                ds_ = np.einsum("ca,capq,p->q", hB, EB4, rp)
                rs = np.maximum(np.where(ds_ > 0, nb4.sum(axis=(0, 1, 2)) / np.where(ds_ > 0, ds_, 1), 1.0), 1e-6)
                sp_ = (rp * wp).sum() / max(wp.sum(), 1e-300)
                ss_ = (rs * ws).sum() / max(ws.sum(), 1e-300)
                rp, rs, hB = rp / sp_, rs / ss_, hB * sp_ * ss_
                r = np.outer(rp, rs).ravel()
            else:
                dz = (hB[:, :, None] * EB).sum(axis=(0, 1))
                r = np.maximum(np.where(dz > 0, nPB.sum(axis=(0, 1, 2)) / np.where(dz > 0, dz, 1), 1.0), 1e-6)
                sc = (r * wz).sum() / max(wz.sum(), 1e-300)
                r, hB = r / sc, hB * sc
            nreact = (NA - nPA).sum(axis=(0, 1, 3)) + (NB - nPB).sum(axis=(0, 1, 3))
        else:
            hP = np.where(EA[..., 0] > 0, nPA.sum(axis=(2, 3)) / np.where(EA[..., 0] > 0, EA[..., 0], 1), 0.0)
            nreact = (NA - nPA).sum(axis=(0, 1, 3))
        hR = np.where(ER > 0, nreact / np.where(ER > 0, ER, 1), 0.0)
        hR[ANCHOR] = 0.0
        _, ll = split(NA, hP[:, :, None] * g[None, None, :])
        comp = (hP[:, :, None] * g[None, None, :] * EA).sum() + (hR * ER).sum()
        if strat:
            _, lb = split(NB, hB[:, :, None] * r[None, None, :])
            ll += lb
            comp += (hB[:, :, None] * r[None, None, :] * EB).sum()
        ll -= float(comp)
        obj = ll + log_prior()  # MAP objective (= ll for M1)
        if abs(obj - prev) <= tol * max(1.0, abs(obj)):
            break
        prev = obj
    out = {"planned": hP, "reactive": hR, "loglik": ll, "iterations": it + 1}
    if strat:
        out.update(planned_best=hB, mult=r)
    if size:
        out.update(mult_pos=rp, mult_size=rs)
    if dist:
        out.update(dist_mult=g)
    return out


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
    model: str = "m1",
    prior_cap: float | None = None,
) -> dict:
    """Pooled estimate over days → an `M1Params` JSON object (with a `diagnostics` entry in the provenance).
    `labels`: cell-merge labels per table ("add_0", …) to reuse (bootstrap draws), instead of merging afresh.
    `model`: "m1" (increment 2); "m2" (M1 with the stratified proportional cancellation hazard at the best;
    `order_flow_models.md` §5.2); "m2q" (M2 with the own L1 size bin as a further at-best covariate, Cox main
    effects); "m2qd" (M2q with the distance behind the same-side best as a covariate of the hazard away from it);
    "m2qr", "m2qdr" (M2q, M2qd with the replace marks by location: probability and Δ law at the best, one tick behind
    and further, EV-17); "m2m" (M2 with the conditional offset laws and market-order templates of the
    planned M2 marks, kept for the ablation: they did not improve the closed loop, `reports/stage7_increment3.md`).
    `prior_cap`: the capped prior of the stratified hazards (`em_c2`)."""
    if model not in ("m1", "m2", "m2m", "m2q", "m2qd", "m2qr", "m2qdr"):
        raise ValueError(model)
    rloc = model in ("m2qr", "m2qdr")
    base = model[:-1] if rloc else model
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
                lab, log = merge_cells(T.sum(axis=(0, 2)), N.sum(axis=(0, 2)), MERGE_ORDER[(typ, k)], n_q(bins))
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
    if rloc:
        if any(d.repl_loc is None for d in days):
            raise ValueError(f"{model} needs day statistics with the replace marks by location")
        rl, dl = sum(d.repl_loc for d in days), sum(d.dp_loc for d in days)
        loc_prob = [[float(rl[k, j, 1] / max(rl[k, j, 0], 1)) for j in range(3)] for k in range(2)]
        loc_dprice = [truncated_categorical_upper(dl[:, j].sum(axis=0), hi) if dl[:, j].sum() > 0 else dprice for j in range(3)]
    # C2 (M2: with the queue-reactive part at the best)
    Nc, EP, ER = sum(d.Nc for d in days), sum(d.EP for d in days), sum(d.ER for d in days)
    EB = sum(d.EB for d in days)
    NcD = ED = None
    if base == "m2qd":
        if any(d.NcD is None for d in days):
            raise ValueError("m2qd needs day statistics with the exposure behind the best (re-extracted tables)")
        NcD, ED = sum(d.NcD for d in days), sum(d.ED for d in days)
    c2 = [em_c2(Nc[k], EP[k], ER[k], EB[k] if model != "m1" else None, size=base in ("m2q", "m2qd"),
                NcD=NcD[k] if NcD is not None else None, ED=ED[k] if ED is not None else None, prior_cap=prior_cap)
          for k in range(2)]
    diag["c2"] = [{"iterations": c["iterations"], "loglik": c["loglik"]} for c in c2]
    diag["prior"] = {"kappa_h": KAPPA_H, "cap": prior_cap}
    shares = [_cause_shares(c2[k], Nc[k], EP[k], EB[k], NcD[k] if NcD is not None else None, ED[k] if ED is not None else None)
              for k in range(2)]
    diag["reactive_share"] = [s_[1] for s_ in shares]
    diag["at_best_mult"] = [c2[k]["mult"].tolist() for k in range(2)] if model != "m1" else None
    if base == "m2qd":
        diag["away_dist_mult"] = {"mult": [c2[k]["dist_mult"].tolist() for k in range(2)], "dist_edges": DIST_EDGES.tolist()}
    if base in ("m2q", "m2qd"):
        diag["at_best_mult_factors"] = [{"position_imbalance": c2[k]["mult_pos"].tolist(), "size": c2[k]["mult_size"].tolist(),
                                         "size_edges": SIZE_EDGES.tolist()} for k in range(2)]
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
        "model": model,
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
    out = {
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
    if model == "m1":
        return out
    out["cancel"]["best"] = {"planned": [c2[k]["planned_best"].tolist() for k in range(2)],
                             "mult": [c2[k]["mult"].tolist() for k in range(2)]}
    if base == "m2qd":
        out["cancel"]["away"] = [c2[k]["dist_mult"].tolist() for k in range(2)]
    if rloc:
        out["replace"]["loc_prob"] = loc_prob
        out["replace"]["loc_dprice_probs"] = [np.asarray(x).tolist() for x in loc_dprice]
        diag["replace_by_location"] = {"cancels": rl[..., 0].tolist(), "replaces": rl[..., 1].tolist()}
    if model == "m2m":
        out["off_cond"] = off_cond(days, bins, d1, np.asarray(off_probs))
        out["mkt_templates"], diag["mkt_templates"] = mkt_templates(days, bins)
    return out


def off_cond(days: list[DayStatsM1], bins: dict, d1: int, pooled: np.ndarray) -> list:
    """M2 offset laws per side and mark state z = spread bin × own-queue bin: truncated-multinomial MAP with the pooled
    law as a Dirichlet prior of weight KAPPA_OFF (eq. 7)."""
    off_q = sum(d.off_q for d in days)  # [side, own-q bin, spread, δ]
    K = d1 - OFF_LO + 1
    s_bin = spread_bin(np.arange(1, S_CAP + 1, dtype=float), bins["spread"])
    lo = np.array([max(0, (1 - s) - OFF_LO) for s in range(1, S_CAP + 1)])
    out = []
    for k in range(2):
        laws = []
        for sb in range(len(bins["spread"]) + 1):
            rows = s_bin == sb
            for q in range(n_q(bins)):
                c = off_q[k, q][rows][:, :K]
                laws.append(truncated_categorical(c, lo[rows], prior=pooled[k], kappa=KAPPA_OFF).tolist())
        out.append(laws)
    return out


def mkt_templates(days: list[DayStatsM1], bins: dict) -> tuple[list, dict]:
    """M2 market-order templates per side and mark state (spread bin × opposite-queue bin): the real groups of that
    state ([r, levels, hidden]); with fewer than TPL_MIN, those of the same spread bin, else of the side; at most
    TPL_MAX, subsampled with a fixed seed."""
    t = np.concatenate([d.mkt_tpl for d in days]) if days else np.zeros((0, 5), np.float32)
    rng = np.random.default_rng(0)
    nq = n_q(bins)
    nz = (len(bins["spread"]) + 1) * nq
    out, filled = [], [0, 0]
    for k in range(2):
        tk = t[t[:, 0] == k]
        cells = []
        for z in range(nz):
            rows = tk[tk[:, 1] == z]
            if len(rows) < TPL_MIN:
                rows = tk[(tk[:, 1] // nq) == z // nq]
                filled[k] += 1
            if len(rows) < TPL_MIN:
                rows = tk
            if len(rows) > TPL_MAX:
                rows = rows[rng.choice(len(rows), TPL_MAX, replace=False)]
            if not len(rows):
                rows = np.array([[k, z, 1.0, 1.0, 0.0]], np.float32)
            cells.append([[round(float(r[2]), 6), float(r[3]), float(r[4])] for r in rows])
        out.append(cells)
    return out, {"states_filled_from_wider": filled, "groups": [int((t[:, 0] == k).sum()) for k in range(2)]}


def _match_cells(c2: dict, N: np.ndarray, EB: np.ndarray | None = None):
    """Counts (cell axis last) and at-best exposure on the fit's cells: summed over the size bins for an N_ZP fit."""
    if "mult" in c2 and len(c2["mult"]) == N_ZP and N.shape[-1] == 1 + N_Z:
        return collapse_size(N, EB)
    return N, EB


def _layout(c: dict, Nc: np.ndarray, EP: np.ndarray, EB: np.ndarray | None = None, NcD: np.ndarray | None = None,
            ED: np.ndarray | None = None):
    """One side on an `em_c2` fit's cells: counts N [class, age, drift, cell], planned rate [class, age, cell] and
    exposure [class, age, cell]; away cells first (one, or one per distance bin for a fit with `dist_mult`), then the
    fit's at-best cells."""
    N = Nc if Nc.ndim == 4 else Nc[..., None]
    if "mult" not in c:
        return N.sum(axis=3, keepdims=True), c["planned"][:, :, None], EP[..., None]
    N, EB = _match_cells(c, N, EB)
    lpB = c["planned_best"][:, :, None] * np.asarray(c["mult"])[None, None, :]
    if "dist_mult" in c:
        NA, EA = NcD, ED
        lpA = c["planned"][:, :, None] * np.asarray(c["dist_mult"])[None, None, :]
    else:
        NA, EA, lpA = N[..., :1], np.maximum(EP - EB.sum(axis=2), 0.0)[..., None], c["planned"][:, :, None]
    return np.concatenate([NA, N[..., 1:]], axis=3), np.concatenate([lpA, lpB], axis=2), np.concatenate([EA, EB], axis=2)


def _cause_shares(c2: dict, Nc: np.ndarray, EP: np.ndarray, EB: np.ndarray | None = None, NcD: np.ndarray | None = None,
                  ED: np.ndarray | None = None) -> list[float]:
    """Shares of cancellations attributed to the planned and the reactive part (expected over the latent cause)."""
    N, lp, _ = _layout(c2, Nc, EP, EB, NcD, ED)
    tot = lp[:, :, None, :] + c2["reactive"][None, None, :, None]
    with np.errstate(divide="ignore", invalid="ignore"):
        piP = np.where(tot > 0, lp[:, :, None, :] / np.where(tot > 0, tot, 1), 1.0)
    n = max(N.sum(), 1)
    return [float((N * piP).sum() / n), float((N * (1 - piP)).sum() / n)]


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


def fit_smoothed(days: list[DayStatsM1], d1: int, bins: dict | None = None) -> dict:
    """Training-day fits of the components of M0, M1 and M2 on common event sets, with PSEUDO pseudo-counts so no
    held-out event has probability 0.
    * M1: QR × seasonality (IPF), truncated offsets, C2 (EM: planned + reactive).
    * M2: M1 plus the conditional offset laws (prior: M1's smoothed law) and the queue-reactive cancellation part
      (needs `bins`).
    * M0 (common-event-set version of the increment-1 baseline): constant rates for ADD and MKT, add placement ∝ λ(i)
      by distance i from the opposite best, per-order cancel rate θ(i) by current distance (with classes beyond 200
      and no reference)."""
    T = np.stack([d.T for d in days])
    m1: dict = {"rate": {}, "season": {}}
    m0: dict = {"rate": {}}
    secs = T.sum()
    for typ, key in (("add", "N_add"), ("mkt", "N_mkt")):
        for k in range(2):
            N = np.stack([getattr(d, key)[k] for d in days])
            lab, _ = merge_cells(T.sum(axis=(0, 2)), N.sum(axis=(0, 2)), MERGE_ORDER[(typ, k)], n_q(bins) if bins else Q_BINS)
            r = ipf(N + PSEUDO / N[0].size, T, lab)
            m1["rate"][(typ, k)], m1["season"][(typ, k)] = r["mu"], r["season"]
            m0["rate"][(typ, k)] = (N.sum() + PSEUDO) / secs
    off = sum(d.off for d in days)
    K = d1 - OFF_LO + 1
    lo = np.array([max(0, (1 - s) - OFF_LO) for s in range(1, S_CAP + 1)])
    m1["off"] = []
    m0["place"] = []
    for k in range(2):
        c = off[k][:, :K] + PSEUDO / K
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
    EB = sum(d.EB for d in days)
    m1["c2"], m2c2, m2qc2, m2qdc2 = [], [], [], []
    have_d = all(d.NcD is not None for d in days)
    if have_d:
        NcD, ED = sum(d.NcD for d in days), sum(d.ED for d in days)
    for k in range(2):
        nk = Nc[k] if Nc[k].ndim == 4 else Nc[k][..., None]
        sm = nk + PSEUDO / nk.size * (EP[k][:, :, None, None] > 0)
        m1["c2"].append(em_c2(sm.sum(axis=3), EP[k], ER[k]))
        m2c2.append(em_c2(sm, EP[k], ER[k], EB[k]))
        if EB[k].shape[-1] == N_Z:
            m2qc2.append(em_c2(sm, EP[k], ER[k], EB[k], size=True))
            if have_d:
                smd = NcD[k] + PSEUDO / NcD[k].size * (ED[k][:, :, None, :] > 0)
                m2qdc2.append(em_c2(sm, EP[k], ER[k], EB[k], size=True, NcD=smd, ED=ED[k]))
    n0 = sum(d.m0c["cancel_n"] for d in days)
    e0 = sum(d.m0c["cancel_e"] for d in days)
    m0["theta"] = np.where(e0 > 0, (n0 + PSEUDO * (e0 > 0)) / np.where(e0 > 0, e0, 1), 0.0)
    out = {"m1": m1, "m0": m0, "d1": d1}
    if bins is not None:
        off_q = sum(d.off_q for d in days)
        s_bin = spread_bin(np.arange(1, S_CAP + 1, dtype=float), bins["spread"])
        laws = []
        for k in range(2):
            lk = []
            for sb in range(len(bins["spread"]) + 1):
                rows = s_bin == sb
                for q in range(n_q(bins)):
                    c = off_q[k, q][rows][:, :K] + PSEUDO / K
                    lk.append(truncated_categorical(c, lo[rows], prior=m1["off"][k], kappa=KAPPA_OFF))
            laws.append(lk)
        out["m2"] = {"off_cond": laws, "c2": m2c2, "spread_edges": list(bins["spread"]), "nq": n_q(bins)}
        if m2qc2:
            out["m2"]["c2q"] = m2qc2
        if m2qdc2:
            out["m2"]["c2qd"] = m2qdc2
    return out


def _place_ll(p: np.ndarray, cnt: np.ndarray, s: int, K: int) -> tuple[float, np.ndarray]:
    """Log-likelihood of offset counts `cnt` (support index 0…K−1) at spread s under law p truncated to δ ≥ 1 − s."""
    c1 = np.cumsum(p[::-1])[::-1]
    j0 = max(0, (1 - s) - OFF_LO)
    dd = np.arange(K) + OFF_LO + s
    ok = (cnt > 0) & (np.arange(K) >= j0) & (dd >= 1) & (dd <= MAX_DIST)
    return float(np.sum(cnt[ok] * (np.log(p[ok]) - np.log(c1[j0])))), ok


def _c2_ll(c: dict, Nc: np.ndarray, EP: np.ndarray, ER: np.ndarray, EB: np.ndarray | None, NcD: np.ndarray | None = None,
           ED: np.ndarray | None = None) -> float:
    N, lp, E = _layout(c, Nc, EP, EB, NcD, ED)
    tot = lp[:, :, None, :] + c["reactive"][None, None, :, None]
    ll = float(np.sum(np.where(N > 0, N * np.log(np.where(tot > 0, tot, 1e-300)), 0.0)))
    return ll - float((lp * E).sum() + (c["reactive"] * ER).sum())


def heldout_ll(sm: dict, day: DayStatsM1) -> dict:
    """Log-likelihood of one held-out day under the smoothed fits, per component (nats; the same events for all):
    * `mkt`: MKT arrival times by side;
    * `add_time`: ADD arrival times by side (non-replace population adds inside the support);
    * `add_place`: price of those adds given the state (spread ≤ S_CAP − 1, both sides present);
    * `cancel`: which population order is cancelled when (all cancels of the population incl. replace legs);
    with the event counts; keys m0, m1 and (when fitted) m2. Day effects are not used (u = 1)."""
    m1, m0, d1 = sm["m1"], sm["m0"], sm["d1"]
    m2 = sm.get("m2")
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
        if m2 is not None:
            out[typ]["m2"] = a  # arrival times are M1's in M2
    K = d1 - OFF_LO + 1
    a = b = c2_ = n = 0.0
    for k in range(2):
        for s in range(1, S_CAP):
            cnt = day.off[k][s - 1, :K]
            if cnt.sum() == 0:
                continue
            la, ok = _place_ll(m1["off"][k], cnt, s, K)
            a += la
            dd = np.arange(K) + OFF_LO + s
            b += float(np.sum(cnt[ok] * np.log(m0["place"][k][dd[ok]])))
            n += float(cnt[ok].sum())
            if m2 is not None:
                sb = int(spread_bin(np.array([float(s)]), m2["spread_edges"])[0])
                for q in range(m2["nq"]):
                    cq = day.off_q[k, q, s - 1, :K]
                    if cq.sum():
                        c2_ += _place_ll(m2["off_cond"][k][sb * m2["nq"] + q], cq, s, K)[0]
    out["add_place"] = {"m1": a, "m0": b, "n": n}
    if m2 is not None:
        out["add_place"]["m2"] = c2_
    a = b = c2_ = c2q = c2qd = n = 0.0
    for k in range(2):
        a += _c2_ll(m1["c2"][k], day.Nc[k], day.EP[k], day.ER[k], None)
        if m2 is not None:
            c2_ += _c2_ll(m2["c2"][k], day.Nc[k], day.EP[k], day.ER[k], day.EB[k])
            if "c2q" in m2:
                c2q += _c2_ll(m2["c2q"][k], day.Nc[k], day.EP[k], day.ER[k], day.EB[k])
            if "c2qd" in m2 and day.NcD is not None:
                c2qd += _c2_ll(m2["c2qd"][k], day.Nc[k], day.EP[k], day.ER[k], day.EB[k], day.NcD[k], day.ED[k])
        th = m0["theta"][k]
        n0, e0 = day.m0c["cancel_n"][k], day.m0c["cancel_e"][k]
        b += float(np.sum(np.where(n0 > 0, n0 * np.log(np.where(th > 0, th, 1e-300)), 0.0)) - np.sum(th * e0))
        n += float(day.Nc[k].sum())
        out.setdefault("cancel_check", []).append([float(day.Nc[k].sum()), float(n0.sum())])
    out["cancel"] = {"m1": a, "m0": b, "n": n}
    if m2 is not None:
        out["cancel"]["m2"] = c2_
        if "c2q" in m2:
            out["cancel"]["m2q"] = c2q
        if "c2qd" in m2 and day.NcD is not None:
            out["cancel"]["m2qd"] = c2qd
    return out


def lone_stats(u: Unit) -> dict:
    """Cancellations and exposure of population orders at the same-side best, split by whether the order is **alone**
    at its level (one visible order; the cancel row's n_level, taken before the delete). Returns, per side, arrays
    [class, age bin, z] (z as in `pop_best_age`): N_lone, N_all (cancels and replaces), E_lone, E_all (order-seconds).
    Needs an observer with `pop_best_lone` (Stage 7 increment 6). `u` loaded with `orders_alive=True`."""
    x = u.summary["exposure"]
    if "pop_best_lone" not in x:
        raise ValueError(f"{u.stem}: observer without pop_best_lone")
    f, o = u.flow, u.orders
    kind, side = f["kind"], f["side"]
    po = o["pop"].astype(bool) & np.isfinite(o["birth"])
    oend = np.where(((o["end"] == END_CANCEL) | (o["end"] == END_REPLACE)) & (o["end_ts"] >= u.t0) & (o["end_ts"] < u.t1))[0]
    crow = np.where(kind == CANCEL)[0]
    if len(oend) != len(crow):
        raise ValueError(f"{u.stem}: lifetimes and cancel rows do not align")
    at_best = f["off"][crow] == 0
    nl = np.nan_to_num(f["n_level"][crow])
    third = np.minimum(3 * np.nan_to_num(f["n_ahead"][crow]) // np.maximum(nl, 1), 2).astype(int)
    sgc = side[crow]
    own = np.where(sgc > 0, f["qb"][crow], f["qa"][crow]).astype(np.int64)
    opp = np.where(sgc > 0, f["qa"][crow], f["qb"][crow]).astype(np.int64)
    z = (third * N_IMB + imb_bin(own, opp)) * N_SIZE + size_bin(own)
    sel = at_best & po[oend]
    i = oend[sel]
    cls = birth_class(o["off"][i], o["repl_born"][i])
    ab = age_bin(o["end_ts"][i].astype(np.int64) - o["birth"][i].astype(np.int64))
    sd = np.where(sgc[sel] > 0, 0, 1)
    shape = (2, N_CLASS, N_AGE, N_Z)
    N_all, N_lone = np.zeros(shape), np.zeros(shape)
    np.add.at(N_all, (sd, cls, ab, z[sel]), 1)
    lone = nl[sel] == 1
    np.add.at(N_lone, (sd[lone], cls[lone], ab[lone], z[sel][lone]), 1)
    E_all = np.array([np.asarray(x["pop_best_age"][k]).reshape(N_CLASS, N_AGE, N_Z) for k in range(2)])
    E_lone = np.array([np.asarray(x["pop_best_lone"][k]).reshape(N_CLASS, N_AGE, N_Z) for k in range(2)])
    return {"N_lone": N_lone, "N_all": N_all, "E_lone": E_lone, "E_all": E_all}


def lone_oe(stats: list[dict], params: dict) -> dict:
    """Observed / expected cancellations at the best under the fitted proportional hazard h_B(age | class) · r(z)
    (`Cancel.best`), for lone orders and for the others, per side and by age group (< 0.1 s, 0.1–1 s, ≥ 1 s). The
    reactive hazard and any misfit common to both groups cancel in the ratio O/E lone ÷ O/E others; a ratio far from 1
    is a missing 'alone at the level' covariate."""
    b = params["cancel"]["best"]
    S = {k: sum(s[k] for s in stats) for k in ("N_lone", "N_all", "E_lone", "E_all")}
    edges = np.asarray(AGE_EDGES, dtype=float)  # lower edge of each age bin (s)
    groups = {"<0.1s": edges < 0.1, "0.1-1s": (edges >= 0.1) & (edges < 1), ">=1s": edges >= 1}
    out = {}
    for k in range(2):
        h = np.asarray(b["planned"][k], dtype=float)  # [class, age]
        r = np.asarray(b["mult"][k], dtype=float)
        if r.size == N_ZP:  # without the size bin: broadcast over it
            r = np.repeat(r, N_SIZE)
        hz = h[:, :, None] * r[None, None, :]
        for g, m in list(groups.items()) + [("all", np.ones(N_AGE, bool))]:
            NL, NA = S["N_lone"][k][:, m].sum(), S["N_all"][k][:, m].sum()
            EL = (S["E_lone"][k][:, m] * hz[:, m]).sum()
            EA = (S["E_all"][k][:, m] * hz[:, m]).sum()
            oe_l = NL / EL if EL > 0 else np.nan
            oe_o = (NA - NL) / (EA - EL) if EA - EL > 0 else np.nan
            out[f"{'bid' if k == 0 else 'ask'} {g}"] = {
                "cancels_lone": int(NL), "expected_lone": float(EL), "oe_lone": float(oe_l),
                "cancels_other": int(NA - NL), "oe_other": float(oe_o), "ratio": float(oe_l / oe_o),
                "lone_exposure_share": float(S["E_lone"][k][:, m].sum() / max(S["E_all"][k][:, m].sum(), 1e-12))}
    return out


LA_EDGES = np.array([1e-3, 1e-2, 0.1, 0.3, 1.0, 3.0, 10.0])  # level-age bins (s), `observe::LA_EDGES_NS`
N_LA = len(LA_EDGES) + 1


def la_stats(u: Unit) -> dict:
    """Level-age statistics of one unit (Stage 7 increment 7, M4): per side and level-age bin (time since the side's
    best price last changed, as the observer defines it), the joins at the best (displayed adds at offset 0, replaces
    included), the cancels at the best (full cancels and replaces of displayed orders), the seconds with the side
    non-empty and the visible-order-seconds at the best (`Exposure.la_secs` / `la_osecs`)."""
    x = u.summary["exposure"]
    if "la_secs" not in x:
        raise ValueError(f"{u.stem}: observer without la_secs")
    f = u.flow
    ts = f["ts"].astype(np.int64)
    w = (ts >= u.t0) & (ts < u.t1)
    out = {"joins": np.zeros((2, N_LA)), "cancels": np.zeros((2, N_LA)),
           "secs": np.array([x["la_secs"][k] for k in range(2)], dtype=float),
           "osecs": np.array([x["la_osecs"][k] for k in range(2)], dtype=float)}
    for k, (sg, col) in enumerate([(1, "bid"), (-1, "ask")]):
        b = np.nan_to_num(f[col].astype(float), nan=-1.0)  # best before each row
        chg = np.where(b[1:] != b[:-1])[0]  # row i changed the best (seen before row i + 1)
        rows = np.arange(len(ts))
        pos = np.searchsorted(chg, rows - 1, side="right") - 1
        t0 = np.where(pos >= 0, ts[chg[np.maximum(pos, 0)]], ts[0])
        lab = np.searchsorted(LA_EDGES, (ts - t0) / NS, side="right")
        at = w & (f["side"] == sg) & (f["off"] == 0)
        for key, kind in (("joins", ADD), ("cancels", CANCEL)):
            m = at & (f["kind"] == kind)
            np.add.at(out[key][k], lab[m], 1)
    return out


def la_ratio(real: list[dict], sim: list[dict], min_events: int = 30) -> dict:
    """One indirect-inference step for the level-age multipliers: per side and bin, the real rate over the simulated
    rate, joins per second and cancels per order-second at the best (bins with fewer than `min_events` real or
    simulated events take 1)."""
    R = {k: sum(s[k] for s in real) for k in ("joins", "cancels", "secs", "osecs")}
    S = {k: sum(s[k] for s in sim) for k in ("joins", "cancels", "secs", "osecs")}
    out = {}
    for name, num, den in (("join", "joins", "secs"), ("cancel", "cancels", "osecs")):
        r = np.ones((2, N_LA))
        ok = (R[num] >= min_events) & (S[num] >= min_events) & (R[den] > 0) & (S[den] > 0)
        r[ok] = (R[num][ok] / R[den][ok]) / (S[num][ok] / S[den][ok])
        out[name] = r
    return out
