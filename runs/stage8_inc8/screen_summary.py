"""Stage 8 increment 8: Tier A / B pass counts of the Experiment 15 screen (`m1_screen report` output), as the G7 screen
of Stage 7 increment 10 §3: per configuration and stock-era, the R2R-band metrics that pass.

Configurations: background alone without and with M7 (m3qdrx, m3qdrxt; for AMD C, INTC C, NVDA C also m3qdr, m3qdrt),
the Stage 7 selection, Experiment 15 (the same configurations with M7) and the new selection (selection.json).

    PYTHONPATH=python python runs/stage8_inc8/screen_summary.py SCREEN.json SELECTION.json OUT.json [OUT.md]
"""
import json
import sys
from collections import Counter

screen = json.load(open(sys.argv[1]))
sel = json.load(open(sys.argv[2]))


def old_sel(se):
    sym, era = se.split("/")
    return "abm_labc_m3qdrx_wide" if (era == "A" or sym == "MSFT") else "abm_labc"


def exp15(se):
    sym, era = se.split("/")
    return "abm_labc_m3qdrxt_wide" if (era == "A" or sym == "MSFT") else "abm_labc_m3qdrt"


def new_sel(se):
    return exp15(se) if se in sel else old_sel(se)


CONFIGS = {
    "Background m3qdrx": lambda se: "abm_m3qdr_m3qdrx_wide",
    "Background m3qdrxt (M7)": lambda se: "abm_m3qdr_m3qdrxt_wide",
    "Stage 7 selection": old_sel,
    "Experiment 15 (selection + M7)": exp15,
    "New selection": new_sel,
}
out, L = {}, ["| Configuration | Tier A pass | Tier B pass | Tier A by stock-era |", "|---|---|---|---|"]
for name, pick in CONFIGS.items():
    tot = Counter()
    per, fails = {}, Counter()
    for se, row in screen.items():
        m = row.get(pick(se))
        if not m or not m.get("evaluation"):
            per[se] = None
            continue
        c = Counter()
        for mid, r in m["evaluation"].items():
            if r.get("status") in ("pass", "fail"):
                c[("A" if r["tier"].startswith("A") else "B", r["status"])] += 1  # M-OF-05 is "A/B": Tier A in the G7 count
                if r["status"] == "fail":
                    fails[mid] += 1
        tot.update(c)
        per[se] = {"A_pass": c[("A", "pass")], "A_n": c[("A", "pass")] + c[("A", "fail")],
                   "B_pass": c[("B", "pass")], "B_n": c[("B", "pass")] + c[("B", "fail")], "days": len(m["sim_days"])}
    out[name] = {"per": per, "fails": dict(fails.most_common()),
                 "A": [tot[("A", "pass")], tot[("A", "pass")] + tot[("A", "fail")]],
                 "B": [tot[("B", "pass")], tot[("B", "pass")] + tot[("B", "fail")]]}
    L.append(f"| {name} | {out[name]['A'][0]} / {out[name]['A'][1]} | {out[name]['B'][0]} / {out[name]['B'][1]} | "
             + ", ".join(f"{se} {p['A_pass']}" if p else f"{se} –" for se, p in per.items()) + " |")
L += ["", "Most frequent failures:", ""] + [f"* {n}: " + ", ".join(f"{k} {v}" for k, v in o["fails"].items())
                                          for n, o in out.items()]
json.dump(out, open(sys.argv[3], "w"), indent=1)
md = "\n".join(L) + "\n"
print(md)
if len(sys.argv) > 4:
    open(sys.argv[4], "w").write(md)
