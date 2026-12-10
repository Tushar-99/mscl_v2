"""Stage 8 increment 7, step 1: where do the missing simulated fills of EXP-5 go? (G8 kept open; diagnosis only.)

Reads the EXP-5 raw outputs (no new runs) and splits the fill of a join order into three parts, in the exact-rule
replay and in the simulation, at h = 0.1, 1, 10, 60 s after arrival:

  D(h)   the queue ahead is used up by h (A(h) = 0; a filled order counts as used up),
  F|D    a fill by h given D(h),
  F|¬D   a fill by h without D(h) (trade-through or a crossing order),
  away   the mid moved at least one tick away from the order by h (up for a buy, down for a sell),
  toward the mid moved at least one tick toward the order.

P(F) = P(D)·P(F|D) + P(¬D)·P(F|¬D). If P(D) matches and P(F|D) is low, the simulation lacks trades reaching the
order after the queue ahead is gone; if P(D) is low, the queue ahead is not used up; `away` / `toward` show whether
the simulated price leaves the order more often. Replay values per entry; simulation per run (each entry weighted
equally over its seeds). Nothing is fitted.

Usage: python -m mscl_v2.exp.underfill RAW OUT.json [--arm main|bg] [--md OUT.md]
"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

import numpy as np

from mscl_v2.exp.exp5_analysis import QNAMES, era_of, load_arm

HS = (0.1, 1.0, 10.0, 60.0)
PARTS = ("F", "D", "F|D", "F|notD", "away", "toward", "F|toward", "F|notaway")


def _parts(first, ahead, mid, mid0, eps, tick, h):
    """Indicators per row (NaN where undefined)."""
    F = (first <= h).astype(float)
    D = (ahead == 0).astype(float)
    D[~np.isfinite(ahead)] = np.nan
    mv = eps * (mid - mid0) / tick
    away = np.where(np.isfinite(mv), (mv >= 1).astype(float), np.nan)
    toward = np.where(np.isfinite(mv), (mv <= -1).astype(float), np.nan)
    return F, D, away, toward


def _acc(acc, w, F, D, away, toward):
    """Weighted sums for the ratios (w: row weight)."""
    ok = np.isfinite(D) & np.isfinite(away)
    w, F, D, away, toward = w[ok], F[ok], D[ok], away[ok], toward[ok]
    acc["n"] += w.sum()
    acc["F"] += (w * F).sum()
    acc["D"] += (w * D).sum()
    acc["FD"] += (w * F * D).sum()
    acc["FnD"] += (w * F * (1 - D)).sum()
    acc["away"] += (w * away).sum()
    acc["toward"] += (w * toward).sum()
    acc["Ft"] += (w * F * toward).sum()
    acc["Fna"] += (w * F * (1 - away)).sum()


def _ratios(a):
    n = a["n"]
    if n <= 0:
        return {k: float("nan") for k in PARTS} | {"n": 0.0}
    nd = n - a["D"]
    return {
        "n": n,
        "F": a["F"] / n,
        "D": a["D"] / n,
        "F|D": a["FD"] / a["D"] if a["D"] > 0 else float("nan"),
        "F|notD": a["FnD"] / nd if nd > 0 else float("nan"),
        "away": a["away"] / n,
        "toward": a["toward"] / n,
        "F|toward": a["Ft"] / a["toward"] if a["toward"] > 0 else float("nan"),
        "F|notaway": a["Fna"] / (n - a["away"]) if n - a["away"] > 0 else float("nan"),
    }


def analyse(raw: Path, arm: str = "main") -> dict:
    days, missing = load_arm(raw, arm)
    new = lambda: defaultdict(float)  # noqa: E731
    acc = defaultdict(new)  # (who, sym, era, q_idx, h) -> sums
    for (sym, date), (E, cE, R, cR, _m) in days.items():
        era = era_of(date)
        col = lambda k: E[:, cE[k]]  # noqa: E731
        ok_r = (R[:, cR["status"]] == 1) & (R[:, cR["rejected"]] == 0)
        R = R[ok_r]
        ent = R[:, cR["entry"]].astype(int)
        cnt = np.bincount(ent, minlength=len(E)).astype(float)
        keep = (col("crossed") == 0) & (cnt > 0) & (col("place") == 0)  # join orders
        eps, tick, mid0 = col("side"), col("tick"), col("mid_dec")
        qi = col("q_idx").astype(int)
        rk = keep[ent]
        for h in HS:
            hs = f"{h:g}"
            hv = col("h_s") >= h
            # replay (exact rule), one row per entry
            m = keep & hv
            F, D, aw, tw = _parts(col("exact_first")[m], col(f"ahead_{hs}")[m], col(f"mid_{hs}")[m], mid0[m],
                                  eps[m], tick[m], h)
            for q in range(3):
                s = qi[m] == q
                _acc(acc[("real", sym, era, q, h)], np.ones(s.sum()), F[s], D[s], aw[s], tw[s])
            # simulation, one row per run, weight 1 / seeds of its entry
            mr = rk & hv[ent]
            e = ent[mr]
            F, D, aw, tw = _parts(R[mr, cR["first"]], R[mr, cR[f"ahead_{hs}"]], R[mr, cR[f"mid_{hs}"]], mid0[e],
                                  eps[e], tick[e], h)
            w = 1.0 / cnt[e]
            for q in range(3):
                s = qi[e] == q
                _acc(acc[("sim", sym, era, q, h)], w[s], F[s], D[s], aw[s], tw[s])
    rows = []
    for (who, sym, era, q, h), a in sorted(acc.items()):
        rows.append({"who": who, "symbol": sym, "era": era, "q_idx": q, "h": h} | _ratios(a))
    # pooled over stocks (sums), small sizes (1 lot + median ADD)
    pooled = defaultdict(new)
    for (who, sym, era, q, h), a in acc.items():
        if q < 2:
            for k, v in a.items():
                pooled[(who, era, h)][k] += v
    prow = [{"who": who, "era": era, "h": h} | _ratios(a) for (who, era, h), a in sorted(pooled.items())]
    return {"arm": arm, "stock_days": len(days), "missing": missing, "rows": rows, "pooled_small": prow}


def to_md(res: dict) -> str:
    f = lambda x: "–" if not np.isfinite(x) else f"{x:.3f}"  # noqa: E731
    L = [f"# EXP-5 under-fill decomposition (arm {res['arm']}, {res['stock_days']} stock-days, join orders)", "",
         "## Pooled over stocks, 1 lot and median ADD (replay = exact rule)", "",
         "| Era | h (s) | Source | P(F) | P(D) | P(F given D) | P(F given not D) | P(away) | P(toward) "
         "| P(F given toward) | P(F given not away) |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    for era in ("A", "C"):
        for h in HS:
            for who in ("real", "sim"):
                r = next((x for x in res["pooled_small"] if x["who"] == who and x["era"] == era and x["h"] == h),
                         None)
                if r:
                    L.append(f"| {era} | {h:g} | {'replay' if who == 'real' else 'sim'} | " +
                             " | ".join(f(r[k]) for k in PARTS) + " |")
    L += ["", "## By stock-era and size, h = 1 s and 10 s", "",
          "| Stock-era | Q | h | P(F) real / sim | P(D) real / sim | P(F given D) real / sim | P(away) real / sim |",
          "|---|---|---|---|---|---|---|"]
    by = {(r["who"], r["symbol"], r["era"], r["q_idx"], r["h"]): r for r in res["rows"]}
    for era in ("A", "C"):
        for sym in sorted({r["symbol"] for r in res["rows"]}):
            for q in range(3):
                for h in (1.0, 10.0):
                    a, b = by.get(("real", sym, era, q, h)), by.get(("sim", sym, era, q, h))
                    if a and b:
                        L.append(f"| {sym} {era} | {QNAMES[q]} | {h:g} | " + " | ".join(
                            f"{f(a[k])} / {f(b[k])}" for k in ("F", "D", "F|D", "away")) + " |")
    return "\n".join(L) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("raw", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--arm", default="main")
    ap.add_argument("--md", type=Path)
    a = ap.parse_args()
    res = analyse(a.raw, a.arm)
    a.out.write_text(json.dumps(res, indent=1))
    if a.md:
        a.md.write_text(to_md(res))
    print(to_md(res).split("\n## By")[0])


if __name__ == "__main__":
    main()
