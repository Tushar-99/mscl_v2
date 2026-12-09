"""Synthetic recovery of the increment-3 components through the engine: the stratified cancellation hazard with the
own L1 size covariate at the best and the distance covariate behind it (M2qd) and the excitation (M3qd = M2qd +
excitation).

* Truth, per stock (era A): the M3qdr leave-one-day-out fit (M3qd with the replace marks by location) whose held-out day is the era's first day (a parameter set the
  estimators produced from 10 real days).
* Dataset j: N_DAYS synthetic days; day k starts from the real 09:45 book of era day k mod n and runs M3(truth) until
  15:45; the observer records it as for real days.
* Refit with the real-data estimators: the M2qd cancellation part (`calib/m1.em_c2(size=True)` with the exposures
  at and behind the best; 90 % day-block bootstrap intervals, B draws) and the excitation (`calib/hawkes.em`, SQUAREM, from α = 0.01,
  with the truth's baseline as start). The excitation EM costs minutes per run, so its uncertainty is judged across
  datasets (bias, RMSE, z of the mean) instead of by bootstrap coverage. The day statistics of every set are kept
  (`sets_path`) so the cancellation part can be re-analysed without simulating again.

Checked (cancellation): the identified planned rates, h_B(class, age) · r(z) at the best and h_P(class, age) · g(d)
behind it (`identified_cancel`). The split into a hazard and its covariate factors is not identified (both are
normalised to an exposure-weighted mean 1, and synthetic days weight the cells differently from the real days the truth
was fitted on), their product is: per side, the ratio estimate / truth in the 8 cells with most cancels expected under
the truth on the real days, and the expected-count ratio Σ E·λ̂ / Σ E·λ over all cells with at least MIN_EXPECTED
expected cancels in the set (E the set's exposure); 1 when recovered. With the replace probability by location (3 per
side). Excitation: the expected children per parent type (6), the 8 largest α cells, the spectral radius.

G7 (Stage 7 increment 10): the environment selects the truth's model and era, RECOV_MODEL (default m3qdr) and
RECOV_ERA (default A), and the number of sets RECOV_SETS (default 10). A truth with a capped cancellation prior
(m3qdrx: `provenance.m3qdrx.prior_cap`) is refitted with the same cap; a truth with the trade-gap refill (EV-19) also
gets the refill checked: its probability and median latent delay per kind and opener, from `m1.refill_stats` of the
synthetic days, with day-block bootstrap intervals. Outputs of a model or era other than m3qdr / A go to
`recov_<model>_<era>` (the increment-3 sets stay as they are).

Steps:
  python -m mscl_v2.exp.m3_recovery truth SYM
  python -m mscl_v2.exp.m3_recovery set SYM J [--threads N]
  python -m mscl_v2.exp.m3_recovery cancel SYM J    (re-check the cancellation part of a finished set from its day statistics)
  python -m mscl_v2.exp.m3_recovery analyze OUT.json SYM [...]
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np

from ..bench.tables import CANCEL, MKT, load_unit
from ..calib import hawkes, m1
from .common import DATA, ROOT, load_pickle, save_pickle
from .m1_screen import bins_path, daystats_path, params_path, screen_days

N_DAYS, B = 10, 100
N_SETS = int(os.environ.get("RECOV_SETS", "10"))
ERA = os.environ.get("RECOV_ERA", "A")
MODEL = os.environ.get("RECOV_MODEL", "m3qdr")
TAG = MODEL if (MODEL, ERA) == ("m3qdr", "A") else f"{MODEL}_{ERA}"


def truth_path(sym: str) -> Path:
    return DATA / "flow" / "params" / MODEL / sym / f"truth_{ERA}.json"


def checks_path(sym: str) -> Path:
    return DATA / "flow" / "params" / MODEL / sym / f"truth_{ERA}_checks.json"


def result_path(sym: str, j: int) -> Path:
    return DATA / "flow" / "stats" / f"recov_{TAG}" / sym / f"{j:02d}.json"


def sets_path(sym: str, j: int) -> Path:
    return DATA / "flow" / "stats" / f"recov_{TAG}" / sym / f"{j:02d}_daystats.pkl"


def refill_sets_path(sym: str, j: int) -> Path:
    return DATA / "flow" / "stats" / f"recov_{TAG}" / sym / f"{j:02d}_refill.pkl"


def prior_cap(p: dict) -> float | None:
    """The capped-prior weight a0 the truth was fitted with (None = the plain prior)."""
    return ((p.get("provenance") or {}).get("m3qdrx") or {}).get("prior_cap")


REFILL_GROUPS = ("refill probability (2 kinds × 2 openers)", "refill median latent delay (2 kinds × 2 openers)")


def vector_refill(st: list[dict] | None = None, p: dict | None = None) -> dict[str, np.ndarray]:
    """Refill probability and median latent delay per kind (follow, against) and opener (trade, cancel): fitted from the
    day statistics `st`, or the truth's values from the params `p`."""
    if st is not None:
        pm, pc = m1.refill_params([x["mkt"] for x in st]), m1.refill_params([x["cancel"] for x in st])
    else:
        pm, pc = p["refill"], p["refill_cancel"]
    q = pm["delay_q"] + pc["delay_q"]
    return dict(zip(REFILL_GROUPS, (np.array(pm["prob"] + pc["prob"], float), np.array([x[len(x) // 2] for x in q], float))))


def truth(sym: str) -> None:
    days = screen_days(ERA)
    src = params_path(MODEL, sym, days[0])
    shutil.copyfile(src, truth_path(sym))
    ds = [load_pickle(daystats_path(sym, d)) for d in days if daystats_path(sym, d).exists()]
    Nb = sum(d.Nc for d in ds)[..., 1:].sum(axis=(3, 4))  # [side, class, age] at the best (cells: drift, z)
    p = json.loads(src.read_text())
    a = np.asarray(p["hawkes"]["alpha"])
    top_alpha = [list(map(int, np.unravel_index(i, a.shape))) for i in np.argsort(-a.ravel())[:8]]
    checks = {
        "top_best": [[[int(c), int(g)] for c, g in zip(*np.unravel_index(np.argsort(-Nb[k].ravel())[:8], Nb[k].shape))] for k in range(2)],
        "top_alpha": top_alpha,
        "days": days,
        "bins": json.loads(bins_path(sym, ERA).read_text())["bins"],
        "source": str(src.relative_to(DATA.parent)),
    }
    checks_path(sym).write_text(json.dumps(checks) + "\n")
    print(sym, "truth from", src, "top α", top_alpha[:3])


MIN_EXPECTED = 200.0  # cancels expected under the truth in the set for a cell to enter the pooled comparison
N_TOP = 8  # cells per side and location compared one by one


def rates(c: dict, k: int) -> tuple[np.ndarray, np.ndarray]:
    """Identified planned cancellation rates of side k from a fitted M2qd part, as the params file stores it (`cancel`)
    or as `m1.em_c2` returns it: h_B · r at the best [class, age, z], h_P · g behind it [class, age, d]."""
    if "best" in c:
        hb, r, hp, g = c["best"]["planned"][k], c["best"]["mult"][k], c["planned"][k], c["away"][k]
    else:
        hb, r, hp, g = c["planned_best"], c["mult"], c["planned"], c["dist_mult"]
    hb, r, hp, g = (np.asarray(x, float) for x in (hb, r, hp, g))
    return hb[:, :, None] * r[None, None, :], hp[:, :, None] * g[None, None, :]


def top_cells(sym: str, truth: dict) -> dict:
    """The N_TOP cells per side at the best and behind it with most cancels expected under the truth on the real era
    days (fixed across sets)."""
    ds = [load_pickle(daystats_path(sym, d)) for d in screen_days(ERA) if daystats_path(sym, d).exists()]
    EB, ED = sum(d.EB for d in ds), sum(d.ED for d in ds)
    out = {"best": [], "behind": []}
    for k in range(2):
        lb, ld = rates(truth, k)
        for key, w in (("best", lb * EB[k]), ("behind", ld * ED[k])):
            out[key].append([list(map(int, np.unravel_index(i, w.shape))) for i in np.argsort(-w.ravel())[:N_TOP]])
    return out


def identified_cancel(est: list[dict], truth: dict, EB: np.ndarray, ED: np.ndarray, top: dict) -> dict[str, np.ndarray]:
    """Ratios estimate / truth of the identified planned rates (module docstring); EB, ED the set's exposures
    [side, class, age, z | d]."""
    out = {"cb": [], "cd": [], "pb": [], "pd": []}
    for k in range(2):
        (tb, td), (eb, ed) = rates(truth, k), rates(est[k], k)
        for key, lt, le, E in (("b", tb, eb, EB[k]), ("d", td, ed, ED[k])):
            cells = top["best" if key == "b" else "behind"][k]
            out["c" + key].append([le[tuple(x)] / lt[tuple(x)] for x in cells])
            w = lt * E
            m = w >= MIN_EXPECTED
            out["p" + key].append((le * E)[m].sum() / w[m].sum())
    return {
        "at-best rate h_B·r, 8 top cells per side (ratio to truth)": np.concatenate(out["cb"]),
        "behind-best rate h_P·g, 8 top cells per side (ratio to truth)": np.concatenate(out["cd"]),
        "at-best expected cancels, cells ≥ 200 (ratio to truth, per side)": np.array(out["pb"]),
        "behind-best expected cancels, cells ≥ 200 (ratio to truth, per side)": np.array(out["pd"]),
    }


def vector_cancel(c2: list[dict], truth: dict, EB: np.ndarray, ED: np.ndarray, top: dict) -> dict[str, np.ndarray]:
    return {**identified_cancel(c2, truth, EB, ED, top),
            "replace probability by location (3 per side)": np.concatenate([np.asarray(c2[k]["loc_prob"], float) for k in range(2)])}


def truth_vector_cancel(p: dict) -> dict[str, np.ndarray]:
    """The truth's values of `vector_cancel`: every ratio 1."""
    return {
        "at-best rate h_B·r, 8 top cells per side (ratio to truth)": np.ones(2 * N_TOP),
        "behind-best rate h_P·g, 8 top cells per side (ratio to truth)": np.ones(2 * N_TOP),
        "at-best expected cancels, cells ≥ 200 (ratio to truth, per side)": np.ones(2),
        "behind-best expected cancels, cells ≥ 200 (ratio to truth, per side)": np.ones(2),
        "replace probability by location (3 per side)": np.concatenate([np.asarray(p["replace"]["loc_prob"][k], float) for k in range(2)]),
    }


HAWKES_GROUPS = ("children per parent (6 parent types)", "alpha, 8 largest cells", "spectral radius")


def vector_hawkes(alpha: np.ndarray, ck: dict) -> dict[str, np.ndarray]:
    return dict(zip(HAWKES_GROUPS, (hawkes.branching(alpha), np.array([alpha[c, p, m] for c, p, m in ck["top_alpha"]]),
                                    np.array([hawkes.spectral_radius(alpha)]))))


def _c2(days: list, idx=None, cap: float | None = None) -> list[dict]:
    sel = days if idx is None else [days[i] for i in idx]
    Nc, EP, ER, EB, NcD, ED, RL = (sum(getattr(d, a) for d in sel) for a in ("Nc", "EP", "ER", "EB", "NcD", "ED", "repl_loc"))
    out = [m1.em_c2(Nc[k], EP[k], ER[k], EB[k], size=True, NcD=NcD[k], ED=ED[k], prior_cap=cap) for k in range(2)]
    for k in range(2):
        out[k]["loc_prob"] = RL[k, :, 1] / np.maximum(RL[k, :, 0], 1)
    return out


def _flow_sim() -> str:
    if os.environ.get("FLOWSIM"):
        return str(ROOT / os.environ["FLOWSIM"])
    return str(ROOT / "bin/flow-sim") if (ROOT / "bin/flow-sim").exists() else str(ROOT / "target/release/flow-sim")


def one_set(sym: str, j: int, threads: int = 1) -> None:
    out = result_path(sym, j)
    if out.exists():
        return
    ck = json.loads(checks_path(sym).read_text())
    days, bins = ck["days"], ck["bins"]
    tp = truth_path(sym)
    p = json.loads(tp.read_text())
    work = DATA / "flow" / "sim_recov_m3" / (f"{sym}_{j:02d}" if TAG == "m3qdr" else f"{TAG}_{sym}_{j:02d}")
    work.mkdir(parents=True, exist_ok=True)
    ds, evs, rs = [], [], []
    for k in range(N_DAYS):
        d = days[k % len(days)]
        stem = work / f"{k:02d}"
        subprocess.run([_flow_sim(), str(DATA / "nasdaq/itch" / d), sym, "--model", "m3", "--params", str(tp), "--from", "09:45",
                        "--to", "15:45", "--seed", str(800_000 + 1000 * j + k), "--out", str(stem)], check=True, stdout=subprocess.DEVNULL)
        u = load_unit(stem, parts=("flow", "orders"), orders_alive=True)
        ds.append(m1.day_stats(u, bins, f"{sym} recov3 {j} {k}"))
        evs.append(hawkes.events(u, bins))
        if p.get("refill") is not None:
            rs.append({"mkt": m1.refill_stats(u, opener=MKT), "cancel": m1.refill_stats(u, opener=CANCEL)})
        del u
        for part in ("flow", "orders", "grid"):
            Path(f"{stem}.{part}.arrow").unlink(missing_ok=True)
        print(f"set {j} day {k} ({d}) done", flush=True)
    save_pickle(ds, sets_path(sym, j))
    if rs:
        save_pickle(rs, refill_sets_path(sym, j))
    start = dict(p)
    start.pop("hawkes", None)
    fit = hawkes.em(evs, np.stack([d.T for d in ds]), start, iters=800, threads=threads, accel="squarem")
    res = {"estimate": {g: v.tolist() for g, v in vector_hawkes(fit["alpha"], ck).items()}, "q05": {}, "q95": {},
           "hawkes_iterations": fit["iterations"]}
    _cancel_into(res, sym, j, ds, p)
    if rs:
        _refill_into(res, j, rs)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res) + "\n")
    print("set done", out, flush=True)


def _cancel_into(res: dict, sym: str, j: int, ds: list, p: dict) -> None:
    """Cancellation part of set j into its result `res`: estimate on all days, 90 % day-block bootstrap intervals."""
    top = top_cells(sym, p["cancel"])
    EB, ED = sum(d.EB for d in ds), sum(d.ED for d in ds)
    cap = prior_cap(p)
    est = vector_cancel(_c2(ds, cap=cap), p["cancel"], EB, ED, top)
    rng = np.random.default_rng(9000 + j)
    boots = [vector_cancel(_c2(ds, rng.integers(0, len(ds), len(ds)), cap), p["cancel"], EB, ED, top) for _ in range(B)]
    for part in ("estimate", "q05", "q95"):  # drop the cancellation groups of an earlier check
        res[part] = {g: v for g, v in res[part].items() if g in HAWKES_GROUPS or g in REFILL_GROUPS}
    res["estimate"].update({g: v.tolist() for g, v in est.items()})
    res["q05"].update({g: np.quantile([b[g] for b in boots], 0.05, axis=0).tolist() for g in est})
    res["q95"].update({g: np.quantile([b[g] for b in boots], 0.95, axis=0).tolist() for g in est})
    res["cancel_cells"] = top


def _refill_into(res: dict, j: int, rs: list[dict]) -> None:
    """Refill part of set j: estimate on all days, 90 % day-block bootstrap intervals."""
    est = vector_refill(rs)
    rng = np.random.default_rng(9500 + j)
    boots = [vector_refill([rs[i] for i in rng.integers(0, len(rs), len(rs))]) for _ in range(B)]
    res["estimate"].update({g: v.tolist() for g, v in est.items()})
    res["q05"].update({g: np.quantile([b[g] for b in boots], 0.05, axis=0).tolist() for g in est})
    res["q95"].update({g: np.quantile([b[g] for b in boots], 0.95, axis=0).tolist() for g in est})


def recheck_cancel(sym: str, j: int) -> None:
    """Re-run the cancellation check of a finished set from its saved day statistics (no simulation, no excitation
    refit)."""
    out = result_path(sym, j)
    res = json.loads(out.read_text())
    _cancel_into(res, sym, j, load_pickle(sets_path(sym, j)), json.loads(truth_path(sym).read_text()))
    out.write_text(json.dumps(res) + "\n")
    print("cancel check done", out, flush=True)


def analyze(out: str, syms: list[str]) -> None:
    res = {}
    for sym in syms:
        ck = json.loads(checks_path(sym).read_text())
        p = json.loads(truth_path(sym).read_text())
        tc = truth_vector_cancel(p)
        if p.get("refill") is not None:
            tc.update(vector_refill(p=p))
        th = vector_hawkes(np.asarray(p["hawkes"]["alpha"]), ck)
        sets = [json.loads(result_path(sym, j).read_text()) for j in range(N_SETS) if result_path(sym, j).exists()]
        groups = {}
        for g, tv in {**tc, **th}.items():
            e = np.array([s["estimate"][g] for s in sets if g in s["estimate"]])
            if not len(e):
                continue
            with np.errstate(divide="ignore", invalid="ignore"):
                rel = (e - tv) / np.where(tv != 0, tv, np.nan)
                z = (e.mean(axis=0) - tv) / (e.std(axis=0, ddof=1) / np.sqrt(len(e)))
            gr = {"n_sets": len(e), "n_params": int(len(tv)), "mean_rel_bias": float(np.nanmean(rel.mean(axis=0))),
                  "max_abs_rel_bias": float(np.nanmax(np.abs(rel.mean(axis=0)))), "rel_rmse": float(np.sqrt(np.nanmean(rel ** 2))),
                  "max_abs_z_bias": float(np.nanmax(np.abs(z))) if np.isfinite(z).any() else None}
            if g in tc:
                lo = np.array([s["q05"][g] for s in sets])
                hi = np.array([s["q95"][g] for s in sets])
                cov = (lo <= tv) & (tv <= hi)
                gr["coverage_90"] = float(cov.mean())
                gr["coverage_by_param"] = cov.mean(axis=0).round(3).tolist()
                # smallest factor on the bootstrap half-widths (about the interval centre) that reaches 0.9 coverage
                c, h = (lo + hi) / 2, (hi - lo) / 2
                gr["inflate_to_90"] = next((float(k) for k in np.round(np.arange(1.0, 50.001, 0.05), 2)
                                            if (np.abs(tv - c) <= k * h).mean() >= 0.9), None)
            groups[g] = gr
            print(f"{sym:5s} {g:44s} " + (f"cov {gr['coverage_90']:.3f}  " if "coverage_90" in gr else "") +
                  f"bias {gr['mean_rel_bias']:+.4f}  rmse {gr['rel_rmse']:.4f}  max|z| {gr['max_abs_z_bias']}")
        res[sym] = {"groups": groups, "n_sets": len(sets), "days_per_set": N_DAYS, "bootstrap_draws": B, "truth": ck["source"],
                    "model": MODEL, "era": ERA, "prior_cap": prior_cap(p)}
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_text(json.dumps(res, indent=1, default=float) + "\n")


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("truth")
    a.add_argument("sym")
    a = sub.add_parser("set")
    a.add_argument("sym")
    a.add_argument("j", type=int)
    a.add_argument("--threads", type=int, default=1)
    a = sub.add_parser("cancel")
    a.add_argument("sym")
    a.add_argument("j", type=int)
    a = sub.add_parser("analyze")
    a.add_argument("out")
    a.add_argument("syms", nargs="+")
    x = ap.parse_args(argv)
    if x.cmd == "truth":
        truth(x.sym)
    elif x.cmd == "set":
        one_set(x.sym, x.j, x.threads)
    elif x.cmd == "cancel":
        recheck_cancel(x.sym, x.j)
    else:
        analyze(x.out, x.syms)


if __name__ == "__main__":
    sys.exit(main())
