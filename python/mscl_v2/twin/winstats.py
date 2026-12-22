"""The 13 statistics of the paper (abm_calib.moments) on any window [t0, t1) of a real or simulated day.

Same definitions as the day-level statistics: log rates of limit orders, cancellations and market orders by side
(per second), log(1 + median best size) by side, mean spread in ticks, trade-sign autocorrelation at lags 1 and 10,
log rate of mid changes (per minute) and log realised variance of 1-minute mid returns. On a 30-minute window the
realised variance has 30 terms, so it is noisier than the day value; the scale of every comparison is set by real
windows of the same length, so the noise is shared by the reference."""
from __future__ import annotations

import numpy as np

from ..bench import metrics as M
from ..bench.tables import ADD, CANCEL, MKT, TICK, load_unit

NS = 1_000_000_000
NAMES = ["addB", "addA", "canB", "canA", "mktB", "mktS", "L1b", "L1a", "sprd", "C1", "C10", "midchg", "rv"]


def hm(s: str) -> int:
    h, m = s.split(":")
    return (int(h) * 3600 + int(m) * 60) * NS


def window_stats(flow: dict, grid: dict, t0: int, t1: int) -> np.ndarray:
    w = (flow["ts"] >= t0) & (flow["ts"] < t1)
    secs = (t1 - t0) / NS
    kind, side = flow["kind"][w], flow["side"][w]
    r = [np.log((np.sum((kind == k) & (side == s)) + 1) / secs) for k in (ADD, CANCEL, MKT) for s in (1, -1)]
    gw = (grid["ts"] >= t0) & (grid["ts"] < t1)
    bid, ask = grid["bid"][gw].astype(float), grid["ask"][gw].astype(float)
    two = np.isfinite(bid) & np.isfinite(ask)
    if two.sum() < 20:
        return np.full(13, np.nan)
    l1 = [np.log1p(np.median(grid["vb0"][gw][two])), np.log1p(np.median(grid["va0"][gw][two]))]
    spread = [float(np.mean((ask[two] - bid[two]) / TICK))]
    sg_side = side[(kind == MKT) & (side != 0)].astype(float)
    if len(sg_side) > 30:
        c = M.sign_acf(sg_side)
        sg = [c[list(M.SIGN_LAGS).index(1)], c[list(M.SIGN_LAGS).index(10)]]
    else:
        sg = [np.nan, np.nan]
    mid = ((bid + ask) / 2)[two]
    changes = np.log((np.sum(np.diff(mid) != 0) + 1) / (secs / 60))
    m1 = mid[::600]  # 100-ms grid -> 1-minute samples
    lr = np.diff(np.log(m1))
    rv = np.log(np.sum(lr * lr) + 1e-12)
    return np.array(r + l1 + spread + sg + [changes, rv], dtype=float)


def day_windows(stem, starts: list[int], length: int) -> np.ndarray:
    """statistics of consecutive windows of one stored day (real or simulated), one row per window start"""
    u = load_unit(stem, min(starts), max(starts) + length, parts=("flow", "grid"), flow_cols=["kind", "side"])
    return np.stack([window_stats(u.flow, u.grid, t, t + length) for t in starts])
