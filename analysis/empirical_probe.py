"""Empirical probe of order-level Nasdaq TotalView-ITCH rebuilds (LOBSTER format) to ground MSCL v2 design choices.

Read-only on mscl_lob/data/lobster_src. For each stock-day it measures, over 10:00-15:30:
  * event mix (LOBSTER types 1-7), cancel-to-trade and order-to-trade ratios;
  * hidden-execution share of executed volume (type 5 vs 4 + 5);
  * timestamp collisions (share of messages sharing an exact ns time stamp with the previous message);
  * spread distribution in ticks; share of sizes that are round lots (multiples of 100) and odd lots (< 100);
  * order fates for orders submitted in the window: share with any fill, full fill, cancelled without fill;
  * lifetime of cancelled-without-fill orders (quantiles; share cancelled within 1 ms / 10 ms / 100 ms / 1 s);
  * FIFO check: among orders whose whole life is observed, is each visible execution against the OLDEST resting
    known order at that price (price-time priority)?
  * queue position at entry vs outcome for orders joining the best quote: P(any fill) and P(full fill) by bucket of
    the queue ahead (shares already resting at that price before the add, from the pre-event book).

Usage:  python empirical_probe.py <lobster_src dir> <out.json> TICKER:DATE [TICKER:DATE ...]
"""
from __future__ import annotations

import json
import sys
from collections import OrderedDict
from pathlib import Path

import numpy as np

ASK_D, BID_D = 9999999999, -9999999999
LO, HI = 36000.0, 55800.0


