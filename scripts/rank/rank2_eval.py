"""Analysis of the second ranking study (reports/ranking2_protocol.md §5-§7), run once on the complete fresh set.
    python scripts/rank/rank2_eval.py OUT.json WORK_DIR PLACE_DIR[,EXTRA_DIR] TFX_DIR
PLACE_DIR: CPU arms per stock-day (real, *_hf, leave-one-day-out); EXTRA_DIR (optional): further CPU arms of the same
stock-days (the leave-one-day-out arms run in a second pass, runs/rank2/NOTES.md 2026-12-23 14:25); TFX_DIR: transformer
rows of the same stock-days.
Writes merged files per variant under WORK_DIR and one JSON with:
  primary   two-fold arms renamed (ours_ja_hf -> ours, hqr_hf -> hqr, ...) + tfx; analyze.analyse part A, rule P1-P4
  paper     the same with the paper model (ours_hf) as ours
  loo       leave-one-day-out ours, hqr, qr, pois + tfx (secondary 4)
  no_capped entries with a capped transformer run removed (secondary 5)
  wide      stock-eras with median spread > 200 ticks (secondary 7; not in the others)
  h2        §6b: the transformer as the reference arm (renamed "ours"; the paper model renamed "param")"""
import json
import os
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, "python")
from mscl_v2.rank import analyze as A  # noqa: E402

WIDE = 200.0
PRIMARY = {"ours_ja_hf": "ours", "hqr_hf": "hqr", "qr_hf": "qr", "pois_hf": "pois", "tfx": "tfx", "real": "real"}
PAPER = {"ours_hf": "ours", "hqr_hf": "hqr", "qr_hf": "qr", "pois_hf": "pois", "tfx": "tfx", "real": "real"}
H2 = {"tfx": "ours", "ours_ja_hf": "param", "hqr_hf": "hqr", "qr_hf": "qr", "pois_hf": "pois", "real": "real"}
LOO = {"ours": "ours", "hqr": "hqr", "qr": "qr", "pois": "pois", "tfx": "tfx", "real": "real"}
ARMS = ("ours", "tfx", "hqr", "qr", "pois")


def merge(place, tfx, work, ren, drop_capped=False):
    """place: list of dirs; the first holds the real arm, later ones add arms (an arm is run independently of the
    other arms of its call, so one call or two give the same rows)."""
    work.mkdir(parents=True, exist_ok=True)
    have, missing = 0, []
    for f in sorted(place[0].glob("*.json")):
        t = tfx / f.name
        if not t.exists():
            missing.append(f.stem)
            continue
        b, x = json.loads(f.read_text()), json.loads(t.read_text())
        assert b["entries"] == x["entries"], f.name
        for e in place[1:]:
            if (e / f.name).exists():
                y = json.loads((e / f.name).read_text())
                assert y["entries"] == b["entries"], (e, f.name)
                assert not {r["arm"] for r in y["rows"]} & {r["arm"] for r in b["rows"]}, (e, f.name)
                b["rows"] += y["rows"]
        rows = [r for r in b["rows"] + x["rows"] if r["arm"] in ren]
        if drop_capped:
            bad = {r["e"] for r in x["rows"] if r.get("capped")}
            rows = [r for r in rows if r["e"] not in bad]
        for r in rows:
            r["arm"] = ren[r["arm"]]
        b["rows"], b["arms"] = rows, sorted(set(ren.values()) - {"real"})
        (work / f.name).write_text(json.dumps(b))
        have += 1
    return have, missing


def analyse(d, keep, arms=ARMS):
    orig = A.load_place

    def lp(*a, **k):
        U, n_all, n_kept, dropped = orig(*a, **k)
        return {u: x for u, x in U.items() if keep(float(np.nanmedian(x["spread"])))}, n_all, n_kept, dropped
    A.load_place = lp
    try:
        return A.analyse(d, arms=arms, seeds=(1, 2), exclude=(), part="A")
    finally:
        A.load_place = orig


def main():
    out, work, tfx = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[4])
    place = [Path(x) for x in sys.argv[3].split(",")]
    res = {"protocol": "reports/ranking2_protocol.md", "wide_spread_ticks": WIDE}
    narrow, wide = (lambda s: s <= WIDE), (lambda s: s > WIDE)
    for name, ren, cap, keep in (("primary", PRIMARY, False, narrow), ("loo", LOO, False, narrow),
                                 ("no_capped", PRIMARY, True, narrow), ("wide", PRIMARY, False, wide),
                                 ("h2", H2, False, narrow), ("paper", PAPER, False, narrow)):
        n, miss = merge(place, tfx, work / name, ren, cap)
        arms = ("ours", "param", "hqr", "qr", "pois") if name == "h2" else ARMS
        try:
            r = analyse(work / name, keep, arms)
        except Exception as e:  # noqa: BLE001 - e.g. no wide units
            r = {"error": repr(e)}
        r["stock_days"], r["missing_tfx"] = n, miss
        res[name] = r
        print(name, "stock-days", n, "units", r.get("units"), "rule", r.get("rule"), flush=True)
    capped = [r.get("capped", False) for f in sorted(tfx.glob("*.json")) for r in json.loads(f.read_text())["rows"]]
    res["tfx_capped_share"] = float(np.mean(capped)) if capped else None
    Path(out).write_text(json.dumps(res, indent=1, default=float))
    s = res["primary"].get("summary", {})
    for k in ("rho", "pde", "regret", "dec"):
        if k in s:
            print(k, "  ".join(f"{a} {s[k][a]['mean']:.3f} [{s[k][a]['lo']:.3f}, {s[k][a]['hi']:.3f}]" for a in ARMS))


if __name__ == "__main__":
    os.environ.setdefault("PYTHONHASHSEED", "0")
    main()
