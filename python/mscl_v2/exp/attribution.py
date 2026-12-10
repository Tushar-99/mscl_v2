"""Stage 8 increment 7, step 2: how the queue ahead of a resting order is removed, real replay vs simulation.

Reads EXP-5 raw outputs written by the `exp5` driver with attribution columns (Stage 8 increment 7; both the entry
table, from the real stream, and the run table, from the simulation, carry them):

  xa_h, ca_h   queue ahead removed by executions / by cancels and reduces by h (cumulative; capped by the queue)
  xl_h, nb_h   visible executed quantity at the order's price and side by h, and its distinct execution timestamps
  t_dep        time the queue ahead is first used up; dep_cause 1 execution, 2 cancel, 3 nothing ahead, 0 not used up
  dep_batch    executed quantity at the price in the batch that used the queue up (cause 1)
  t_impr       first add on the order's side at a better price

Join orders only (placement 0, not crossed, queue ahead > 0 at arrival). Replay rows are entries (exact rule for
fills); simulation rows are runs weighted 1 / seeds of their entry. Nothing is fitted.

Usage: python -m mscl_v2.exp.attribution RAW OUT.json [--md OUT.md]
"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

import numpy as np

from mscl_v2.exp.exp5_analysis import era_of, load_arm

HS = (0.1, 1.0, 10.0, 60.0)
# (name, description) of the reported statistics; every one is a weighted mean of a per-row value
STATS = (
    ("xa_share", "share of the queue ahead removed by executions"),
    ("ca_share", "share of the queue ahead removed by cancels"),
    ("xl_rel", "executed quantity at the price / queue ahead at arrival"),
    ("nb", "execution batches at the price"),
    ("dep_exec", "P(queue used up by an execution)"),
    ("dep_cancel", "P(queue used up by a cancel)"),
    ("fill_after_exec", "P(fill | used up by an execution)"),
    ("fill_after_cancel", "P(fill | used up by a cancel)"),
    ("sweep", "P(depleting batch ≥ 1.5 × queue ahead at arrival | used up by an execution)"),
    ("impr", "P(better price on the order's side)"),
    ("fill", "P(fill)"),
)


def _rows(X, c, first, a0, h):
    """Per-row values (NaN where undefined) at horizon h."""
    hs = f"{h:g}"
    xa, ca, xl, nb = (X[:, c[f"{k}_{hs}"]] for k in ("xa", "ca", "xl", "nb"))
    td, cause, batch, ti = (X[:, c[k]] for k in ("t_dep", "dep_cause", "dep_batch", "t_impr"))
    dep = td <= h
    de, dc = dep & (cause == 1), dep & (cause == 2)
    F = (first <= h).astype(float)
    nan = np.full(len(X), np.nan)
    return {
        "xa_share": xa / a0,
        "ca_share": ca / a0,
        "xl_rel": xl / a0,
        "nb": nb,
        "dep_exec": de.astype(float),
        "dep_cancel": dc.astype(float),
        "fill_after_exec": np.where(de, F, nan),
        "fill_after_cancel": np.where(dc, F, nan),
        "sweep": np.where(de, (batch >= 1.5 * a0).astype(float), nan),
        "impr": (ti <= h).astype(float),
        "fill": F,
    }


def analyse(raw: Path, arms: tuple[str, ...] = ("main", "bg")) -> dict:
    """The replay rows come from the first arm's entry tables (identical in every arm)."""
    acc = defaultdict(lambda: defaultdict(lambda: np.zeros(2)))  # (who, sym, era, small, h) -> stat -> [Σw x, Σw]
    days_n = {}
    for arm in arms:
        days, missing = load_arm(raw, arm)
        days_n[arm] = {"stock_days": len(days), "missing": missing}
        for (sym, date), (E, cE, R, cR, _m) in days.items():
            if "xa_1" not in cE:
                raise SystemExit(f"{sym} {date}: no attribution columns (run the increment-7 driver)")
            era = era_of(date)
            col = lambda k: E[:, cE[k]]  # noqa: E731
            ok = (R[:, cR["status"]] == 1) & (R[:, cR["rejected"]] == 0)
            R = R[ok]
            ent = R[:, cR["entry"]].astype(int)
            cnt = np.bincount(ent, minlength=len(E)).astype(float)
            keep = (col("crossed") == 0) & (cnt > 0) & (col("place") == 0) & (col("ahead0") > 0)
            small = col("q_idx") < 2
            a0 = col("ahead0")
            # each run is normalised by its own queue ahead at arrival (the simulated queue can be longer than the
            # real one: the warm-started book is not always the real book at t_a)
            s0 = R[:, cR["ahead_0"]]
            srcs = [("sim_" + arm, R, cR, R[:, cR["first"]], s0, keep[ent] & (s0 > 0), small[ent], 1.0 / cnt[ent],
                     col("h_s")[ent])]
            if arm == arms[0]:
                srcs.append(("real", E, cE, col("exact_first"), a0, keep, small, np.ones(len(E)), col("h_s")))
            for who, X, c, first, aa, kp, sm, w, hmax in srcs:
                for h in HS:
                    m = kp & (hmax >= h)
                    vals = _rows(X[m], c, first[m], aa[m], h)
                    for k, v in vals.items():
                        okv = np.isfinite(v)
                        for s_ in (True, False):
                            sel = okv & (sm[m] == s_)
                            a = acc[(who, sym, era, s_, h)][k]
                            a += [(w[m][sel] * v[sel]).sum(), w[m][sel].sum()]
    rows = []
    for (who, sym, era, s_, h), st in sorted(acc.items(), key=lambda x: str(x[0])):
        rows.append({"who": who, "symbol": sym, "era": era, "small": s_, "h": h} |
                    {k: (float(v[0] / v[1]) if v[1] > 0 else None) for k, v in st.items()} |
                    {"n": float(st["fill"][1])})
    pooled = defaultdict(lambda: defaultdict(lambda: np.zeros(2)))
    for (who, sym, era, s_, h), st in acc.items():
        if s_:
            for k, v in st.items():
                pooled[(who, era, h)][k] += v
    prow = [{"who": who, "era": era, "h": h} | {k: (float(v[0] / v[1]) if v[1] > 0 else None) for k, v in st.items()}
            for (who, era, h), st in sorted(pooled.items(), key=lambda x: str(x[0]))]
    return {"arms": days_n, "arm_names": list(arms), "rows": rows, "pooled_small": prow, "stats": dict(STATS)}


