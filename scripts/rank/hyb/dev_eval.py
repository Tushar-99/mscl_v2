"""Development evaluation of the hybrid (third ranking study), by the adoption rule of runs/rank2/NOTES.md 2026-12-24
13:06: the hybrid's rows (runs/rank2/hyb/dev_out) are merged into the second study's merged rows of the same
stock-days (every arm already renamed: ours = adopted model, tfx, hqr, qr, pois), and the frozen analysis
(analyze.analyse, part A) is run with the hybrid in the place of "ours"; the adopted model is kept as "base".
Only entries that every arm has enter (the hybrid ran every 4th entry).
    python scripts/rank/hyb/dev_eval.py DEV_OUT WORK/primary OUT_DIR OUT.json"""
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, "python")
from mscl_v2.rank import analyze as A  # noqa: E402

dev, prim, work, out = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4]
work.mkdir(parents=True, exist_ok=True)
n_rows = n_crash = n_capped = 0
stocks = set()
for f in sorted(dev.glob("*.json")):
    h = json.loads(f.read_text())
    b = json.loads((prim / f.name).read_text())
    assert h["entries"] == b["entries"], f.name
    keep = {r["e"] for r in h["rows"]}
    rows = []
    for r in b["rows"]:
        if r["e"] not in keep:
            continue
        if r["arm"] == "ours":
            r = {**r, "arm": "base"}
        rows.append(r)
    for r in h["rows"]:
        rows.append({**r, "arm": "ours"})
        n_capped += bool(r.get("capped"))
    n_rows += len(h["rows"])
    n_crash += h["crashed"]
    stocks.add(h["sym"])
    b["rows"] = rows
    b["arms"] = ["ours", "base", "tfx", "hqr", "qr", "pois"]
    (work / f.name).write_text(json.dumps(b))
r = A.analyse(work, arms=("ours", "base", "tfx", "hqr", "qr", "pois"), seeds=(1, 2), exclude=(), part="A")
s, p = r["summary"], r["primary"]
pde_w = p["pde"]["base"]["wins"]
rho_d = s["rho"]["ours"]["mean"] - s["rho"]["base"]["mean"]
crash = n_crash / max(n_rows + n_crash, 1)
rule = {"a_pde_wins_vs_base": pde_w, "a_pass": pde_w >= 6, "b_rho_minus_base": rho_d, "b_pass": rho_d >= -0.02,
        "c_crash_share": crash, "c_pass": crash <= 0.01}
rule["adopt"] = rule["a_pass"] and rule["b_pass"] and rule["c_pass"]
res = {"stock_days": len(list(dev.glob("*.json"))), "stocks": sorted(stocks), "rows": n_rows, "crashed": n_crash,
       "capped": n_capped, "adoption_rule": rule, "summary": s, "primary": p, "rule_vs_baselines": r["rule"],
       "bias": r.get("bias"), "split_half": r.get("split_half")}
Path(out).write_text(json.dumps(res, indent=1, default=float))
print("stock-days", res["stock_days"], "rows", n_rows, "crashed", n_crash, "capped", n_capped)
for k in ("rho", "pde", "regret"):
    print(k, "  ".join(f"{a} {s[k][a]['mean']:.3f}" for a in ("ours", "base", "tfx", "hqr", "qr", "pois")))
print("adoption", rule)
print("P1-P4 with the hybrid as ours", r["rule"])
