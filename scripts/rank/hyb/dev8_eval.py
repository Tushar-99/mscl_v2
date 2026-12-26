"""8-run rule (runs/rank2/NOTES.md 2026-12-25 10:56), run once: the first hybrid (ours) against our model (base),
seeds 1-8 for both, on the 152 development stock-days (every 4th entry), with the frozen analysis
(analyze.analyse, part A).
  hybrid seeds 1-2: runs/rank2/hyb/dev_out; seeds 3-8: runs/rank2/hyb/dev8_out (SYM_DAY_s345 / _s678);
  base seeds 1-2 and real: the second study's merged rows (WORK/primary, arm "ours"); base seeds 3-8: BASE8_DIR
  (place8.py, arm ours_ja_hf).
    python scripts/rank/hyb/dev8_eval.py DEV_OUT DEV8_OUT PRIMARY BASE8_DIR OUT_DIR OUT.json"""
import json
import sys
from pathlib import Path

sys.path.insert(0, "python")
from mscl_v2.rank import analyze as A  # noqa: E402

dev, dev8, prim, base8, work, out = (Path(x) for x in sys.argv[1:7])
work.mkdir(parents=True, exist_ok=True)
SEEDS = (1, 2, 3, 4, 5, 6, 7, 8)
n_rows = n_crash = n_capped = 0
base_crash = base_rows = 0
files = sorted(dev.glob("*.json"))
for f in files:
    h = json.loads(f.read_text())
    b = json.loads((prim / f.name).read_text())
    assert h["entries"] == b["entries"], f.name
    keep = {r["e"] for r in h["rows"]}
    rows = [{**r, "arm": "base" if r["arm"] == "ours" else r["arm"]} for r in b["rows"]
            if r["e"] in keep and r["arm"] in ("real", "ours")]
    parts = [h] + [json.loads((dev8 / f"{f.stem}_s{z}.json").read_text()) for z in ("345", "678")]
    for p in parts:
        assert p["entries"] == b["entries"] and p["accept"] == h["accept"], f.name
        for r in p["rows"]:
            assert r["e"] in keep
            rows.append({**r, "arm": "ours"})
            n_capped += bool(r.get("capped"))
        n_rows += len(p["rows"])
        n_crash += p["crashed"]
    q = json.loads((base8 / f.name).read_text())
    assert q["entries"] == b["entries"] and sorted(q["seeds"]) == [3, 4, 5, 6, 7, 8], f.name
    for r in q["rows"]:
        assert r["e"] in keep and r["arm"] == "ours_ja_hf"
        rows.append({**r, "arm": "base"})
    base_rows += len(q["rows"])
    base_crash += q["crashed"]
    b["rows"], b["arms"], b["seeds"] = rows, ["ours", "base"], list(SEEDS)
    (work / f.name).write_text(json.dumps(b))
r = A.analyse(work, arms=("ours", "base"), seeds=SEEDS, exclude=(), part="A")
s, p = r["summary"], r["primary"]
pde_w = p["pde"]["base"]["wins"]
rho_d = s["rho"]["ours"]["mean"] - s["rho"]["base"]["mean"]
crash = n_crash / max(n_rows + n_crash, 1)
rule = {"a_pde_wins_vs_base": pde_w, "a_pass": pde_w >= 6, "b_rho_minus_base": rho_d, "b_pass": rho_d >= -0.02,
        "c_crash_share": crash, "c_pass": crash <= 0.01}
rule["adopt"] = rule["a_pass"] and rule["b_pass"] and rule["c_pass"]
ref = A.analyse(work, arms=("ours", "base"), seeds=(1, 2), exclude=(), part="A")["summary"]
res = {"stock_days": len(files), "hyb_rows": n_rows, "hyb_crashed": n_crash, "hyb_capped": n_capped,
       "base_rows_seeds3_8": base_rows, "base_crashed_seeds3_8": base_crash, "windows_kept": r["windows_kept"],
       "windows_read": r["windows_read"], "adoption_rule": rule, "summary": s, "primary": p, "bias": r.get("bias"),
       "reference_seeds_1_2": ref}
Path(out).write_text(json.dumps(res, indent=1, default=float))
print("stock-days", len(files), "hybrid rows", n_rows, "crashed", n_crash, "capped", n_capped,
      "| base rows (seeds 3-8)", base_rows, "crashed", base_crash, "| entries kept", r["windows_kept"], "of",
      r["windows_read"])
for k in ("rho", "pde", "regret"):
    print(k, "8 seeds:", "  ".join(f"{a} {s[k][a]['mean']:.3f}" for a in ("ours", "base")),
          "| 2 seeds:", "  ".join(f"{a} {ref[k][a]['mean']:.3f}" for a in ("ours", "base")))
print("adoption", rule)
