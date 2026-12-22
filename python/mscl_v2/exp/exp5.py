"""EXP-5 on the development data (Stage 8 increment 6; `execution_validation.md` §2–5, `experimental_protocol.md`).

Every non-half development stock-day (4 stocks × 19 days = 76) is run by `target/release/exp5` (crates/mscl-tools):
3,000 stratified entries with the model-free replay reference, and the closed-loop simulation of the selected Stage 7
configuration on the same entries (8 seeds each, 256 for a time-stratified subset of 300; `--shard` splits a day).

The simulator for a held-out day d of stock-era (S, E) is the one Stage 7 selected (reports/stage7_increment10.md §2):

* background: the M3 parameters fitted without day d (`data/flow/params/<model>/<S>/loo_<d>.json`), with the
  background scale of the agent fit (as `abm_calib.run_day`);
* agents: the labc fit of the fold that does not contain d (folds = alternate days of the era).
* Experiment 13 (m3qdrx, wide bounds) for era A and MSFT C; Experiment 12 (m3qdr, default bounds) for AMD C, INTC C,
  NVDA C.

A second arm, `bg`, runs the background alone (m3qdrx, unscaled, no agents; 8 seeds) on the same entries: Stage 7
found it better on Tier A order-flow metrics (51 vs 38 / 64), so the comparison shows what the agents do to fills.

Stage 8 increment 8 (M7 rerun): the environment overrides the selection. EXP5_SELECTION = a JSON file
{"SYM/ERA": {"experiment", "model", "bounds", "tag"}} (stock-eras not in it keep the Stage 7 choice); EXP5_BG_MODEL =
the params model of the `bg` arm (default m3qdrx).

    python -m mscl_v2.exp.exp5 prep SYM DATE ARM OUT_DIR     writes OUT_DIR/params.json, agents.json, config.json
    python -m mscl_v2.exp.exp5 tasks OUT.txt [--mb-per-shard 12]
    python -m mscl_v2.exp.exp5 analyze RAW_DIR OUT_JSON
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "data"
ERAS = {
    "A": ["2019-01-30", "2019-03-27", "2019-05-30", "2019-07-30", "2019-08-30", "2019-10-18", "2019-10-30",
          "2019-12-30", "2020-01-30", "2021-07-13", "2021-08-13"],
    "C": ["2025-11-28", "2025-12-08", "2025-12-09", "2025-12-10", "2025-12-11", "2025-12-12", "2026-05-15",
          "2026-05-18", "2026-06-12"],
}
HALF_DAYS = {"2025-11-28"}
DEV = ["AMD", "MSFT", "INTC", "NVDA"]
# Confirmation study (runs/confirm/PREREGISTRATION.md §4, secondary): the out-of-time days, simulated with the era-C
# configuration. EXP5_DAYS=oot selects them; EXP5_OOT_FOLD = which era-C agent fold to use (neither contains them).
OOT_DAYS = ["2025-12-16", "2025-12-17", "2025-12-18"]


def era_of(date: str) -> str:
    if date in OOT_DAYS:
        return "C"
    return next(e for e, d in ERAS.items() if date in d)


def selected(sym: str, era: str) -> dict:
    """The Stage 7 selection (reports/stage7_increment10.md §2), or the stock-era's entry of EXP5_SELECTION."""
    sel = os.environ.get("EXP5_SELECTION")
    if sel:
        override = json.loads(Path(sel).read_text()).get(f"{sym}/{era}")
        if override:
            return override
    if era == "A" or sym == "MSFT":
        return {"experiment": 13, "model": "m3qdrx", "bounds": "wide", "tag": "_m3qdrx_wide"}
    return {"experiment": 12, "model": "m3qdr", "bounds": "default", "tag": ""}


def held_out_fold(era: str, date: str) -> int:
    if date in OOT_DAYS:
        return int(os.environ["EXP5_OOT_FOLD"])
    days = [d for d in ERAS[era] if d not in HALF_DAYS]
    f0 = days[0::2]
    # fold k calibrates on its own half and tests on the other: a day of days[0::2] is held out by fold 1
    return 1 if date in f0 else 0


