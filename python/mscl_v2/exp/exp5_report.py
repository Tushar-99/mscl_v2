"""EXP-5 report tables and the G8 evaluation as written (Stage 8 increment 6).

Reads `exp5_results.json` (from `exp5_analysis.analyze`) and replaces the block between `<!-- EXP5_RESULTS -->` and
`<!-- /EXP5_RESULTS -->` of the report with the result tables. Writes `g8_verdict.json` and `failing_cells.csv` beside
the results. Nothing here changes a number of the analysis; it only tabulates.

G8, EXP-5 part, as written (`implementation_roadmap.md` S8, `experimental_protocol.md` EXP-5 "Failure"): no Tier A
M-EX metric (M-EX-01…05) fails for small orders on the development data. Read cell by cell with the acceptance rule of
`execution_validation.md` §3: every evaluated fine cell × horizon of M-EX-01 (any and full), M-EX-02, M-EX-03, M-EX-04
and M-EX-05 of the selected configuration passes (≥ 90 % of its days). All three order sizes of the design are "small"
(5 × median ADD is the upper end of the no-reaction range, §2); the verdict restricted to 1 lot and median ADD is
reported beside it. Every development day counts as a normal regime (no stress classification exists before EXP-8).

Usage: python -m mscl_v2.exp.exp5_report RESULTS.json REPORT.md [--tasks TASKS.txt]
"""

from __future__ import annotations

import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

QNAMES = ("1 lot", "median ADD", "5x median ADD")
METRICS = ("M-EX-01 any", "M-EX-01 full", "M-EX-02", "M-EX-03", "M-EX-04", "M-EX-05")
BEGIN, END = "<!-- EXP5_RESULTS -->", "<!-- /EXP5_RESULTS -->"


def _f(x, fmt="{:.2f}"):
    return "–" if x is None or (isinstance(x, float) and not np.isfinite(x)) else fmt.format(x)


def _frac(k, n):
    return f"{k} / {n}" if n else "–"


def rows_of(arm: dict, lvl: str, metric: str) -> list[dict]:
    return arm.get("tests", {}).get(lvl, {}).get(metric, [])


def verdict(res: dict) -> dict:
    main = res["arms"].get("main", {})
    out = {"stock_days": main.get("stock_days", 0), "missing": main.get("missing", []), "metrics": {}}
    fails_all, fails_small, n_all, n_small = 0, 0, 0, 0
    for m in METRICS:
        rs = rows_of(main, "fine", m)
        f_all = [r for r in rs if not r["pass"]]
        f_small = [r for r in f_all if r["cell"][1] < 2]
        out["metrics"][m] = {"cells": len(rs), "fail": len(f_all),
                             "cells_small": sum(r["cell"][1] < 2 for r in rs), "fail_small": len(f_small),
                             "holm_rejected": sum(bool(r.get("rejected_holm")) for r in rs)}
        fails_all += len(f_all)
        fails_small += len(f_small)
        n_all += len(rs)
        n_small += out["metrics"][m]["cells_small"]
    out["cells"], out["fail"], out["cells_small"], out["fail_small"] = n_all, fails_all, n_small, fails_small
    evaluated = n_all > 0 and all(out["metrics"][m]["cells"] > 0 for m in METRICS)
    out["evaluated_all_metrics"] = evaluated
    out["met_as_written"] = bool(evaluated and fails_all == 0)
    out["met_small_only"] = bool(evaluated and fails_small == 0)
    return out


def _by_q(rows):
    d = defaultdict(lambda: [0, 0])
    for r in rows:
        d[r["cell"][1]][0] += int(r["pass"])
        d[r["cell"][1]][1] += 1
    return d


def table_metric_by_q(arm, lvl, metrics=METRICS):
    out = ["| Metric | " + " | ".join(QNAMES) + " | All | Holm rejections (of cells × h) | TOST equivalent |",
           "|---|---|---|---|---|---|---|"]
    for m in metrics:
        rs = rows_of(arm, lvl, m)
        if not rs:
            continue
        d = _by_q(rs)
        k = sum(int(r["pass"]) for r in rs)
        tost = [r["tost"]["equivalent"] for r in rs if isinstance(r.get("tost"), dict)]
        out.append(f"| {m} | " + " | ".join(_frac(*d[q]) if q in d else "–" for q in range(3))
                   + f" | **{_frac(k, len(rs))}** | {sum(bool(r.get('rejected_holm')) for r in rs)} | "
                   + (_frac(sum(tost), len(tost)) if tost else "–") + " |")
    return out


