"""Analysis of the third ranking study (reports/ranking3_protocol.md §5-§7), run once on the complete set of new stocks.
    python scripts/rank/rank3_eval.py OUT.json WORK_DIR PLACE_DIR TFX_DIR HYB_DIR
PLACE_DIR: CPU arms per stock-day (real, ours_ja_hf, hqr_hf, qr_hf, pois_hf); TFX_DIR: transformer rows; HYB_DIR: hybrid
rows of the same stock-days. Only entries that the hybrid ran enter (every arm on the same entries; an entry enters
only when every arm, seed, tactic and side has a finite cost, as before).
Writes merged files per variant under WORK_DIR and one JSON with:
  primary    hybrid as "ours" vs tfx, hqr, qr, pois (two-fold arms renamed); analyze.analyse part A, rule P1-P4
  vs_param   hybrid as "ours" vs the parametric engine alone (ours_ja_hf as "param"): the effect of the change
  six        all six arms, summaries and bias by tactic (descriptive)
  no_capped  primary without entries where a hybrid or transformer run was capped
  replic     the second test's claim on the new stocks (ours_ja_hf as "ours" vs tfx, hqr, qr, pois), descriptive
  wide       stock-eras with median spread > 200 ticks (not in the others)
  fills      per arm and tactic: share of resting orders filled fully and passively, cost given such a fill"""
import json
import os
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, "python")
from mscl_v2.rank import analyze as A  # noqa: E402

WIDE = 200.0
BASE = {"hqr_hf": "hqr", "qr_hf": "qr", "pois_hf": "pois", "tfx": "tfx", "real": "real"}
HYB = os.environ.get("R3_HYB_ARM", "hyb")  # the hybrid candidate's arm name in its rows (hyb, hyb2)
# seeds of every simulator arm: 1,2 as frozen; 1-8 under the 8-run rule (runs/rank2/NOTES.md 2026-12-25 10:56)
SEEDS = tuple(int(x) for x in os.environ.get("R3_SEEDS", "1,2").split(","))
PRIMARY = {HYB: "ours", **BASE}
VS_PARAM = {HYB: "ours", "ours_ja_hf": "param", "real": "real"}
SIX = {HYB: "ours", "ours_ja_hf": "param", **BASE}
REPLIC = {"ours_ja_hf": "ours", **BASE}
ARMS = ("ours", "tfx", "hqr", "qr", "pois")
VARIANTS = (("primary", PRIMARY, ARMS, False, "narrow"), ("vs_param", VS_PARAM, ("ours", "param"), False, "narrow"),
            ("six", SIX, ("ours", "param", "tfx", "hqr", "qr", "pois"), False, "narrow"),
            ("no_capped", PRIMARY, ARMS, True, "narrow"), ("replic", REPLIC, ARMS, False, "narrow"),
            ("wide", PRIMARY, ARMS, False, "wide"))


def merge(place, tfx, hyb, work, ren, drop_capped=False):
    work.mkdir(parents=True, exist_ok=True)
    have, missing = 0, []
    for f in sorted(place.glob("*.json")):
        t, h = tfx / f.name, hyb / f.name
        if not (t.exists() and h.exists()):
            missing.append(f.stem)
            continue
        b, x, y = (json.loads(p.read_text()) for p in (f, t, h))
        assert b["entries"] == x["entries"] == y["entries"], f.name
        keep = {r["e"] for r in y["rows"]}
        rows = [r for r in b["rows"] + x["rows"] + y["rows"] if r["arm"] in ren and r["e"] in keep]
        if drop_capped:
            bad = {r["e"] for r in x["rows"] + y["rows"] if r.get("capped")}
            rows = [r for r in rows if r["e"] not in bad]
        rows = [{**r, "arm": ren[r["arm"]]} for r in rows]
        b["rows"], b["arms"] = rows, sorted(set(ren.values()) - {"real"})
        (work / f.name).write_text(json.dumps(b))
        have += 1
    return have, missing


