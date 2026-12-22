"""Confirmation study: sensitivity analyses added after the freeze (exploratory; the pre-registered analysis is
`confirm.analyze`, unchanged). Same inputs and the same J definition; nothing here is used to confirm a claim.

* Per-moment error: mean z^2 of each of the 13 moments per stock-era and arm (where the models differ).
* Leave-one-moment-out: the paired comparisons of the primary tests with J recomputed on 12 moments, 13 times.
* Robust J: median |z| over moments and days instead of mean z^2.
* Unit = stock (eras pooled per instrument), to answer "is one instrument counted twice?".

    python -m mscl_v2.exp.confirm_extra OUT      writes OUT.json and OUT.md
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

from .common import DEV, EXCLUDED, OOI
from .confirm import (BG_MODELS, BG_TAG, FULL_TAG, MOMENT_NAMES, _load_mom, _load_stat_mom, _wilcoxon_less,
                      days_with_tables, oot_days, real_mom, stock_eras)

PAIRS = {"J-agents": ("full", "bg_eval"), "J-vs-M1": ("m3qdrkt", "m1"), "J-vs-M0": ("m3qdrkt", "m0"),
         "J-M7": ("m3qdrkt", "m3qdrk")}


def _z(sims: dict, real: dict, sd: np.ndarray) -> np.ndarray | None:
    if any(sims.get(d) is None for d in real):
        return None
    return np.array([(sims[d] - real[d]) / sd for d in real])


def unit_z(part: str) -> list[dict]:
    """[{sym, era, z: {arm: days x 13}}] for the OOI stock-eras or the OOT instruments."""
    units = []
    if part == "ooi":
        for sym, era in stock_eras(OOI):
            days = days_with_tables(sym, era)
            real = {d: real_mom(sym, d) for d in days}
            sd = np.std(np.array(list(real.values())), axis=0, ddof=1)
            z = {arm: _z({d: _load_mom(arm, sym, d) for d in days}, real, sd) for arm in BG_MODELS}
            z["full"] = _z({d: _load_stat_mom(FULL_TAG, sym, d) for d in days}, real, sd)
            z["bg_eval"] = _z({d: _load_stat_mom(BG_TAG, sym, d) for d in days}, real, sd)
            units.append({"sym": sym, "era": era, "z": z})
    else:
        for sym in DEV + [s for s in OOI if (s, "C") not in EXCLUDED]:
            days = oot_days(sym)
            if not days:
                continue
            train = days_with_tables(sym, "C")
            sd = np.std(np.array([real_mom(sym, x) for x in train]), axis=0, ddof=1)
            real = {d: real_mom(sym, d) for d in days}
            z = {arm: _z({d: _load_mom(f"oot_{arm}", sym, d) for d in days}, real, sd) for arm in BG_MODELS}
            # FULL and its background: the two agent folds pooled as extra days (as the mean over folds of J)
            for key, arm in (("full", "oot_full_f"), ("bg_eval", "oot_bg_full_f")):
                zs = [_z({d: _load_mom(f"{arm}{f}", sym, d) for d in days}, real, sd) for f in (0, 1)]
                z[key] = None if any(x is None for x in zs) else np.concatenate(zs)
            units.append({"sym": sym, "era": "OOT", "z": z})
    return units


def _J(z: np.ndarray | None, keep: np.ndarray | None = None) -> float | None:
    if z is None:
        return None
    zz = z if keep is None else z[:, keep]
    return float(np.mean(zz ** 2))


def _robust(z: np.ndarray | None) -> float | None:
    return None if z is None else float(np.median(np.abs(z)))


def _pair(units, a, b, f) -> dict:
    ok = [u for u in units if f(u["z"][a]) is not None and f(u["z"][b]) is not None]
    if not ok:
        return {"n": 0}
    return _wilcoxon_less(np.array([f(u["z"][a]) for u in ok]), np.array([f(u["z"][b]) for u in ok]))


def analyse(units: list[dict]) -> dict:
    res = {"per_moment": {}, "lomo": {}, "robust": {}, "by_stock": {}}
    arms = list(BG_MODELS) + ["full", "bg_eval"]
    for arm in arms:
        zs = [u["z"][arm] for u in units if u["z"][arm] is not None]
        if zs:
            res["per_moment"][arm] = {"units": len(zs),
                                      "mean_z2": dict(zip(MOMENT_NAMES, np.mean([np.mean(z ** 2, axis=0) for z in zs],
                                                                                axis=0).tolist())),
                                      "median_z": dict(zip(MOMENT_NAMES, np.median([np.mean(z, axis=0) for z in zs],
                                                                                   axis=0).tolist()))}
    for name, (a, b) in PAIRS.items():
        res["lomo"][name] = {}
        for m, mn in enumerate(MOMENT_NAMES):
            keep = np.array([i for i in range(len(MOMENT_NAMES)) if i != m])
            t = _pair(units, a, b, lambda z, k=keep: _J(z, k))
            res["lomo"][name][mn] = {k: t.get(k) for k in ("n", "wins", "p")}
        ps = [v["p"] for v in res["lomo"][name].values() if v.get("p") is not None]
        res["lomo"][name]["max_p"] = max(ps) if ps else None
        res["robust"][name] = _pair(units, a, b, _robust)
        # one unit per instrument: J averaged over its eras
        by = {}
        for u in units:
            ja, jb = _J(u["z"][a]), _J(u["z"][b])
            if ja is not None and jb is not None:
                by.setdefault(u["sym"], []).append((ja, jb))
        if by:
            A_ = np.array([np.mean([x[0] for x in v]) for v in by.values()])
            B_ = np.array([np.mean([x[1] for x in v]) for v in by.values()])
            res["by_stock"][name] = _wilcoxon_less(A_, B_)
    return res


def main(out: str) -> None:
    res = {}
    for part in ("ooi", "oot"):
        units = unit_z(part)
        res[part] = analyse(units)
        res[part]["units"] = [f"{u['sym']} {u['era']}" for u in units]
        res[part]["J"] = {f"{u['sym']} {u['era']}": {arm: _J(z) for arm, z in u["z"].items()} for u in units}
    Path(out + ".json").write_text(json.dumps(res, indent=1, default=float) + "\n")
    L = ["# Confirmation study: sensitivity (exploratory, added after the freeze)", ""]
    for part, title in (("ooi", "Out-of-instrument"), ("oot", "Out-of-time")):
        r = res[part]
        L += [f"## {title}", "", "| Comparison | robust J (median abs z): wins / n, p | one unit per stock: wins / n, p | "
              "leave-one-moment-out: largest p |", "|---|---|---|---|"]
        for name in PAIRS:
            rb, bs = r["robust"].get(name, {}), r["by_stock"].get(name, {})
            mp = r["lomo"].get(name, {}).get("max_p")
            L.append(f"| {name} | {rb.get('wins')}/{rb.get('n')}, {rb.get('p', float('nan')):.2g} | "
                     f"{bs.get('wins')}/{bs.get('n')}, {bs.get('p', float('nan')):.2g} | "
                     + ("–" if mp is None else f"{mp:.2g}") + " |")
        L += ["", "Per-moment mean z² (mean over units):", "",
              "| Arm | " + " | ".join(MOMENT_NAMES) + " |", "|---|" + "---|" * len(MOMENT_NAMES)]
        for arm, v in r["per_moment"].items():
            L.append(f"| {arm} | " + " | ".join(f"{v['mean_z2'][m]:.1f}" for m in MOMENT_NAMES) + " |")
        L.append("")
    Path(out + ".md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    main(sys.argv[1])