def table_by_stock(arm, lvl="fine"):
    keys = sorted({(r["symbol"], r["era"]) for m in METRICS for r in rows_of(arm, lvl, m)}, key=lambda x: (x[1], x[0]))
    out = ["| Stock-era | " + " | ".join(METRICS) + " |", "|---|" + "---|" * len(METRICS)]
    for s, e in keys:
        cells = []
        for m in METRICS:
            rs = [r for r in rows_of(arm, lvl, m) if (r["symbol"], r["era"]) == (s, e)]
            cells.append(_frac(sum(int(r["pass"]) for r in rs), len(rs)))
        out.append(f"| {s} {e} | " + " | ".join(cells) + " |")
    return out


def table_by_h(arm, lvl="fine"):
    out = ["| Metric | h (s) | Cells | Pass | Mean share of days passing |", "|---|---|---|---|---|"]
    for m in ("M-EX-01 any", "M-EX-01 full", "M-EX-03", "M-EX-05"):
        by = defaultdict(list)
        for r in rows_of(arm, lvl, m):
            by[r["h"]].append(r)
        for h, rs in sorted(by.items()):
            out.append(f"| {m} | {h:g} | {len(rs)} | {sum(int(r['pass']) for r in rs)} | "
                       f"{np.mean([r['frac'] for r in rs]):.2f} |")
    return out


def direction_m01(arm, lvl="fine"):
    """Failing M-EX-01 cells: simulated fill probability above the replay interval (over-fill) or below it."""
    out = ["| Metric | Failing cells × h | Sim above upper (over-fill) | Sim below strict (under-fill) | "
           "Median sim − exact (failing) |", "|---|---|---|---|---|"]
    for m in ("M-EX-01 any", "M-EX-01 full"):
        f = [r for r in rows_of(arm, lvl, m) if not r["pass"]]
        if not f:
            out.append(f"| {m} | 0 | – | – | – |")
            continue
        hi = sum(r["sim"] > r["upper"] for r in f)
        lo = sum(r["sim"] < r["strict"] for r in f)
        out.append(f"| {m} | {len(f)} | {hi} | {lo} | {np.median([r['sim'] - r['exact'] for r in f]):+.3f} |")
    return out


def naive_table(arm, lvl="fine"):
    """The selected simulation and the naive rules through the same M-EX-01 day rule (mean share of days passing)
    and the mean absolute error against the exact rule, per kind."""
    out = ["| Fill rule | M-EX-01 any: share of days passing | any: mean abs. error vs exact | "
           "M-EX-01 full: share of days passing | full: mean abs. error vs exact |", "|---|---|---|---|---|"]
    a, f = rows_of(arm, lvl, "M-EX-01 any"), rows_of(arm, lvl, "M-EX-01 full")
    if not a:
        return out
    for nv, label in (("sim", "Simulation (selected)"), ("touch", "Touch"), ("through", "Trade-through"),
                      ("mbp1", "MBP power law n = 1"), ("mbp2", "MBP power law n = 2"), ("mbp3", "MBP power law n = 3")):
        def cols(rs):
            if not rs or (nv != "sim" and f"{nv}_frac" not in rs[0]):
                return "–", "–"
            fr = [r["frac"] if nv == "sim" else r[f"{nv}_frac"] for r in rs]
            err = [abs(r[nv] - r["exact"]) for r in rs if r.get(nv) is not None and r.get("exact") is not None]
            return f"{np.mean(fr):.2f}", (f"{np.mean(err):.3f}" if err else "–")
        ca, cf = cols(a), cols(f)
        out.append(f"| {label} | {ca[0]} | {ca[1]} | {cf[0]} | {cf[1]} |")
    return out


def bg_table(res, lvl="fine"):
    out = ["| Arm | M-EX-01 any | M-EX-01 full |", "|---|---|---|"]
    for name in ("main", "bg"):
        arm = res["arms"].get(name, {})
        c = []
        for m in ("M-EX-01 any", "M-EX-01 full"):
            rs = rows_of(arm, lvl, m)
            c.append(_frac(sum(int(r["pass"]) for r in rs), len(rs)))
        out.append(f"| {'Selected (background + agents)' if name == 'main' else 'Background alone (m3qdrx)'} | "
                   + " | ".join(c) + " |")
    return out