def probe(path: Path) -> dict:
    z = np.load(path)
    t, typ, oid, size, price, dr, ob = (z["time"], z["type"], z["oid"], z["size"], z["price"], z["dir"], z["ob"])
    n = len(t)
    ob_pre = np.vstack([ob[:1], ob[:-1]])
    win = (t >= LO) & (t < HI)
    out: dict = {"file": path.name, "n_rows_window": int(win.sum())}
    # ---- event mix
    cnt = {int(k): int(v) for k, v in zip(*np.unique(typ[win], return_counts=True))}
    out["type_counts"] = cnt
    n_add = cnt.get(1, 0)
    n_can = cnt.get(2, 0) + cnt.get(3, 0)
    n_exe = cnt.get(4, 0) + cnt.get(5, 0)
    out["cancel_to_trade"] = n_can / max(n_exe, 1)
    out["order_to_trade"] = n_add / max(n_exe, 1)
    v4 = float(size[win & (typ == 4)].sum())
    v5 = float(size[win & (typ == 5)].sum())
    out["hidden_exec_volume_share"] = v5 / max(v4 + v5, 1)
    # ---- timestamps
    same = np.r_[False, np.diff(t) == 0]
    out["share_same_timestamp_as_previous"] = float(same[win].mean())
    # ---- spread in ticks (1 tick = 1 cent = 100 price units)
    two = (ob[:, 0] < ASK_D) & (ob[:, 2] > BID_D)
    spr = (ob[win & two, 0] - ob[win & two, 2]) / 100.0
    out["spread_ticks_quantiles"] = {q: float(np.quantile(spr, q)) for q in (0.1, 0.5, 0.9, 0.99)}
    out["spread_share_1tick"] = float(np.mean(np.isclose(spr, 1.0)))
    out["median_mid_usd"] = float(np.median((ob[win & two, 0] + ob[win & two, 2]) / 2e4))
    # ---- sizes
    s_add = size[win & (typ == 1)]
    out["add_size_quantiles"] = {q: float(np.quantile(s_add, q)) for q in (0.1, 0.5, 0.9, 0.99)}
    out["add_share_round_lot"] = float(np.mean(s_add % 100 == 0))
    out["add_share_odd_lot"] = float(np.mean(s_add < 100))
    # ---- order-level pass: fates, lifetimes, FIFO, queue position
    book = {1: {}, -1: {}}                     # side -> price -> OrderedDict(oid -> remaining) of KNOWN orders
    info = {}                                  # oid -> [t_sub, side, price, size0, filled, q_ahead, at_best, in_win]
    fifo_ok = fifo_bad = fifo_unknown = 0
    life_cancel = []
    for i in range(n):
        ty = int(typ[i])
        if ty == 1:
            s = int(dr[i])
            p = int(price[i])
            lvl = book[s].setdefault(p, OrderedDict())
            # queue ahead from the pre-event book (all resting shares at that price, known or not)
            q_ahead = np.nan
            at_best = False
            if s == 1 and ob_pre[i, 2] > BID_D:
                at_best = p == ob_pre[i, 2]
                for j in range(10):
                    if ob_pre[i, 4 * j + 2] == p:
                        q_ahead = float(ob_pre[i, 4 * j + 3])
                        break
            elif s == -1 and ob_pre[i, 0] < ASK_D:
                at_best = p == ob_pre[i, 0]
                for j in range(10):
                    if ob_pre[i, 4 * j] == p:
                        q_ahead = float(ob_pre[i, 4 * j + 1])
                        break
            if np.isnan(q_ahead):
                q_ahead = 0.0 if not at_best else np.nan
            lvl[int(oid[i])] = int(size[i])
            info[int(oid[i])] = [float(t[i]), s, p, int(size[i]), 0, q_ahead, at_best, bool(win[i]), None]
        elif ty in (2, 3, 4):
            o = int(oid[i])
            s = int(dr[i])
            p = int(price[i])
            lvl = book[s].get(p)
            known = lvl is not None and o in lvl
            if ty == 4:
                if known and win[i]:
                    head = next(iter(lvl))
                    if head == o:
                        fifo_ok += 1
                    else:
                        fifo_bad += 1
                elif win[i]:
                    fifo_unknown += 1
                if o in info:
                    info[o][4] += int(size[i])
                    if info[o][8] is None:
                        info[o][8] = float(t[i]) - info[o][0]
            if known:
                lvl[o] -= int(size[i])
                if lvl[o] <= 0 or ty == 3:
                    del lvl[o]
                    if not lvl:
                        del book[s][p]
            if ty == 3 and o in info:
                rec = info[o]
                if rec[4] == 0 and rec[7]:
                    life_cancel.append(float(t[i]) - rec[0])
                rec.append("cancelled")
    out["fifo"] = {"exec_head_of_known_queue": fifo_ok, "exec_not_head": fifo_bad, "exec_unknown_order": fifo_unknown,
                   "share_fifo_consistent": fifo_ok / max(fifo_ok + fifo_bad, 1)}
    lc = np.array(life_cancel)
    out["cancel_without_fill_lifetime_s_quantiles"] = {q: float(np.quantile(lc, q)) for q in (0.1, 0.25, 0.5, 0.75, 0.9)}
    out["cancel_without_fill_share_within"] = {k: float(np.mean(lc < v)) for k, v in
                                               (("1ms", 1e-3), ("10ms", 1e-2), ("100ms", 0.1), ("1s", 1.0),
                                                ("10s", 10.0))}
    recs = [r for r in info.values() if r[7] and r[0] < HI - 600]        # submitted in window, >= 10 min to go
    filled_any = np.array([r[4] > 0 for r in recs])
    filled_full = np.array([r[4] >= r[3] for r in recs])
    out["orders_submitted_window"] = len(recs)
    out["share_orders_any_fill"] = float(filled_any.mean())
    out["share_orders_full_fill"] = float(filled_full.mean())
    # queue position at entry for orders joining the best quote (price == best on own side)
    jb = [r for r in recs if r[6] and np.isfinite(r[5])]
    qa = np.array([r[5] for r in jb])
    anyf = np.array([r[4] > 0 for r in jb])
    full = np.array([r[4] >= r[3] for r in jb])
    ttf = np.array([r[8] if r[8] is not None else np.nan for r in jb])
    edges = np.quantile(qa, [0, 0.2, 0.4, 0.6, 0.8, 1.0])
    buckets = []
    for k in range(5):
        lo, hi = edges[k], edges[k + 1]
        sel = (qa >= lo) & ((qa < hi) if k < 4 else (qa <= hi))
        if sel.sum() == 0:
            continue
        buckets.append({"q_ahead_shares": [float(lo), float(hi)], "n": int(sel.sum()),
                        "p_any_fill": float(anyf[sel].mean()), "p_full_fill": float(full[sel].mean()),
                        "median_time_to_first_fill_s": float(np.nanmedian(ttf[sel])) if np.isfinite(ttf[sel]).any()
                        else None})
    out["join_best_by_queue_ahead_quintile"] = buckets
    out["join_best_n"] = len(jb)
    return out


def main():
    src, dst = Path(sys.argv[1]), Path(sys.argv[2])
    res = []
    for arg in sys.argv[3:]:
        tk, d = arg.split(":")
        r = probe(src / f"{tk}_{d}_lob10.npz")
        print(json.dumps({k: r[k] for k in ("file", "share_fifo_consistent" if False else "file")}), flush=True)
        res.append(r)
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