def to_md(res: dict) -> str:
    f = lambda x: "–" if x is None else f"{x:.3f}"  # noqa: E731
    arms = res.get("arm_names", ["main", "bg"])
    names = {"main": "selected", "bg": "background alone"}
    who_name = {"real": "replay"} | {f"sim_{a}": f"sim ({names.get(a, a)})" for a in arms}
    whos = ["real"] + [f"sim_{a}" for a in arms]
    L = ["# How the queue ahead is removed: replay vs simulation (join orders)", "",
         "Stock-days: " + ", ".join(f"{names.get(a, a)} {res['arms'][a]['stock_days']}" for a in arms) + ".",
         "", "Statistics:", ""]
    L += [f"* `{k}`: {d}" for k, d in STATS] + [""]
    L += ["## Pooled over stocks, 1 lot and median ADD", ""]
    keys = [k for k, _ in STATS]
    L += ["| Era | h (s) | Source | " + " | ".join(keys) + " |", "|---|---|---|" + "---|" * len(keys)]
    for era in ("A", "C"):
        for h in HS:
            for who in whos:
                r = next((x for x in res["pooled_small"] if x["who"] == who and x["era"] == era and x["h"] == h),
                         None)
                if r:
                    L.append(f"| {era} | {h:g} | {who_name[who]} | " + " | ".join(f(r.get(k)) for k in keys) + " |")
    L += ["", "## By stock-era, 1 lot and median ADD, h = 1 s (" + " / ".join(who_name[w] for w in whos) + ")", "",
          "| Stock-era | xa_share | ca_share | xl_rel | dep_exec | dep_cancel | fill_after_cancel | impr | fill |",
          "|---|---|---|---|---|---|---|---|---|"]
    by = {(r["who"], r["symbol"], r["era"], r["small"], r["h"]): r for r in res["rows"]}
    for era in ("A", "C"):
        for sym in sorted({r["symbol"] for r in res["rows"]}):
            rs = [by.get((w, sym, era, True, 1.0)) for w in whos]
            if all(rs):
                L.append(f"| {sym} {era} | " + " | ".join(
                    " / ".join(f(r.get(k)) for r in rs) for k in
                    ("xa_share", "ca_share", "xl_rel", "dep_exec", "dep_cancel", "fill_after_cancel", "impr", "fill"))
                    + " |")
    return "\n".join(L) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("raw", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--md", type=Path)
    ap.add_argument("--arms", default="main,bg", help="comma-separated arm directories; the replay comes from the first")
    a = ap.parse_args()
    res = analyse(a.raw, tuple(a.arms.split(",")))
    a.out.write_text(json.dumps(res, indent=1))
    md = to_md(res)
    if a.md:
        a.md.write_text(md)
    print(md)


if __name__ == "__main__":
    main()
