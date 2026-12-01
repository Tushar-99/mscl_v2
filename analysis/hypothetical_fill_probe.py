"""Exact-queue fill of a hypothetical, non-cancelling passive order replayed through real MBO data, compared with
naive fill rules. Grounds MSCL v2 execution validation (execution_validation.md, Experiment 5).

Method (one hypothetical order of Q shares joining the BACK of the best queue at entry event i0; it never cancels):
  Under price-time priority it is filled by
   (a) visible executions at its price against orders that arrived AFTER it (that volume would have hit it first);
   (b) visible executions on its side at a WORSE price (a sweep that traded through its level would have filled it);
   (c) opposite-side limit orders that came to REST at a price that would cross it (in reality nothing at its price
       remained, so such an order would have executed against it).
  'exact' = (a) + (b) + (c). 'upper' additionally counts hidden executions (LOBSTER type 5) on its side at its price.
  'strict' = as 'exact', but (a) only once the displayed queue ahead at entry is exhausted (pure FIFO reading).
  The queue ahead at entry (shares) is the displayed size at that price in the pre-event book.
Naive rules evaluated on the same entries:
  'touch'  filled in full at the first trade at its price or worse on its side (price touched the limit);
  'through' filled in full at the first trade strictly through its price.
Assumption (stated in the output): the hypothetical order does not change anyone else's behaviour (small order).
Usage: python hypothetical_fill_probe.py <lobster_src> <out.json> Q N_ENTRIES TICKER:DATE ...
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numba as nb
import numpy as np

ASK_D, BID_D = 9999999999, -9999999999
LO, HI = 36000.0, 54000.0          # entries 10:00-15:00 so that a 60 s horizon stays before 15:30
HORIZONS = (1.0, 10.0, 60.0)


@nb.njit(cache=False)
def scan(t, typ, size, price, dr, sub_row, i0, side, p, Q, hmax, ahead0):
    """side +1 = hypothetical buy at bid price p, -1 = sell at ask price p. Returns
    (t_first_exact, t_full_exact, t_first_upper, t_touch, t_through, t_first_strict, t_full_strict) as offsets from
    t[i0] (inf = not within hmax). 'strict' credits an execution against a later-arriving order only once the
    displayed queue ahead (ahead0, depleted by cancels and executions of orders resting at entry) is exhausted; the
    gap exact - strict measures executions that a strict FIFO reading cannot explain (priority classes, e.g. Nasdaq
    Extended Life Priority, or reconstruction error)."""
    inf = np.inf
    rem = Q
    rem_u = Q
    rem_s = Q
    ahead = ahead0
    t_first = inf
    t_full = inf
    t_first_u = inf
    t_touch = inf
    t_through = inf
    t_first_s = inf
    t_full_s = inf
    t0 = t[i0]
    n = t.shape[0]
    j = i0 + 1
    while j < n and t[j] - t0 <= hmax:
        ty = typ[j]
        dt = t[j] - t0
        fill = 0.0
        fill_s = 0.0
        if (ty == 2 or ty == 3) and dr[j] == side and price[j] == p and sub_row[j] <= i0:
            ahead = max(0.0, ahead - size[j])                  # an order ahead cancelled
        if ty == 4 and dr[j] == side:
            same = price[j] == p
            worse = (price[j] < p) if side == 1 else (price[j] > p)
            if same or worse:
                if dt < t_touch:
                    t_touch = dt
            if worse and dt < t_through:
                t_through = dt
            if same and sub_row[j] > i0:          # executed order arrived after the hypothetical one
                fill = size[j]
                if ahead <= 0:
                    fill_s = size[j]
            elif same:                            # an order ahead executed
                ahead = max(0.0, ahead - size[j])
            elif worse:
                fill = size[j]
                fill_s = size[j]
        elif ty == 1 and dr[j] == -side:
            crosses = (price[j] <= p) if side == 1 else (price[j] >= p)
            if crosses:
                fill = size[j]
                fill_s = size[j]
        if fill > 0 and rem > 0:
            if t_first == inf:
                t_first = dt
            rem -= min(rem, fill)
            if rem <= 0 and t_full == inf:
                t_full = dt
        if fill_s > 0 and rem_s > 0:
            if t_first_s == inf:
                t_first_s = dt
            rem_s -= min(rem_s, fill_s)
            if rem_s <= 0 and t_full_s == inf:
                t_full_s = dt
        uf = fill
        if ty == 5 and dr[j] == side and price[j] == p:
            uf = uf + size[j]
        if uf > 0 and rem_u > 0:
            if t_first_u == inf:
                t_first_u = dt
            rem_u -= min(rem_u, uf)
        if rem <= 0 and rem_s <= 0 and t_touch < inf and t_through < inf:
            break
        j += 1
    return t_first, t_full, t_first_u, t_touch, t_through, t_first_s, t_full_s


def probe(path: Path, Q: float, n_entries: int, seed: int = 0) -> dict:
    z = np.load(path)
    t = z["time"].astype(np.float64)
    typ = z["type"].astype(np.int64)
    oid = z["oid"].astype(np.int64)
    size = z["size"].astype(np.float64)
    price = z["price"].astype(np.int64)
    dr = z["dir"].astype(np.int64)
    ob = z["ob"]
    n = len(t)
    # row of each order's submission (type 1); -1 for orders resting before the data start (they are 'ahead')
    adds = np.where(typ == 1)[0]
    order = np.argsort(oid[adds], kind="stable")
    keys = oid[adds][order]
    rows = adds[order]
    pos = np.searchsorted(keys, oid)
    pos = np.clip(pos, 0, len(keys) - 1)
    sub_row = np.where(keys[pos] == oid, rows[pos], -1)
    rng = np.random.default_rng(seed)
    cand = np.where((t >= LO) & (t < HI) & (ob[:, 0] < ASK_D) & (ob[:, 2] > BID_D))[0]
    res = []
    for side in (1, -1):
        ent = np.sort(rng.choice(cand, size=n_entries, replace=False))
        for i0 in ent:
            p = int(ob[i0, 2] if side == 1 else ob[i0, 0])
            ahead = float(ob[i0, 3] if side == 1 else ob[i0, 1])
            spr = (ob[i0, 0] - ob[i0, 2]) / 100.0
            out = scan(t, typ, size, price, dr, sub_row, int(i0), side, p, Q, max(HORIZONS), ahead)
            res.append((side, ahead, spr) + tuple(out))
    a = np.array(res, dtype=float)
    ahead = a[:, 1]
    summ = {"file": path.name, "Q": Q, "n_entries": int(len(a)), "horizons_s": list(HORIZONS)}

    def rates(mask):
        d = {}
        for h in HORIZONS:
            d[f"{h:g}s"] = {"exact_any": float(np.mean(a[mask, 3] <= h)), "exact_full": float(np.mean(a[mask, 4] <= h)),
                            "upper_any": float(np.mean(a[mask, 5] <= h)), "touch": float(np.mean(a[mask, 6] <= h)),
                            "through": float(np.mean(a[mask, 7] <= h)),
                            "strict_any": float(np.mean(a[mask, 8] <= h)), "strict_full": float(np.mean(a[mask, 9] <= h))}
        return d

    summ["all"] = rates(np.ones(len(a), bool))
    qs = np.quantile(ahead, [0, 1 / 3, 2 / 3, 1])
    summ["by_queue_ahead_tercile"] = []
    for k in range(3):
        m = (ahead >= qs[k]) & ((ahead < qs[k + 1]) if k < 2 else (ahead <= qs[k + 1]))
        summ["by_queue_ahead_tercile"].append({"q_ahead_shares": [float(qs[k]), float(qs[k + 1])], "n": int(m.sum()),
                                               **rates(m)})
    summ["assumption"] = "hypothetical order does not change other participants' behaviour; never cancels"
    return summ


def main():
    src, dst, Q, N = Path(sys.argv[1]), Path(sys.argv[2]), float(sys.argv[3]), int(sys.argv[4])
    out = []
    for arg in sys.argv[5:]:
        tk, d = arg.split(":")
        r = probe(src / f"{tk}_{d}_lob10.npz", Q, N)
        print(tk, d, json.dumps(r["all"]["10s"]), flush=True)
        out.append(r)
    dst.write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
