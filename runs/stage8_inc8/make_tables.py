"""Stage 8 increment 8: the report's tables from the run outputs, into runs/stage8_inc8/tables.md (one section per
@@TOKEN of reports/stage8_increment8.md). `--fill` also replaces the tokens in the report that have a section.

    PYTHONPATH=python python runs/stage8_inc8/make_tables.py [--fill]
"""
import json
import sys
from pathlib import Path

import numpy as np

R = Path("runs/stage8_inc8")
SHORT = ["addB", "addA", "canB", "canA", "mktB", "mktS", "L1b", "L1a", "sprd", "C1", "C10", "midch", "rv"]
LAB = ["< 100", "100–200", "200–500", "500–1k", "1–2k", "2–5k", "≥ 5k"]
NAMES = {"m3qdrx": "Stage 7 background (m3qdrx)", "m3qdrxt": "+ M7 sizes (m3qdrxt)",
         "m3qdrx7": "+ M7 sizes and M6 rate (m3qdrx7)"}
sec = {}


def f3(x):
    return "–" if x is None or x != x else f"{x:.3f}"


# EV-26: the real table
sec["EV26"] = (R / "mq_real.md").read_text().strip()

# first check
lc = json.loads((R / "local_check.json").read_text())
L = ["| Stock | Background | J (8 seeds) | spread z | C(1) z | C(10) z | mid changes z | volatility z | L1 ask z |",
     "|---|---|---|---|---|---|---|---|---|"]
for s in ("INTC", "AMD"):
    for v in ("m3qdrx", "m3qdrxt", "m3qdrx7"):
        z = np.array(lc[s][v]["z"]).mean(0)
        J = np.array(lc[s][v]["J"])
        L.append(f"| {s} | {NAMES[v]} | {J.mean():.2f} ± {J.std(ddof=1) / np.sqrt(len(J)):.2f} | "
                 + " | ".join(f"{z[SHORT.index(k)]:+.2f}" for k in ("sprd", "C1", "C10", "midch", "rv", "L1a")) + " |")
L += ["", "Clear share by queue hit (real day vs the simulations, 8 seeds):", "",
      "| Stock | Source | " + " | ".join(LAB) + " |", "|---|---|" + "---|" * len(LAB)]
for s in ("INTC", "AMD"):
    for v in ("real", "m3qdrx", "m3qdrxt", "m3qdrx7"):
        h = lc[s][v]["hq"]
        L.append(f"| {s} | {'real day' if v == 'real' else NAMES[v]} | " + " | ".join(f"{x:.2f}" for x in h["clear"]) + " |")
sec["LOCAL"] = "\n".join(L)

# mechanism check
mc = (R / "m7check" / "m7check.md").read_text().split("\n")
keep = [ln for ln in mc if ln.startswith("|") and (" 0.1 |" not in ln and " 60 |" not in ln)]
i = next(k for k, ln in enumerate(keep) if "xa_share" in ln)
sec["M7CHECK"] = "\n".join(keep[:i] + [""] + keep[i:])

out = []
for k, v in sec.items():
    out += [f"## @@{k}", "", v, ""]
(R / "tables.md").write_text("\n".join(out))
print(f"{len(sec)} sections -> {R / 'tables.md'}")
if "--fill" in sys.argv:
    rp = Path("reports/stage8_increment8.md")
    t = rp.read_text()
    for k, v in sec.items():
        if f"@@{k}\n" in t:
            t = t.replace(f"@@{k}\n", v + "\n")
    rp.write_text(t)
    print("filled", [k for k in sec])
