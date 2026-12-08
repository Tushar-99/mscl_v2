"""Thin best levels (Stage 7 increment 9): time spent with the own best queue small, and the rates per second at
which such a level is ended by a cancel or by a market order, by own-queue bin × opposite-queue bin. The state
between rows is the state before the next row (exact time weights). Usage: thin_level_rates.py SYM[,SYM] RUN[,RUN]."""
import sys
import numpy as np
from mscl_v2.bench.tables import load_unit, CANCEL, MKT, NS
W = "/var/tmp/s24124/store/lone"
OWN = [100, 200, 500]          # own queue ≤ 100, 101–200, 201–500 shares
OPP = [500, 2000]              # opposite queue ≤ 500, 501–2000, > 2000
for S in sys.argv[1].split(","):
    print(S)
    for name in [f"real/{S}"] + [f"{x}_{S}" for x in sys.argv[2].split(",")]:
        f = load_unit(f"{W}/{name}", parts=("flow",)).flow
        ts = f["ts"].astype(np.int64)
        w = (ts >= 35100 * NS) & (ts < 56700 * NS)
        dt = np.append(np.diff(ts), 0) / NS  # time from row k to k + 1, in the state after row k = before row k + 1
        T = np.zeros((3, 3)); C = np.zeros((3, 3)); M = np.zeros((3, 3))
        for s, own_c, opp_c, best_c in [(1, "qb", "qa", "bid"), (-1, "qa", "qb", "ask")]:
            own = f[own_c].astype(float); opp = f[opp_c].astype(float); b = np.nan_to_num(f[best_c].astype(float))
            nxt_own, nxt_opp = np.append(own[1:], np.nan), np.append(opp[1:], np.nan)
            io = np.searchsorted(OWN, nxt_own, side="left"); ip = np.searchsorted(OPP, nxt_opp, side="left")
            ok = w & (nxt_own > 0) & (io < 3)
            np.add.at(T, (io[ok], ip[ok]), dt[ok])
            # events that end the level: the best (before the next row) differs and moved away (depletion)
            io0 = np.searchsorted(OWN, own, side="left"); ip0 = np.searchsorted(OPP, opp, side="left")
            dep = np.zeros(len(ts), bool)
            dep[:-1] = (s * (b[1:] - b[:-1]) < 0) & (b[:-1] > 0)
            e = w & dep & (own > 0) & (io0 < 3)
            for kind, A in ((CANCEL, C), (MKT, M)):
                m = e & (f["kind"] == kind)
                np.add.at(A, (io0[m], ip0[m]), 1)
        np.set_printoptions(precision=2, suppress=True, linewidth=160)
        print(f"  {name}")
        print("    seconds [own ≤100,≤200,≤500] × [opp ≤500,≤2000,>2000]:", T.round(0).tolist())
        print("    cancel-depletions per second:", (C / np.maximum(T, 1e-9)).round(3).tolist())
        print("    trade-depletions per second: ", (M / np.maximum(T, 1e-9)).round(3).tolist())
        print(f"    totals: thin-level seconds {T.sum():.0f}, cancel deaths {C.sum():.0f}, trade deaths {M.sum():.0f}")