def prep(sym: str, date: str, arm: str, out: Path) -> dict:
    era = era_of(date)
    out.mkdir(parents=True, exist_ok=True)
    if arm == "bg":
        bg_model = os.environ.get("EXP5_BG_MODEL", "m3qdrx")
        p = DATA / "flow" / "params" / bg_model / sym / f"loo_{date}.json"
        (out / "params.json").write_text(p.read_text())
        cfg = {"arm": arm, "symbol": sym, "date": date, "era": era, "model": bg_model, "params": str(p),
               "agents": None, "scale": None}
        (out / "config.json").write_text(json.dumps(cfg, indent=1))
        return cfg
    sel = selected(sym, era)
    # abm_calib reads its model and bounds from the environment at import: set them first (fresh process)
    os.environ["ABM_MODEL"], os.environ["ABM_BOUNDS"] = sel["model"], sel["bounds"]
    import numpy as np

    from . import abm_calib as ab
    assert ab.MODEL == sel["model"] and ab.BOUNDS == sel["bounds"], "abm_calib was imported before prep"
    fold = held_out_fold(era, date)
    cal_dir = ab.out_dir(sym, era, fold, "labc")
    c = json.loads((cal_dir / "calibration.json").read_text())
    if date in OOT_DAYS:
        assert date not in c["test_days"] and date not in c["calibration_days"], (date, cal_dir)
    else:
        assert date in c["test_days"] and date not in c["calibration_days"], (date, cal_dir)
    v = np.exp(ab._clip(np.array(c["x"])))
    p = json.loads(ab.params_path(sel["model"], sym, date).read_text())
    p["scale"] = [float(v[0]), float(v[1])]
    (out / "params.json").write_text(json.dumps(p))
    agents = ab.agents_config(np.array(c["x"]), c["tail"], "labc", c.get("anchors"))
    # the configuration the held-out evaluation used (recomputed from x, as `abm_calib.evaluate`); the copy stored at
    # calibration agrees to the last bits of the exp/log round trip
    assert _close(json.loads(json.dumps(agents)), c["agents"]), "agents differ from the fit's"
    (out / "agents.json").write_text(json.dumps(agents))
    cfg = {"arm": arm, "symbol": sym, "date": date, "era": era, **sel, "fold": fold,
           "calibration": str(cal_dir / "calibration.json"), "params": str(ab.params_path(sel["model"], sym, date)),
           "scale": p["scale"], "agents_x": c["x"], "tail": c["tail"]}
    (out / "config.json").write_text(json.dumps(cfg, indent=1))
    return cfg


def _close(x, y, rel: float = 1e-9) -> bool:
    if isinstance(x, dict) and isinstance(y, dict):
        return x.keys() == y.keys() and all(_close(x[k], y[k], rel) for k in x)
    if isinstance(x, list) and isinstance(y, list):
        return len(x) == len(y) and all(_close(u, v, rel) for u, v in zip(x, y))
    if isinstance(x, (int, float)) and isinstance(y, (int, float)) and not isinstance(x, bool):
        return abs(x - y) <= rel * max(abs(x), abs(y), 1e-300)
    return x == y


def stock_days() -> list[tuple[str, str]]:
    if os.environ.get("EXP5_DAYS") == "oot":
        return [(s, d) for d in OOT_DAYS for s in DEV]
    return [(s, d) for e in ("A", "C") for d in ERAS[e] if d not in HALF_DAYS for s in DEV]


def tasks(out: Path, mb_per_shard: float = 12.0) -> None:
    """One line per array task: ARM SYM DATE SHARD NSHARD. Shards follow the ITCH table size (the simulated event
    rate follows the real one); the largest days first, so that the array's tail is short."""
    lines = []
    for sym, d in stock_days():
        mb = (DATA / "nasdaq/itch" / d / f"{sym}.arrow").stat().st_size / 1e6
        n = int(min(16, max(1, -(-mb // mb_per_shard))))
        lines += [(mb / n, f"main {sym} {d} {i} {n}") for i in range(n)]
    lines.sort(key=lambda x: -x[0])
    bg = []
    for sym, d in stock_days():
        mb = (DATA / "nasdaq/itch" / d / f"{sym}.arrow").stat().st_size / 1e6
        n = int(min(8, max(1, -(-mb // (4 * mb_per_shard)))))
        bg += [(mb / n, f"bg {sym} {d} {i} {n}") for i in range(n)]
    bg.sort(key=lambda x: -x[0])
    out.write_text("\n".join(x[1] for x in lines + bg) + "\n")
    print(f"{len(lines)} main + {len(bg)} bg tasks -> {out}")


def main(argv=None):
    a = sys.argv[1:] if argv is None else argv
    if a[0] == "prep":
        print(json.dumps(prep(a[1], a[2], a[3], Path(a[4]))))
    elif a[0] == "tasks":
        mb = float(a[a.index("--mb-per-shard") + 1]) if "--mb-per-shard" in a else 12.0
        tasks(Path(a[1]), mb)
    elif a[0] == "analyze":
        from .exp5_analysis import analyze
        analyze(Path(a[1]), Path(a[2]))
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
