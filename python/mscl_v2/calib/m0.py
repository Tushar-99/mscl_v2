"""Estimator of M0, the Poisson / Cont–Stoikov–Talreja baseline (`crates/mscl-flow/src/m0.rs`,
`order_flow_models.md` §5), from flow tables.

M0 is a set of independent Poisson processes, so the MLE pooled over days is counts / exposure:
* limit-add rate λ_s(i) = N_add(s, i) / T, with i the distance in ticks from the opposite best before the add;
* per-order cancel rate θ_s(i) = N_cancel(s, i) / ∫ (orders resting at distance i) dt, the exact exposure integral
  from the flow observer; replace legs count as a cancel and an add (M0 has no replace mark);
* market-order rate μ_s = N_mkt(s) / T by aggressor side;
* sizes: the empirical distributions of add sizes and of executed aggressor-group sizes.

Not used by M0, and reported: partial cancels; adds with the opposite side empty or beyond the maximum distance D;
aggressor groups whose side is not identifiable (hidden executions at the midpoint, AS-30).

Uncertainty: day-block bootstrap (resample days with replacement, refit), `parameter_estimation.md` §9.
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from ..bench.tables import ADD, CANCEL, MKT, PCANCEL, Unit

D_MAX = 200


@dataclass
class DayStats:
    """Sufficient statistics of one unit (stock-day window)."""

    name: str
    secs: float
    add: np.ndarray  # [2, D_MAX + 1] counts by side (0 bid, 1 ask) and distance from the opposite best
    cancel: np.ndarray  # [2, D_MAX + 1]
    exposure: np.ndarray  # [2, D_MAX + 1] order-seconds
    mkt: np.ndarray  # [2] buy, sell aggressors
    add_sizes: np.ndarray
    mkt_sizes: np.ndarray
    dropped: dict = field(default_factory=dict)
    input_sha256: str | None = None


def day_stats(u: Unit, name: str | None = None) -> DayStats:
    acc = u.summary["config"]
    if (acc["acc_from"], acc["acc_to"]) != (u.t0, u.t1):
        raise ValueError(f"{u.stem}: exposure window {acc['acc_from']}..{acc['acc_to']} ≠ unit {u.t0}..{u.t1}")
    x = u.summary["exposure"]
    f = u.flow
    kind, side, dopp = f["kind"], f["side"], f["dopp"]
    sidx = np.where(side > 0, 0, 1)
    add = np.zeros((2, D_MAX + 1))
    cancel = np.zeros((2, D_MAX + 1))
    dropped = {}
    for k, arr, label in ((ADD, add, "add"), (CANCEL, cancel, "cancel")):
        m = kind == k
        d = dopp[m]
        ok = np.isfinite(d) & (d >= 1) & (d <= D_MAX)
        dropped[f"{label}_no_reference_or_far"] = int((~ok).sum())
        np.add.at(arr, (sidx[m][ok], d[ok].astype(int)), 1)
    exposure = np.array([x["orders"][0][: D_MAX + 1], x["orders"][1][: D_MAX + 1]])
    mk = kind == MKT
    mkt = np.array([np.sum(mk & (side > 0)), np.sum(mk & (side < 0))], dtype=float)
    dropped["mkt_unknown_side"] = int(np.sum(mk & (side == 0)))
    dropped["partial_cancels"] = int(np.sum(kind == PCANCEL))
    return DayStats(
        name=name or str(u.stem),
        secs=x["secs"],
        add=add,
        cancel=cancel,
        exposure=exposure,
        mkt=mkt,
        add_sizes=f["qty"][kind == ADD].astype(np.int64),
        mkt_sizes=f["qty"][mk & (side != 0)].astype(np.int64),
        dropped=dropped,
        input_sha256=u.summary.get("input", {}).get("sha256"),
    )


def _hist(sizes: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    return np.unique(sizes, return_counts=True)


def _day_hist(d: DayStats, which: str) -> tuple[np.ndarray, np.ndarray]:
    """Size histogram of one day, computed once (bootstrap draws reuse it)."""
    key = f"_{which}_hist"
    h = d.__dict__.get(key)
    if h is None:
        h = _hist(getattr(d, which))
        d.__dict__[key] = h
    return h


def _pmf_of(days: list[DayStats], which: str) -> dict:
    v = np.concatenate([_day_hist(d, which)[0] for d in days])
    c = np.concatenate([_day_hist(d, which)[1] for d in days])
    u, inv = np.unique(v, return_inverse=True)
    n = np.zeros(len(u))
    np.add.at(n, inv, c)
    p = n / n.sum()
    return {"values": [int(a) for a in u], "probs": [float(a) for a in p]}


def choose_d(days: list[DayStats], coverage: float = 0.995, lo: int = 10, hi: int = D_MAX) -> int:
    a = sum(d.add.sum(axis=0) for d in days)
    c = np.cumsum(a) / max(a.sum(), 1)
    return int(np.clip(np.searchsorted(c, coverage) , lo, hi))


def code_identity() -> dict:
    root = Path(__file__).resolve().parents[3]
    try:
        head = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        dirty = bool(subprocess.run(["git", "-C", str(root), "status", "--porcelain"], capture_output=True, text=True).stdout.strip())
    except OSError:
        head, dirty = None, None
    return {"commit": head, "dirty": dirty}


def fit(days: list[DayStats], d: int | None = None, provenance: dict | None = None) -> dict:
    """Pooled MLE over days → an `M0Params` JSON object."""
    if not days:
        raise ValueError("no days")
    d = d or choose_d(days)
    t = sum(x.secs for x in days)
    add = sum(x.add for x in days)[:, : d + 1]
    can = sum(x.cancel for x in days)[:, : d + 1]
    exp_ = sum(x.exposure for x in days)[:, : d + 1]
    with np.errstate(invalid="ignore", divide="ignore"):
        theta = np.where(exp_ > 0, can / exp_, 0.0)
    lam = add / t
    lam[:, 0] = 0.0
    theta[:, 0] = 0.0
    mkt = sum(x.mkt for x in days) / t
    beyond = sum(x.add for x in days)[:, d + 1 :].sum()
    prov = {
        "model": "m0",
        "estimator": "python/mscl_v2/calib/m0.py (pooled Poisson MLE)",
        "days": [x.name for x in days],
        "inputs_sha256": [x.input_sha256 for x in days],
        "seconds": t,
        "max_dist": d,
        "adds_beyond_max_dist": int(beyond),
        "dropped": {k: int(sum(x.dropped.get(k, 0) for x in days)) for k in days[0].dropped},
        "code": code_identity(),
    }
    prov.update(provenance or {})
    return {
        "provenance": prov,
        "add_rate": lam.tolist(),
        "cancel_rate": theta.tolist(),
        "mkt_rate": mkt.tolist(),
        "add_size": _pmf_of(days, "add_sizes"),
        "mkt_size": _pmf_of(days, "mkt_sizes"),
    }


def bootstrap(days: list[DayStats], b: int, seed: int, d: int | None = None) -> list[dict]:
    """Day-block bootstrap draws of the fit (same maximum distance in every draw)."""
    d = d or choose_d(days)
    rng = np.random.default_rng(seed)
    out = []
    for _ in range(b):
        idx = rng.integers(0, len(days), len(days))
        out.append(fit([days[i] for i in idx], d=d, provenance={"bootstrap_days": idx.tolist()}))
    return out


def save(params: dict, path: str | Path) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(params, indent=1) + "\n")
