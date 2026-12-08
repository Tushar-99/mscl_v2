"""M5 direction check with a stability cap: scale ρ in every state cell whose child-to-child branching matrix
ρ_c(x) Σ_m α has spectral radius above CAP down to CAP, then simulate (post-processing of m5_local.py's fits)."""
import json, subprocess, sys
import numpy as np
W = "/var/tmp/s24124/store/lone"
DAY = "2019-12-30"
PO = [0, 1, 4, 5]


def cap_rho(h: dict, cap: float) -> tuple[list, int]:
    r = np.array(h["rho"], dtype=float)
    a = np.array(h["alpha"]).sum(2)
    n = 0
    for x in range(r.shape[1]):
        M = np.array([[r[c, x] * a[c, PO[cp]] for cp in range(4)] for c in range(4)])
        R = max(abs(np.linalg.eigvals(M)))
        if R > cap:
            r[:, x] *= cap / R
            n += 1
    return r.tolist(), n


cap = float(sys.argv[2])
MKT_ONLY = len(sys.argv) > 3 and sys.argv[3] == "mkt"
for S in sys.argv[1].split(","):
    p = json.load(open(f"{W}/m5_{S}.json"))
    if MKT_ONLY:  # adds keep the state-blind excitation
        p["hawkes"]["rho"][0] = [1.0] * len(p["hawkes"]["rho"][0])
        p["hawkes"]["rho"][1] = [1.0] * len(p["hawkes"]["rho"][1])
    p["hawkes"]["rho"], n = cap_rho(p["hawkes"], cap)
    tag = f"m5c{int(cap * 100)}" + ("m" if MKT_ONLY else "")
    json.dump(p, open(f"{W}/{tag}_{S}.json", "w"))
    print(S, tag, "cells capped:", n, flush=True)
    subprocess.run(["timeout", "600", "target/release/flow-sim", f"data/nasdaq/itch/{DAY}", S, "--model", "m3", "--params",
                    f"{W}/{tag}_{S}.json", "--from", "09:45", "--to", "15:45", "--seed", "3", "--out", f"{W}/sim{tag}_{S}"],
                   check=True, stdout=subprocess.DEVNULL)
