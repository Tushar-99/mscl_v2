"""Stage 8 increment 7: does the simulated order's own presence suppress price moves toward it?

In the replay the hypothetical order is not in the book; in the simulation it is. If the simulated toward/away
asymmetry of join orders comes from the order sitting in the book (the background reacting to a larger queue, or the
extra volume to clear), it should grow with the order size and vanish for orders one tick behind the best, which do
not change the best queue. Reads the EXP-5 raw outputs (increment 6); nothing is fitted.

    python runs/stage8_inc7/presence.py RAW OUT.json [--arms main,bg]
"""
import argparse
import json
from collections import defaultdict
from pathlib import Path

import numpy as np

from mscl_v2.exp.exp5_analysis import era_of, load_arm

HS = (1.0, 10.0)
PLACE = ("join", "behind", "inside")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("raw", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--arms", default="main,bg")
    a = ap.parse_args()
    res = {}
    for k, arm in enumerate(a.arms.split(",")):
        days, missing = load_arm(a.raw, arm)
        acc = defaultdict(lambda: np.zeros(5))  # (who, era, place, q, h) -> n, away, toward, F, D
        for (sym, date), (E, cE, R, cR, _m) in days.items():
            era = era_of(date)
            col = lambda c: E[:, cE[c]]  # noqa: E731
            R = R[(R[:, cR["status"]] == 1) & (R[:, cR["rejected"]] == 0)]
            ent = R[:, cR["entry"]].astype(int)
            cnt = np.bincount(ent, minlength=len(E)).astype(float)
            keep = (col("crossed") == 0) & (cnt > 0)
            eps, tick, mid0 = col("side"), col("tick"), col("mid_dec")
            qi, pl = col("q_idx").astype(int), col("place").astype(int)
            for h in HS:
                hs = f"{h:g}"
                hv = col("h_s") >= h
                srcs = []
                if k == 0:  # the replay is the same in every arm
                    m = keep & hv
                    srcs.append(("real", m, np.ones(m.sum()), col("exact_first")[m], col(f"ahead_{hs}")[m],
                                 col(f"mid_{hs}")[m], np.flatnonzero(m)))
                mr = keep[ent] & hv[ent]
                e = ent[mr]
                srcs.append((f"sim_{arm}", mr, 1.0 / cnt[e], R[mr, cR["first"]], R[mr, cR[f"ahead_{hs}"]],
                             R[mr, cR[f"mid_{hs}"]], e))
                for who, _m, w, first, ahead, mid, ix in srcs:
                    mv = eps[ix] * (mid - mid0[ix]) / tick[ix]
                    ok = np.isfinite(mv) & np.isfinite(ahead)
                    for p in range(3):
                        for q in range(3):
                            s = ok & (pl[ix] == p) & (qi[ix] == q)
                            if not s.any():
                                continue
                            ws = w[s]
                            acc[(who, era, p, q, h)] += [ws.sum(), (ws * (mv[s] >= 1)).sum(),
                                                         (ws * (mv[s] <= -1)).sum(), (ws * (first[s] <= h)).sum(),
                                                         (ws * (ahead[s] == 0)).sum()]
        for (who, era, p, q, h), v in acc.items():
            res[f"{who}|{era}|{PLACE[p]}|{q}|{h:g}"] = {"n": v[0], "away": v[1] / v[0], "toward": v[2] / v[0],
                                                        "F": v[3] / v[0], "D": v[4] / v[0]}
        res[f"_missing_{arm}"] = missing
    a.out.write_text(json.dumps(res, indent=1))
    print(f"{len(res)} rows")


if __name__ == "__main__":
    main()