def analyse(d, keep, arms):
    orig = A.load_place

    def lp(*a, **k):
        U, n_all, n_kept, dropped = orig(*a, **k)
        return {u: x for u, x in U.items() if keep(float(np.nanmedian(x["spread"])))}, n_all, n_kept, dropped
    A.load_place = lp
    try:
        return A.analyse(d, arms=arms, seeds=SEEDS, exclude=(), part="A")
    finally:
        A.load_place = orig


def fills(work):
    """resting-order fills by arm and tactic (as scripts/rank/hyb/dev_fills.py), on the merged six-arm rows"""
    acc = defaultdict(lambda: defaultdict(list))
    for f in sorted(work.glob("*.json")):
        for r in json.loads(f.read_text())["rows"]:
            if r["is"] is None or r["tac"] == "cross":
                continue
            mk = r.get("maker") or 0.0
            full = mk >= 0.999 and (r.get("completion") or 0) >= 0.999
            k = (r["arm"], r["tac"])
            acc[k]["full"].append(float(full))
            acc[k]["is_full" if full else "is_other"].append(r["is"])
    res = {}
    for (a, t), d in sorted(acc.items()):
        res.setdefault(t, {})[a] = {"full_passive": float(np.mean(d["full"])), "n": len(d["full"]),
                                    "is_full": float(np.mean(d["is_full"])) if d["is_full"] else None,
                                    "is_other": float(np.mean(d["is_other"])) if d["is_other"] else None}
    return res


def main():
    out, work, place, tfx, hyb = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4]), Path(sys.argv[5])
    res = {"protocol": "reports/ranking3_protocol.md", "wide_spread_ticks": WIDE, "seeds": list(SEEDS)}
    keeps = {"narrow": lambda s: s <= WIDE, "wide": lambda s: s > WIDE}
    for name, ren, arms, cap, kp in VARIANTS:
        n, miss = merge(place, tfx, hyb, work / name, ren, cap)
        try:
            r = analyse(work / name, keeps[kp], arms)
        except Exception as e:  # noqa: BLE001 - e.g. no wide units
            r = {"error": repr(e)}
        r["stock_days"], r["missing"] = n, miss
        res[name] = r
        print(name, "stock-days", n, "units", r.get("units"), "rule", r.get("rule"), flush=True)
    vp = res["vs_param"]
    if "primary" in vp:  # §6b H3: PDE below param (one-sided Wilcoxon p < 0.05, CI above 0), rho not lower by > 0.02
        pd, s = vp["primary"]["pde"]["param"], vp["summary"]["rho"]
        drho = s["ours"]["mean"] - s["param"]["mean"]
        res["h3"] = {"pde_p": pd["p"], "pde_diff_ours_better": pd["diff_ours_better"], "pde_wins": pd["wins"],
                     "n": pd["n"], "rho_minus_param": drho,
                     "holds": bool(pd["p"] < 0.05 and pd["diff_ours_better"]["lo"] > 0 and drho >= -0.02)}
        print("h3", res["h3"], flush=True)
    res["fills"] = fills(work / "six")
    for arm, d in (("hyb", hyb), ("tfx", tfx)):
        rows = [r for f in sorted(d.glob("*.json")) for r in json.loads(f.read_text())["rows"]]
        crashed = sum(json.loads(f.read_text()).get("crashed", 0) for f in sorted(d.glob("*.json")))
        res[f"{arm}_capped_share"] = float(np.mean([bool(r.get("capped")) for r in rows])) if rows else None
        res[f"{arm}_crashed"] = crashed
    Path(out).write_text(json.dumps(res, indent=1, default=float))
    s = res["primary"].get("summary", {})
    for k in ("rho", "pde", "regret", "dec"):
        if k in s:
            print(k, "  ".join(f"{a} {s[k][a]['mean']:.3f} [{s[k][a]['lo']:.3f}, {s[k][a]['hi']:.3f}]" for a in ARMS))


if __name__ == "__main__":
    os.environ.setdefault("PYTHONHASHSEED", "0")
    main()