def latency_table(arm):
    acc = defaultdict(lambda: [[], []])
    for r in arm.get("latency", []):
        acc[(r["era"], r["latency_ns"], r["h"])][0].append(r["exact"])
        acc[(r["era"], r["latency_ns"], r["h"])][1].append(r["sim"])
    out = ["| Era | Latency | h (s) | P(any fill) exact | P(any fill) sim |", "|---|---|---|---|---|"]
    for (e, lat, h), (ex, si) in sorted(acc.items()):
        out.append(f"| {e} | {lat / 1000:g} µs | {h:g} | {np.mean(ex):.3f} | {np.mean(si):.3f} |")
    return out


def e4_table(arm):
    edges = ("< 0.25", "0.25–0.5", "0.5–1", "1–2", "≥ 2")
    acc = defaultdict(lambda: defaultdict(list))
    for r in arm.get("e4", []):
        for k in ("cost", "levels", "hidden", "post1"):
            if isinstance(r.get(k), dict):
                acc[(r["era"], r["bucket"])][k].append(r[k])
    out = ["| Era | Size / L1 depth | Cost real (bp of mid) | Cost sim (bp) | Days passing (cost) | Levels real | Levels sim | "
           "Hidden share real | Hidden share sim |", "|---|---|---|---|---|---|---|---|---|"]

    def m(lst, key):
        v = [x[key] for x in lst if x.get(key) is not None and np.isfinite(x[key])]
        return float(np.mean(v)) if v else None
    for (e, b), d in sorted(acc.items()):
        out.append(f"| {e} | {edges[b]} | {_f(m(d['cost'], 'real'))} | {_f(m(d['cost'], 'sim'))} | "
                   f"{_f(m(d['cost'], 'frac'))} | {_f(m(d['levels'], 'real'))} | {_f(m(d['levels'], 'sim'))} | "
                   f"{_f(m(d['hidden'], 'real'))} | {_f(m(d['hidden'], 'sim'))} |")
    return out


def failing_csv(res, path: Path):
    main = res["arms"].get("main", {})
    with path.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["metric", "symbol", "era", "cell", "h", "days", "pass_days", "frac", "band", "p_holm", "sim",
                    "strict", "exact", "upper", "dist"])
        for m in METRICS:
            for r in rows_of(main, "fine", m):
                if not r["pass"]:
                    w.writerow([m, r["symbol"], r["era"], r["name"], r.get("h", ""), r["days"], r["pass_days"],
                                f"{r['frac']:.3f}", r["band"], r.get("p_holm", ""), r.get("sim", ""),
                                r.get("strict", ""), r.get("exact", ""), r.get("upper", ""), r.get("dist", "")])


def worst_cells(res, n=15):
    main = res["arms"].get("main", {})
    f = [(m, r) for m in METRICS for r in rows_of(main, "fine", m) if not r["pass"] and r["cell"][1] < 2]
    f.sort(key=lambda x: (x[1]["frac"], -x[1]["days"]))
    out = ["| Metric | Stock-era | Cell | h | Days passing | Detail |", "|---|---|---|---|---|---|"]
    for m, r in f[:n]:
        det = (f"sim {r['sim']:.3f}, replay [{r['strict']:.3f}, {r['upper']:.3f}], band {r['band']:.3f}"
               if "sim" in r and isinstance(r.get("sim"), float) else f"distance {_f(r.get('dist'), '{:.3g}')}, "
               f"band {_f(r.get('band'), '{:.3g}')}")
        out.append(f"| {m} | {r['symbol']} {r['era']} | {r['name']} | {_f(r.get('h'), '{:g}')} | "
                   f"{r['pass_days']} / {r['days']} | {det} |")
    return out


def completeness(tasks: Path | None, res: dict) -> list[str]:
    if tasks is None or not tasks.exists():
        return []
    lines = [x.split() for x in tasks.read_text().split("\n") if x.strip()]
    want = {(a, s, d) for a, s, d, _, _ in lines}
    out = []
    for arm in ("main", "bg"):
        n_want = sum(1 for a, _, _ in want if a == arm)
        n_have = res["arms"].get(arm, {}).get("stock_days", 0)
        out.append(f"* Arm `{arm}`: {n_have} of {n_want} stock-days complete."
                   + (f" Incomplete: {', '.join(res['arms'][arm]['missing'])}." if res["arms"].get(arm, {}).get("missing")
                      else ""))
    return out


