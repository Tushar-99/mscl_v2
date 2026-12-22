"""M7: market orders by the queue they hit (Stage 8 increment 8; EV-25, EV-26).

The size half (`M1Params.mkt_take`): per side and bin of the displayed queue at the opposite best (`hawkes.MQ_EDGES`),
templates [r, levels, hidden] of the real aggressor groups that hit a queue of that bin, r = visible executed / queue
before the group. The rate half (optional) is M6 (`M1Params.mkt_queue`, Stage 7 increment 9), refitted jointly with
the baseline and the excitation on the same days (`hawkes.em(qmod=True)`). Both come from the training days of the
leave-one-day-out fold (`provenance.days` of the source parameters); the held-out day is never read.

    python -m mscl_v2.exp.m7 build SRC DST [--rate] [--sym S,...] [--date D,...] [--threads N]
        For every data/flow/params/SRC/<S>/loo_<d>.json (selected by --sym, --date): DST/<S>/loo_<d>.json = SRC +
        mkt_take from the same training days; --rate also refits baseline, excitation and the M6 multipliers.

FLOW_REAL (environment) overrides the real flow-table directory (default data/flow/real).
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import numpy as np

from ..bench.tables import MKT, load_unit
from ..calib import hawkes
from .common import DATA, FLOW_REAL, era_of

TAKE_MIN, TAKE_MAX = 30, 400  # templates per side and bin: fewer → neighbouring bins pooled; more → subsampled
EDGES = tuple(hawkes.MQ_EDGES)


def flow_real() -> Path:
    return Path(os.environ.get("FLOW_REAL", str(FLOW_REAL)))


def take_rows(f: dict) -> np.ndarray:
    """[side index (0 buy, 1 sell), opposite queue, r, levels, hidden] of the market orders of flow rows `f` whose
    opposite best is displayed (queue > 0). As `m1::MktTake`: the queue is the displayed volume at the opposite best
    before the group (a buy hits the best ask)."""
    side = f["side"]
    opp_q = np.nan_to_num(np.where(side > 0, f["qa"], f["qb"]).astype(float))
    m = (f["kind"] == MKT) & (side != 0) & (opp_q > 0)
    return np.stack([np.where(side[m] > 0, 0, 1), opp_q[m], f["vis_qty"][m] / opp_q[m], f["levels"][m].astype(float),
                     f["hid_qty"][m].astype(float)], axis=1)


def mkt_take(rows: np.ndarray, edges=EDGES, seed: int = 0) -> tuple[dict, dict]:
    """The `mkt_take` block from template rows (`take_rows` of the training days): per side and bin the groups of
    that bin; with fewer than TAKE_MIN, the bins on both sides are added until there are enough (else the side's
    groups); at most TAKE_MAX, subsampled with a fixed seed."""
    rng = np.random.default_rng(seed)
    nb = len(edges) + 1
    b = np.searchsorted(np.asarray(edges), rows[:, 1], side="right")
    tpl, diag = [], {"groups": [], "pooled_bins": [], "clear_share": []}
    for k in range(2):
        cells, n_k, pooled, clear = [], [], [], []
        for j in range(nb):
            w = 0
            sel = (rows[:, 0] == k) & (b == j)
            while sel.sum() < TAKE_MIN and w < nb:
                w += 1
                sel = (rows[:, 0] == k) & (np.abs(b - j) <= w)
            if sel.sum() < TAKE_MIN:
                sel = rows[:, 0] == k
            r = rows[sel]
            n_k.append(int(((rows[:, 0] == k) & (b == j)).sum()))
            pooled.append(w)
            clear.append(float(np.mean((r[:, 2] >= 1.0) & (r[:, 3] >= 1))) if len(r) else float("nan"))
            if len(r) > TAKE_MAX:
                r = r[np.sort(rng.choice(len(r), TAKE_MAX, replace=False))]
            if not len(r):
                r = np.array([[k, 0, 1.0, 1.0, 0.0]])
            cells.append([[round(float(x[2]), 6), float(x[3]), float(x[4])] for x in r])
        tpl.append(cells)
        diag["groups"].append(n_k)
        diag["pooled_bins"].append(pooled)
        diag["clear_share"].append(clear)
    return {"edges": list(edges), "tpl": tpl}, diag


def training_days(p: dict) -> list[str]:
    return [d.split()[1] for d in p["provenance"]["days"]]


def build_one(src: Path, dst: Path, rate: bool, threads: int) -> dict:
    p = json.loads(src.read_text())
    sym, left = p["provenance"]["symbol"], p["provenance"]["left_out"]
    days = training_days(p)
    assert left not in days, (src, left)
    t0 = time.time()
    rows, evs, Ts = [], [], []
    if rate:
        from ..calib import m1
        from .m1_screen import bins_path
        bins = json.loads(bins_path(sym, era_of(left)).read_text())["bins"]
    for d in days:
        stem = flow_real() / d / sym
        if rate:
            u = load_unit(stem, parts=("flow", "orders"), orders_alive=True)
            Ts.append(m1.day_stats(u, bins, sym).T)
            evs.append(hawkes.events(u, bins, mq=True))
        else:
            u = load_unit(stem, parts=("flow",), flow_cols=["kind", "side", "qa", "qb", "vis_qty", "levels", "hid_qty"])
        rows.append(take_rows(u.flow))
        del u
    take, diag = mkt_take(np.concatenate(rows))
    q = dict(p)
    prov = dict(p["provenance"])
    if rate:
        init = {"mu": np.array([p["add_rate"][0], p["add_rate"][1], p["mkt_rate"][0], p["mkt_rate"][1]]),
                "season": np.array([p["season"]["add"][0], p["season"]["add"][1], p["season"]["mkt"][0],
                                    p["season"]["mkt"][1]]),
                "alpha": np.array(p["hawkes"]["alpha"])}
        fit = hawkes.em(evs, np.stack(Ts), p, iters=150, init=init, qmod=True, accel="squarem", threads=threads)
        q = hawkes.add_to_params(p, fit)
        prov = dict(q["provenance"])
        prov["m7_rate"] = {"loglik_from": p["provenance"]["hawkes"]["loglik"], "loglik": fit["loglik"][-1],
                           "iterations": fit["iterations"], "f": fit["fq"][:, :-1].tolist()}
    q["mkt_take"] = take
    prov["m7"] = {"source": str(src), "training_days": days, "rate": rate, "take_min": TAKE_MIN, "take_max": TAKE_MAX,
                  **diag, "seconds": round(time.time() - t0, 1)}
    q["provenance"] = prov
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(".tmp")
    tmp.write_text(json.dumps(q))
    tmp.rename(dst)
    return prov["m7"]


def build(argv: list[str]) -> None:
    src_m, dst_m = argv[0], argv[1]
    rate = "--rate" in argv
    opt = lambda k: argv[argv.index(k) + 1].split(",") if k in argv else None  # noqa: E731
    syms, dates = opt("--sym"), opt("--date")
    threads = int(opt("--threads")[0]) if "--threads" in argv else 1
    root = DATA / "flow" / "params"
    for src in sorted((root / src_m).glob("*/loo_*.json")):
        sym, date = src.parent.name, src.stem[4:]
        if (syms and sym not in syms) or (dates and date not in dates):
            continue
        dst = root / dst_m / sym / src.name
        if dst.exists():
            print("exists", dst, flush=True)
            continue
        m = build_one(src, dst, rate, threads)
        print(f"{sym} {date}: {m['seconds']} s, groups {sum(map(sum, m['groups']))}, pooled {m['pooled_bins']}",
              flush=True)


if __name__ == "__main__":
    cmd = sys.argv[1]
    {"build": build}[cmd](sys.argv[2:])
