"""Market orders against the queue they hit (Stage 8 increment 8, step 1; EV-26).

For each stock-day (09:45-15:45, both sides pooled; a sell hits the bid, a buy the ask), per bin of the hit side's
displayed best queue before the order (MQ bins <100, 100-200, 200-500, 500-1k, 1-2k, 2-5k, >=5k shares):

* exposure seconds, hits, hits per second;
* clears: the hit side's best price moves away after the order (the level is gone);
* r = visible executed / queue (median, and its quartiles among non-clearing hits);
* walks: levels >= 2;
* the origin of the hit side's best level state before the order: T = its last reduction at the current best price
  was a trade, C = a cancel (or partial cancel or replace leg), N = no reduction since that price became the best.
  Exposure and hits by bin x origin give the hit rate by origin.

Usage: mq_diag.py OUT.json STEM [STEM ...]   (a stem is a flow-table path without the .flow.arrow suffix)
Writes per-stem sums (additive), so stock-era tables are sums over stems.
"""
from __future__ import annotations

import json
import sys

import numpy as np

from mscl_v2.bench.tables import CANCEL, MKT, NS, PCANCEL, load_unit

EDGES = np.array([100, 200, 500, 1000, 2000, 5000])
NB = len(EDGES) + 1
T0, T1 = 35_100 * NS, 56_700 * NS
RB = np.linspace(0, 1, 21)  # r histogram edges for partial hits (r < 1)


def origin_after(kind, side, off, price, best, s):
    """Origin code after each row for hit side s (-1 bid, +1 ask): 0 N, 1 T, 2 C."""
    n = len(kind)
    code = np.full(n, -1, np.int8)
    # the row reduced the best queue of side s at the current best price
    hit = (kind == MKT) & (side == s)                       # a sell (side -1) hits the bid (s = -1)
    can = ((kind == CANCEL) | (kind == PCANCEL)) & (side == s) & (off == 0)
    code[hit] = 1
    code[can] = 2
    # the side's best price after the row differs from before -> a new level is the best: N
    nb = np.append(best[1:], best[-1])
    moved = (nb != best) & np.isfinite(nb)
    code[moved] = 0
    idx = np.where(code >= 0, np.arange(n), -1)
    idx = np.maximum.accumulate(idx)
    out = np.where(idx >= 0, code[np.maximum(idx, 0)], 0)
    return out


def stem_stats(stem: str) -> dict:
    f = load_unit(stem, t0=0, t1=1 << 62, parts=("flow",)).flow
    ts = f["ts"].astype(np.int64)
    kind = f["kind"]
    side = f["side"]
    off = np.nan_to_num(f["off"], nan=-99).astype(int)
    w = (ts >= T0) & (ts < T1)
    dt = np.append(np.diff(ts), 0) / NS
    T = np.zeros((NB, 3))
    H = np.zeros((NB, 3))
    clear = np.zeros(NB)
    walk = np.zeros(NB)
    rmed = [[] for _ in range(NB)]
    rpart = np.zeros((NB, len(RB) - 1))
    size_sum = np.zeros(NB)
    for s, qc, bc in [(-1, "qb", "bid"), (1, "qa", "ask")]:
        q = f[qc].astype(float)
        best = f[bc].astype(float)
        org = origin_after(kind, side, off, f["price"], best, s)
        # exposure: the interval after row i is spent in the state before row i+1
        nq = np.append(q[1:], 0.0)
        norg = org  # origin after row i = origin of the state before row i+1
        ok = w & (nq > 0)
        b1 = np.searchsorted(EDGES, nq, side="right")
        np.add.at(T, (b1[ok], norg[ok]), dt[ok])
        # hits in the state before the row
        org_before = np.append(0, org[:-1])
        m = w & (kind == MKT) & (side == s) & (q > 0)
        b0 = np.searchsorted(EDGES, q, side="right")
        np.add.at(H, (b0[m], org_before[m]), 1)
        nbest = np.append(best[1:], np.nan)
        away = (s * (nbest - best) > 0) | ~np.isfinite(nbest)  # ask rises / bid falls (or side emptied)
        cl = m & away
        np.add.at(clear, b0[cl], 1)
        np.add.at(walk, b0[m & (f["levels"] >= 2)], 1)
        r = f["vis_qty"] / np.maximum(q, 1)
        np.add.at(size_sum, b0[m], f["qty"][m])
        for i in np.flatnonzero(m):
            rmed[b0[i]].append(min(r[i], 1.0))
        pm = m & ~away
        rb = np.clip(np.searchsorted(RB, np.minimum(r, 0.9999), side="right") - 1, 0, len(RB) - 2)
        np.add.at(rpart, (b0[pm], rb[pm]), 1)
    return {"T": T.tolist(), "H": H.tolist(), "clear": clear.tolist(), "walk": walk.tolist(),
            "size_sum": size_sum.tolist(), "rpart": rpart.tolist(),
            "r_q": [np.quantile(x, [0.25, 0.5, 0.75]).tolist() if x else [np.nan] * 3 for x in rmed]}


if __name__ == "__main__":
    out = {}
    for stem in sys.argv[2:]:
        out[stem] = stem_stats(stem)
        print(stem, "hits", int(np.sum(out[stem]["H"])), flush=True)
    json.dump(out, open(sys.argv[1], "w"))