def results_section(res: dict, tasks: Path | None = None) -> tuple[str, dict]:
    v = verdict(res)
    main, bg = res["arms"].get("main", {}), res["arms"].get("bg", {})
    L = [BEGIN, "", "*Generated by `python -m mscl_v2.exp.exp5_report` from `runs/stage8_inc6/exp5_results.json`.*", ""]
    L += ["### R1. Runs", "", "| Arm | Stock-days | Runs | Failed runs | Entries kept | Dropped (crossed at arrival) | "
          "CPU-h (simulation) |", "|---|---|---|---|---|---|---|"]
    for name, a in (("Selected", main), ("Background alone", bg)):
        L.append(f"| {name} | {a.get('stock_days', 0)} | {a.get('runs', 0):,} | {a.get('failed_runs', 0)} | "
                 f"{a.get('entries', 0):,} | {a.get('dropped_crossed', 0):,} | {a.get('cpu_hours', 0):.0f} |")
    L += [""] + completeness(tasks, res) + [""]
    word = "**met**" if v["met_as_written"] else "**not met**"
    m01 = [r for m in ("M-EX-01 any", "M-EX-01 full") for r in rows_of(main, "fine", m) if not r["pass"]]
    zero = [r for r in m01 if r["band"] == 0]
    zero_note = (f" Of the {len(m01)} failing M-EX-01 cells × horizons, {len(zero)} have a zero band: the replay "
                 f"fill probability is the same on every day ({sum(r['upper'] == 0 for r in zero)} of them 0 under "
                 "every rule), so any simulated fill fails there." if m01 else "")
    L += ["### R2. G8 (EXP-5 part) as written", "",
          f"G8's EXP-5 condition is {word} as written: {v['fail']} of {v['cells']} evaluated fine cells × horizons of "
          f"M-EX-01…05 fail the ≥ 90 %-of-days rule ({v['fail_small']} of {v['cells_small']} for 1 lot and median ADD). "
          + ("" if v["evaluated_all_metrics"] else "Not every metric had an evaluable cell. ")
          + (zero_note.strip() + " " if zero_note else "")
          + ("The decision on G8 is the user's (failures are listed below and in `runs/stage8_inc6/failing_cells.csv`)."
             if not v["met_as_written"] else ""), ""]
    L += ["### R3. Selected configuration: cells × horizons passing, fine cells (the written cell definition)", ""]
    L += table_metric_by_q(main, "fine") + [""]
    L += ["### R4. Coarse cells (placement × Q × queue-ahead tercile; secondary)", ""]
    L += table_metric_by_q(main, "coarse") + [""]
    L += ["### R5. By stock-era (fine cells, all sizes; passing / evaluated)", ""] + table_by_stock(main) + [""]
    L += ["### R6. By horizon (fine cells)", ""] + table_by_h(main) + [""]
    L += ["### R7. Direction of the M-EX-01 failures (fine cells)", ""] + direction_m01(main) + [""]
    L += ["### R8. Worst failing cells, 1 lot and median ADD (fine)", ""] + worst_cells(res) + [""]
    L += ["### R9. Naive fill rules through the same rule (§7), fine cells", ""] + naive_table(main) + [""]
    L += ["### R10. Background alone vs the selected configuration (M-EX-01, fine cells)", ""] + bg_table(res) + [""]
    L += ["### R11. Entry latency (M-EX-08; join orders, mean over stock-days)", ""] + latency_table(main) + [""]
    L += ["### R12. Marketable orders (E-4; real aggressors vs simulated background aggressors)", ""] + e4_table(main)
    L += ["", END]
    return "\n".join(L), v


def fill_report(results: Path, report: Path, tasks: Path | None = None) -> dict:
    res = json.loads(results.read_text())
    text, v = results_section(res, tasks)
    doc = report.read_text()
    if BEGIN in doc and END in doc:
        doc = doc[: doc.index(BEGIN)] + text + doc[doc.index(END) + len(END):]
    else:
        doc = doc.rstrip("\n") + "\n\n" + text + "\n"
    report.write_text(doc)
    (results.parent / "g8_verdict.json").write_text(json.dumps(v, indent=1) + "\n")
    failing_csv(res, results.parent / "failing_cells.csv")
    return v


def main(argv=None):
    a = sys.argv[1:] if argv is None else argv
    tasks = Path(a[a.index("--tasks") + 1]) if "--tasks" in a else None
    v = fill_report(Path(a[0]), Path(a[1]), tasks)
    print(json.dumps({k: v[k] for k in ("stock_days", "cells", "fail", "cells_small", "fail_small", "met_as_written",
                                        "met_small_only")}))


if __name__ == "__main__":
    main()
