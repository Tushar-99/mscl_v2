"""Stage 8 increment 8: EXP-5 rerun on the M7 selection against increment 6, under the unchanged G8 rule.

Reads the increment-6 results (runs/stage8_inc6/exp5_results.json.gz), the increment-8 results (exp5_results.json of
the rerun), and the under-fill decompositions of both (increment 7 on the increment-6 runs, increment 8 on the rerun),
and writes compare.{json,md}: the G8 verdict as written (cells x horizons passing per metric, all sizes and small),
the direction of M-EX-01 failures, passes by stock-era, the background-alone arm, and join-order fill probabilities by
era and horizon (replay / increment 6 / increment 8).

    PYTHONPATH=python python runs/stage8_inc8/exp5_compare.py INC8_RESULTS.json INC8_DIR OUT.json OUT.md
"""
import gzip
import json
import sys
from pathlib import Path

from mscl_v2.exp import exp5_report as X

R6 = Path("runs/stage8_inc6/exp5_results.json.gz")
D7 = Path("runs/stage8_inc7")


def load(p: Path) -> dict:
    return json.load(gzip.open(p, "rt") if p.suffix == ".gz" else open(p))


res6, res8 = load(R6), load(Path(sys.argv[1]))
d8 = Path(sys.argv[2])
out_json, out_md = Path(sys.argv[3]), Path(sys.argv[4])
v6, v8 = X.verdict(res6), X.verdict(res8)
L = ["### G8 as written: fine cells x horizons that pass (selected configuration)", "",
     "| Metric | Increment 6 | Increment 8 (M7) | Increment 6, small | Increment 8, small |", "|---|---|---|---|---|"]
for m in X.METRICS:
    a, b = v6["metrics"][m], v8["metrics"].get(m, {"cells": 0, "fail": 0, "cells_small": 0, "fail_small": 0})
    L.append(f"| {m} | {a['cells'] - a['fail']} / {a['cells']} | {b['cells'] - b['fail']} / {b['cells']} | "
             f"{a['cells_small'] - a['fail_small']} / {a['cells_small']} | "
             f"{b['cells_small'] - b['fail_small']} / {b['cells_small']} |")
L.append(f"| **All** | **{v6['cells'] - v6['fail']} / {v6['cells']}** | **{v8['cells'] - v8['fail']} / {v8['cells']}** | "
         f"{v6['cells_small'] - v6['fail_small']} / {v6['cells_small']} | {v8['cells_small'] - v8['fail_small']} / "
         f"{v8['cells_small']} |")
L += ["", f"Met as written: increment 6 {v6['met_as_written']}, increment 8 {v8['met_as_written']} "
      f"(stock-days {v6['stock_days']} / {v8['stock_days']}; missing {len(v8['missing'])}).", ""]
for name, res in (("Increment 6", res6), ("Increment 8 (M7)", res8)):
    L += [f"### Direction of M-EX-01 failures, {name}", ""] + X.direction_m01(res["arms"]["main"]) + [""]
for name, res in (("Increment 6", res6), ("Increment 8 (M7)", res8)):
    L += [f"### Passes by stock-era, {name}", ""] + X.table_by_stock(res["arms"]["main"]) + [""]
for name, res in (("Increment 6 (background m3qdrx)", res6), ("Increment 8 (background m3qdrxt)", res8)):
    L += [f"### Background alone, {name}", ""] + X.bg_table(res) + [""]

# join-order fill probabilities (1 lot and median ADD, pooled), replay vs simulation
fills = {}
L += ["### Join orders (1 lot, median ADD): P(fill), P(queue ahead used up), P(toward) by era", "",
      "| Arm | Era | h (s) | Replay F | Inc 6 F | Inc 8 F | Replay D | Inc 6 D | Inc 8 D | Replay toward | Inc 6 toward | "
      "Inc 8 toward |", "|---|---|---|---|---|---|---|---|---|---|---|---|"]
for arm in ("main", "bg"):
    p7 = json.loads((D7 / f"decomposition_{arm}.json").read_text())
    p8 = json.loads((d8 / f"decomposition_{arm}.json").read_text())
    P7 = {(x["who"], x["era"], x["h"]): x for x in p7["pooled_small"]}
    P8 = {(x["who"], x["era"], x["h"]): x for x in p8["pooled_small"]}
    for era in ("A", "C"):
        for h in (0.1, 1.0, 10.0, 60.0):
            r, s6, s8 = P7.get(("real", era, h)), P7.get(("sim", era, h)), P8.get(("sim", era, h))
            if not (r and s6 and s8):
                continue
            fills[f"{arm}/{era}/{h:g}"] = {"replay": r, "inc6": s6, "inc8": s8}
            L.append(f"| {arm} | {era} | {h:g} | " + " | ".join(
                f"{x[k]:.3f}" for k in ("F", "D", "toward") for x in (r, s6, s8)) + " |")
json.dump({"verdict6": v6, "verdict8": v8, "fills": fills}, open(out_json, "w"), indent=1)
out_md.write_text("\n".join(L) + "\n")
print("\n".join(L))
