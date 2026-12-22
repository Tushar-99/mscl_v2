"""Exploratory out-of-venue check of the confirmation study (runs/confirm/PREREGISTRATION.md §2).

Nasdaq BX and PSX publish ITCH 5.0 in the same format as Nasdaq. Their sample days of era A are replayed by the same
engine (`scripts/cluster/n65_venues.sh`): this summarises the replay integrity reports (clean replay, crossed books,
executions away from the best price) and the FIFO share (share of visible executions that hit the oldest visible order
at their price), next to Nasdaq's on the same symbol-days. No model is fitted and nothing is simulated.

    python -m mscl_v2.exp.venues OUT          writes OUT.json and OUT.md
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

from .common import DATA

VENUES = ("BX", "PSX")
PSX_PRICE_TIME = "2019-11-01"   # PSX allocated pro rata by size before this day, by price/time from it (NOTES_AFTER_FREEZE)


def _load(p: Path) -> dict | None:
    if not p.exists():
        return None
    return json.loads(p.read_text())


def _row(j: dict) -> dict:
    ig = j["integrity"]
    n_fifo = ig["fifo_oldest"] + ig["fifo_not_oldest"]
    return {"clean": bool(j["clean"]), "messages": ig["messages"], "exec_visible": ig["exec_visible_regular"],
            "fifo_oldest": ig["fifo_oldest"], "fifo_n": n_fifo,
            "fifo_share": ig["fifo_oldest"] / n_fifo if n_fifo else float("nan"),
            "crossed_regular": ig["crossed_regular"], "exec_off_best": ig["exec_off_best"],
            "replay_anomalies": ig["replay_anomalies"], "trades": j["engine"]["trades"]}


def summarise(out: Path) -> dict:
    rows = []
    for v in VENUES:
        for f in sorted((DATA / "venues" / "itch" / v).glob("*/*.integrity.json")):
            d, s = f.parent.name, f.name.split(".")[0]
            r = {"venue": v, "date": d, "symbol": s, **_row(json.loads(f.read_text()))}
            nq = _load(DATA / "nasdaq" / "itch" / d / f"{s}.integrity.json")
            r["nasdaq"] = _row(nq) if nq else None
            rows.append(r)
    res = {"rows": rows, "venues": {}}
    for v in VENUES + ("Nasdaq",):
        if v == "Nasdaq":
            rs = [r["nasdaq"] for r in rows if r["venue"] == "BX" and r["nasdaq"]]
        else:
            rs = [r for r in rows if r["venue"] == v]
        if not rs:
            continue
        sh = np.array([r["fifo_share"] for r in rs if r["fifo_n"] >= 20])
        res["venues"][v] = {
            "symbol_days": len(rs), "clean": int(sum(r["clean"] for r in rs)),
            "messages": int(sum(r["messages"] for r in rs)), "visible_executions": int(sum(r["exec_visible"] for r in rs)),
            "fifo_pooled": sum(r["fifo_oldest"] for r in rs) / max(1, sum(r["fifo_n"] for r in rs)),
            "fifo_median": float(np.median(sh)) if len(sh) else float("nan"),
            "fifo_q10_q90": [float(np.quantile(sh, 0.1)), float(np.quantile(sh, 0.9))] if len(sh) else None,
            "fifo_symbol_days_ge20": int(len(sh)),
            "crossed_regular": int(sum(r["crossed_regular"] for r in rs)),
            "exec_off_best": int(sum(r["exec_off_best"] for r in rs)),
            "replay_anomalies": int(sum(r["replay_anomalies"] for r in rs)),
        }
    # per day (pooled over symbols), and the PSX allocation change (prediction written before the results)
    days = sorted({r["date"] for r in rows})
    res["by_day"] = {}
    for v in VENUES:
        for d in days:
            rs = [r for r in rows if r["venue"] == v and r["date"] == d]
            nq = [r["nasdaq"] for r in rs if r["nasdaq"]]
            n, n2 = sum(r["fifo_n"] for r in rs), sum(r["fifo_n"] for r in nq)
            res["by_day"][f"{v} {d}"] = {"venue": v, "date": d, "fifo": sum(r["fifo_oldest"] for r in rs) / max(n, 1),
                                         "n": n, "nasdaq_fifo": sum(r["fifo_oldest"] for r in nq) / max(n2, 1)}
    from scipy import stats
    pre = [x["fifo"] for x in res["by_day"].values() if x["venue"] == "PSX" and x["date"] < PSX_PRICE_TIME]
    post = [x["fifo"] for x in res["by_day"].values() if x["venue"] == "PSX" and x["date"] >= PSX_PRICE_TIME]
    if pre and post:
        res["psx_change"] = {"pre_days": len(pre), "post_days": len(post), "pre_range": [min(pre), max(pre)],
                             "post_range": [min(post), max(post)],
                             "mann_whitney_p_one_sided": float(stats.mannwhitneyu(pre, post, alternative="less").pvalue)}
    out.with_suffix(".json").write_text(json.dumps(res, indent=1))
    md = ["# Out-of-venue replay (exploratory; era-A sample days)", "",
          "Same engine, same ingest, no fitting. FIFO share = visible executions that hit the oldest visible order at "
          "their price (symbol-days with ≥ 20 such executions for the median and the 10–90 % range).", "",
          "| Venue | symbol-days | clean replays | messages | visible executions | FIFO pooled | FIFO median "
          "(10–90 %) | crossed | off-best executions |", "|---|---|---|---|---|---|---|---|---|"]
    for v, x in res["venues"].items():
        q = x["fifo_q10_q90"]
        rng = f"{x['fifo_median']:.3f} ({q[0]:.3f}–{q[1]:.3f})" if q else "–"
        md.append(f"| {v} | {x['symbol_days']} | {x['clean']} | {x['messages']:,} | {x['visible_executions']:,} | "
                  f"{x['fifo_pooled']:.3f} | {rng} | {x['crossed_regular']} | {x['exec_off_best']} |")
    md += ["", "Nasdaq = the same symbol-days on the Nasdaq feed (BX's list).", "",
           "Per day (pooled over symbols). PSX allocated pro rata by size before 1 Nov 2019 and by price/time from "
           "then on; the prediction was written before these results (`runs/confirm/NOTES_AFTER_FREEZE.md`).", "",
           "| Day | PSX rule | BX FIFO | PSX FIFO | Nasdaq FIFO (same symbols as BX) |", "|---|---|---|---|---|"]
    for d in days:
        b, p_ = res["by_day"].get(f"BX {d}"), res["by_day"].get(f"PSX {d}")
        md.append(f"| {d} | {'pro rata' if d < PSX_PRICE_TIME else 'price/time'} | {b['fifo']:.4f} | {p_['fifo']:.4f} | "
                  f"{b['nasdaq_fifo']:.4f} |")
    if "psx_change" in res:
        c = res["psx_change"]
        md += ["", f"PSX: {c['pre_range'][0]:.3f}–{c['pre_range'][1]:.3f} on the {c['pre_days']} pro-rata days, "
                   f"{c['post_range'][0]:.3f}–{c['post_range'][1]:.3f} on the {c['post_days']} price/time days "
                   f"(Mann–Whitney, one-sided, days as units: p = {c['mann_whitney_p_one_sided']:.3f})."]
    out.with_suffix(".md").write_text("\n".join(md) + "\n")
    print("\n".join(md))
    return res


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    summarise(Path(sys.argv[1]))
