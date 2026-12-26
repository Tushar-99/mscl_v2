"""Passive-bias fix: analysis of reports/ranking_fix_protocol.md (Part A runs with an extra arm for the fixed model).

    python scripts/rank/fixtest.py RUN_DIR OUT NEW_ARM [--exclude A,B] [--only A,B] [--seeds 1,2,3,4]

Primary (protocol section 4):
  F1  crossing-vs-resting gap error: per stock |g(ours)| - |g(new)| > 0, where per unit
      g(arm) = bias(cross) - mean bias over the nine resting tactics, bias = mean over entries of c_arm - c_real (bp);
      a stock is the mean of its units' g.
  F2  pairwise difference error: per stock PDE(ours) - PDE(new) > 0.
  Each: one-sided Wilcoxon signed-rank over stocks, Holm over {F1, F2}, and the 95 % bootstrap CI of the mean
  difference above 0. The fix is confirmed if F1 and F2 both pass.
Also: the original study's rule (P1-P4) with the fixed model in place of ours, and every secondary analysis of
analyze.analyse for all arms.
"""
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
from scipy.stats import wilcoxon

sys.path.insert(0, "python")
from mscl_v2.rank import analyze as A  # noqa: E402
from mscl_v2.rank.place import TACTICS  # noqa: E402

BASE = ("hqr", "qr", "pois")


def gap(U, arm):
    j = list(TACTICS).index("cross")
    per = defaultdict(list)
    for u, x in U.items():
        d = (x["c"][arm] - x["c"]["real"]).mean(0)
        per[u.rsplit("_", 1)[0]].append(float(d[j] - np.delete(d, j).mean()))
    return {s: float(np.mean(v)) for s, v in per.items()}


def test(d):
    d = np.asarray(d, float)
    p = float(wilcoxon(d, alternative="greater").pvalue) if len(d) and np.any(d != 0) else np.nan
    return {"diff": A.boot_mean(d), "wins": int((d > 0).sum()), "n": int(len(d)), "p": p}


def main(argv):
    run_dir, out, new = argv[0], argv[1], argv[2]
    kw = {"exclude": ("BKNG",), "only": None, "seeds": (1, 2, 3, 4)}
    i = 3
    while i < len(argv):
        if argv[i] == "--exclude":
            kw["exclude"] = tuple(argv[i + 1].split(","))
        elif argv[i] == "--only":
            kw["only"], kw["exclude"] = tuple(argv[i + 1].split(",")), ()
        elif argv[i] == "--seeds":
            kw["seeds"] = tuple(int(s) for s in argv[i + 1].split(","))
        i += 2
    arms = ("ours", new) + BASE
    A.STRATS = list(TACTICS)
    U, n_all, n_kept, dropped = A.load_place(run_dir, arms, kw["seeds"], kw["exclude"], kw["only"])
    M = A.unit_metrics(U, arms)
    res = {"new_arm": new, "windows_read": n_all, "windows_kept": n_kept, "units": len(U), "units_dropped": dropped,
           "stocks": len({u.rsplit("_", 1)[0] for u in U})}

    g = {a: gap(U, a) for a in arms}
    res["gap"] = {a: {"per_stock": g[a], "mean": A.boot_mean(list(g[a].values())),
                      "abs_mean": A.boot_mean(np.abs(list(g[a].values())))} for a in arms}
    common = sorted(set(g["ours"]) & set(g[new]))
    F1 = test([abs(g["ours"][s]) - abs(g[new][s]) for s in common])
    po, pn = A.by_stock(M, "ours", "pde"), A.by_stock(M, new, "pde")
    common2 = sorted(set(po) & set(pn))
    F2 = test([po[s] - pn[s] for s in common2])
    for F, h in zip((F1, F2), A.holm(np.array([F1["p"] if np.isfinite(F1["p"]) else 1.0,
                                               F2["p"] if np.isfinite(F2["p"]) else 1.0]))):
        F["p_holm"] = h
        F["pass"] = bool(h < 0.05 and F["diff"]["lo"] > 0)
    gm_o, gm_n = res["gap"]["ours"]["mean"]["mean"], res["gap"][new]["mean"]["mean"]
    res["primary"] = {"F1_gap": F1, "F2_pde": F2, "confirmed": F1["pass"] and F2["pass"],
                      "share_of_gap_removed": float(1 - gm_n / gm_o) if gm_o else None}
    # every comparison of the new model with ours, descriptive
    res["new_vs_ours"] = {k: test([(1 if b == "higher" else -1) * (A.by_stock(M, new, k)[s] - A.by_stock(M, "ours", k)[s])
                                   for s in sorted(set(A.by_stock(M, new, k)) & set(A.by_stock(M, "ours", k)))])
                          for k, b in (("rho", "higher"), ("pde", "lower"), ("regret", "lower"), ("dec", "higher"))}

    # the original rule with the fixed model in place of ours
    U2 = {u: {**x, "c": {**x["c"], "ours": x["c"][new]}} for u, x in U.items()}
    M2 = A.unit_metrics(U2, ("ours",) + BASE)
    r2 = {"summary": A.summarise(M2, ("ours",) + BASE),
          "primary": {"rho": A.compare(M2, ("ours",) + BASE, "rho", "higher"),
                      "pde": A.compare(M2, ("ours",) + BASE, "pde", "lower"),
                      "regret": A.compare(M2, ("ours",) + BASE, "regret", "lower")}}
    r2["rule"] = A.rule(r2)
    res["rule_new"] = r2

    full = A.analyse(run_dir, arms=arms, seeds=kw["seeds"], exclude=kw["exclude"], only=kw["only"], part="A")
    full.pop("unit_metrics", None)
    res["analyse"] = full
    Path(out).write_text(json.dumps(res, indent=1, default=lambda x: None))

    print("entries", n_kept, "/", n_all, "units", len(U), "stocks", res["stocks"])
    for a in arms:
        m, am = res["gap"][a]["mean"], res["gap"][a]["abs_mean"]
        print(f"gap {a:10s} {m['mean']:+.3f} [{m['lo']:+.3f}, {m['hi']:+.3f}]  |gap| {am['mean']:.3f}")
    for k in ("F1_gap", "F2_pde"):
        F = res["primary"][k]
        print(k, f"{F['diff']['mean']:+.3f} [{F['diff']['lo']:+.3f}, {F['diff']['hi']:+.3f}] wins {F['wins']}/{F['n']}"
                 f" pHolm {F['p_holm']:.3g} pass {F['pass']}")
    print("confirmed", res["primary"]["confirmed"], "share of gap removed", res["primary"]["share_of_gap_removed"])
    s = full["summary"]
    for key in ("rho", "pde", "regret"):
        print(key, " ".join(f"{a} {v['mean']:.3f} [{v['lo']:.3f}, {v['hi']:.3f}]" for a, v in s[key].items()))
    print("rule (new model in place of ours)", r2["rule"])


if __name__ == "__main__":
    main(sys.argv[1:])
