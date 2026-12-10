"""Stage 8 increment 7: the no-order control. How does the simulated price move at the EXP-5 entries without the order?

The background-alone arm is run twice on the same entries, seeds and parameters: with the hypothetical order
(increment 6, `runs/stage8_inc6/raw/bg`) and without it (`exp5 --no-order`, `runs/stage8_inc7/noorder/bg`). The
replay never has the order in the book. For each entry the side, the price and the tick are the order's, so
"toward" (the mid moved >= 1 tick toward the order's price: down for a buy) and "away" are defined in all three.
By symmetry of the design (the side is drawn independently of the book), toward and away are equal in expectation
when the order is absent; any asymmetry with the order is caused by the order being in the simulated book.

    python runs/stage8_inc7/noorder.py WITH_RAW NO_RAW OUT.json [--md OUT.md]
"""
import argparse
import json
from collections import defaultdict
from pathlib import Path

import numpy as np

from mscl_v2.exp.exp5_analysis import era_of, load_arm

HS = (0.1, 1.0, 10.0)
PLACE = ("join", "behind", "inside")


def runs_by_entry(E, cE, R, cR, h):
    """Per-entry mean of the away / toward indicators over the successful runs (NaN if none)."""
    R = R[(R[:, cR["status"]] == 1) & (R[:, cR["rejected"]] == 0)]
    ent = R[:, cR["entry"]].astype(int)
    eps, tick, mid0 = E[:, cE["side"]], E[:, cE["tick"]], E[:, cE["mid_dec"]]
    mv = eps[ent] * (R[:, cR[f"mid_{h:g}"]] - mid0[ent]) / tick[ent]
    ok = np.isfinite(mv)
    n = np.bincount(ent[ok], minlength=len(E)).astype(float)
    aw = np.bincount(ent[ok], weights=(mv[ok] >= 1), minlength=len(E))
    tw = np.bincount(ent[ok], weights=(mv[ok] <= -1), minlength=len(E))
    with np.errstate(invalid="ignore", divide="ignore"):
        return aw / n, tw / n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("with_raw", type=Path)
    ap.add_argument("no_raw", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--md", type=Path)
    a = ap.parse_args()
    W, _mw = load_arm(a.with_raw, "bg")
    N, mn = load_arm(a.no_raw, "bg")
    acc = defaultdict(lambda: np.zeros(7))  # (era, place, q, h) -> n, away/toward replay, with, without
    acc_s = defaultdict(lambda: np.zeros(7))  # (sym, era, h), join orders q < 2
    days = sorted(set(W) & set(N))
    for key in days:
        sym, date = key
        era = era_of(date)
        E, cE, Rw, cRw, _ = W[key]
        E2, cE2, Rn, cRn, _ = N[key]
        assert len(E) == len(E2) and np.array_equal(E[:, cE["t_a"]], E2[:, cE2["t_a"]]), key
        keep = E[:, cE["crossed"]] == 0
        pl, qi = E[:, cE["place"]].astype(int), E[:, cE["q_idx"]].astype(int)
        eps, tick, mid0 = E[:, cE["side"]], E[:, cE["tick"]], E[:, cE["mid_dec"]]
        for h in HS:
            mvr = eps * (E[:, cE[f"mid_{h:g}"]] - mid0) / tick
            ra, rt = (mvr >= 1).astype(float), (mvr <= -1).astype(float)
            wa, wt = runs_by_entry(E, cE, Rw, cRw, h)
            na, nt = runs_by_entry(E2, cE2, Rn, cRn, h)
            ok = keep & (E[:, cE["h_s"]] >= min(h, 10.0)) & np.isfinite(mvr) & np.isfinite(wa) & np.isfinite(na)
            for p in range(3):
                for q in range(3):
                    s = ok & (pl == p) & (qi == q)
                    acc[(era, p, q, h)] += [s.sum(), ra[s].sum(), rt[s].sum(), wa[s].sum(), wt[s].sum(),
                                            na[s].sum(), nt[s].sum()]
            s = ok & (pl == 0) & (qi < 2)
            acc_s[(sym, era, h)] += [s.sum(), ra[s].sum(), rt[s].sum(), wa[s].sum(), wt[s].sum(), na[s].sum(),
                                     nt[s].sum()]
    names = ("away_replay", "toward_replay", "away_with", "toward_with", "away_without", "toward_without")
    res = {"stock_days": len(days), "missing_no_order": mn,
           "rows": [{"era": e, "place": PLACE[p], "q_idx": q, "h": h, "n": v[0]} | dict(zip(names, v[1:] / v[0]))
                    for (e, p, q, h), v in sorted(acc.items()) if v[0] > 0],
           "by_stock": [{"symbol": s, "era": e, "h": h, "n": v[0]} | dict(zip(names, v[1:] / v[0]))
                        for (s, e, h), v in sorted(acc_s.items()) if v[0] > 0]}
    # pooled: join orders, 1 lot and median ADD
    pool = defaultdict(lambda: np.zeros(7))
    for (e, p, q, h), v in acc.items():
        if p == 0 and q < 2:
            pool[(e, h)] += v
    res["pooled_join_small"] = [{"era": e, "h": h, "n": v[0]} | dict(zip(names, v[1:] / v[0]))
                                for (e, h), v in sorted(pool.items())]
    a.out.write_text(json.dumps(res, indent=1))
    f = lambda x: f"{x:.3f}"  # noqa: E731
    L = [f"# No-order control ({len(days)} stock-days, background alone; join orders, 1 lot and median ADD)", "",
         "| Era | h (s) | away / toward, replay | away / toward, sim with the order | away / toward, sim without it |",
         "|---|---|---|---|---|"]
    for r in res["pooled_join_small"]:
        L.append(f"| {r['era']} | {r['h']:g} | {f(r['away_replay'])} / {f(r['toward_replay'])} | "
                 f"{f(r['away_with'])} / {f(r['toward_with'])} | {f(r['away_without'])} / {f(r['toward_without'])} |")
    L += ["", "## By placement and size, h = 1 s", "",
          "| Era | Placement | Q | away / toward, replay | with the order | without it |", "|---|---|---|---|---|---|"]
    for r in res["rows"]:
        if r["h"] == 1.0:
            L.append(f"| {r['era']} | {r['place']} | {r['q_idx']} | {f(r['away_replay'])} / {f(r['toward_replay'])} | "
                     f"{f(r['away_with'])} / {f(r['toward_with'])} | {f(r['away_without'])} / {f(r['toward_without'])} |")
    L += ["", "## By stock-era, join orders, h = 1 s", "",
          "| Stock-era | away / toward, replay | with the order | without it |", "|---|---|---|---|"]
    for r in res["by_stock"]:
        if r["h"] == 1.0:
            L.append(f"| {r['symbol']} {r['era']} | {f(r['away_replay'])} / {f(r['toward_replay'])} | "
                     f"{f(r['away_with'])} / {f(r['toward_with'])} | {f(r['away_without'])} / {f(r['toward_without'])} |")
    md = "\n".join(L) + "\n"
    if a.md:
        a.md.write_text(md)
    print(md)


if __name__ == "__main__":
    main()
