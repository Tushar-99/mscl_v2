"""M4 level-age multipliers by iterated indirect inference on one day: g, k ← g, k · (real rate / simulated rate)."""
import json, subprocess, sys
import numpy as np
from mscl_v2.bench.tables import load_unit, ADD, NS
from mscl_v2.calib.m1 import la_stats, la_ratio
W = "/var/tmp/s24124/store/lone"
DAY = "2019-12-30"
np.set_printoptions(precision=2, suppress=True, linewidth=200)


def level_life(stem):
    f = load_unit(stem, parts=("flow",)).flow
    ts = f["ts"].astype(np.int64); k = f["kind"]; off = f["off"]; sd = f["side"]
    life, imp, joins = [], 0, []
    for s, col, better in [(1, "bid", 1), (-1, "ask", -1)]:
        b = f[col].astype(float); ch = np.where(np.diff(b) != 0)[0] + 1
        nb = np.append(b[1:], np.nan)
        idx = np.where((k == ADD) & (sd == s) & (off < 0) & (ts >= 35100 * NS) & (ts < 56700 * NS) & (nb == f["price"]))[0]
        for i in idx:
            j = ch[np.searchsorted(ch, i + 2):]
            if not len(j):
                continue
            j = j[0]; p = f["price"][i]
            life.append((ts[j - 1] - ts[i]) / NS); imp += better * (b[j] - p) > 0
            seg = slice(i + 1, j); joins.append(int(((k[seg] == ADD) & (sd[seg] == s) & (f["price"][seg] == p)).sum()))
    L, J = np.array(life), np.array(joins)
    return f"levels {len(L):5d} life q25/50/75 {np.quantile(L,.25)*1e3:7.1f} {np.median(L)*1e3:7.1f} {np.quantile(L,.75)*1e3:8.1f} ms improved {imp/len(L):.2f} joins med {np.median(J):.0f} zero {np.mean(J==0):.2f}"


BETA = {"INTC": 0.1, "AMD": 0.3}
for S in sys.argv[1:]:
    base = json.load(open(f"data/flow/params/m3qdrc1rb/{S}/loo_{DAY}.json"))
    base["burst"]["rate"] = [[x * BETA[S] for x in r] for r in base["burst"]["rate"]]
    real = la_stats(load_unit(f"{W}/real/{S}", parts=("flow",)))
    print(S, "real   ", level_life(f"{W}/real/{S}"))
    stem = f"{W}/simb{BETA[S]}_{S}"
    g = np.ones((2, 8)); kk = np.ones((2, 8))
    for it in range(5):
        sim = la_stats(load_unit(stem, parts=("flow",)))
        q = la_ratio([real], [sim])
        print(f"  it {it} {level_life(stem)}\n        join ratio {q['join'][0]}\n        canc ratio {q['cancel'][0]}")
        if it == 4:
            break
        g[:, 2:] *= np.sqrt(q["join"][:, 2:]); kk[:, 2:] *= np.sqrt(q["cancel"][:, 2:])
        p = json.loads(json.dumps(base)); p["level_age"] = {"join": g.tolist(), "cancel": kk.tolist()}
        json.dump(p, open(f"{W}/m4b_{S}_{it}.json", "w"))
        stem = f"{W}/m4bsim_{S}_{it}"
        subprocess.run(["target/release/flow-sim", f"data/nasdaq/itch/{DAY}", S, "--model", "m3", "--params", f"{W}/m4b_{S}_{it}.json",
                        "--from", "09:45", "--to", "15:45", "--seed", "3", "--out", stem], check=True, stdout=subprocess.DEVNULL)
    print("  final g", g[0], "\n  final k", kk[0])
