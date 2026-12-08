"""Market orders against thin best queues (Stage 7 increment 9): per bin of the hit side's best queue before the order,
the seconds spent in the bin, the market-order hit rate per second, the fraction of hits that deplete the level and
the median size relative to the queue. Usage: thin_level_hits.py SYM[,SYM] RUN[,RUN]."""
import sys
import numpy as np
from mscl_v2.bench.tables import load_unit, MKT, NS
W = "/var/tmp/s24124/store/lone"
EDGES = [100, 200, 500, 1000, 2000, 5000]
LAB = ["≤100", "≤200", "≤500", "≤1000", "≤2000", "≤5000", ">5000"]
for S in sys.argv[1].split(","):
    print(S)
    for name in [f"real/{S}"] + [f"{x}_{S}" for x in sys.argv[2].split(",")]:
        f = load_unit(f"{W}/{name}", parts=("flow",)).flow
        ts = f["ts"].astype(np.int64)
        w = (ts >= 35100 * NS) & (ts < 56700 * NS)
        dt = np.append(np.diff(ts), 0) / NS
        nb = len(EDGES) + 1
        T = np.zeros(nb); H = np.zeros(nb); D = np.zeros(nb); R = [[] for _ in range(nb)]
        for s, q_c, best_c in [(-1, "qb", "bid"), (1, "qa", "ask")]:  # sell MKT hits the bid, buy MKT the ask
            q = f[q_c].astype(float); b = np.nan_to_num(f[best_c].astype(float))
            nq = np.append(q[1:], np.nan)
            i1 = np.searchsorted(EDGES, nq, side="left"); ok = w & (nq > 0)
            np.add.at(T, i1[ok], dt[ok])
            i0 = np.searchsorted(EDGES, q, side="left")
            dep = np.zeros(len(ts), bool)
            dep[:-1] = (-s * (b[1:] - b[:-1]) < 0) & (b[:-1] > 0)   # bid falls / ask rises
            m = w & (f["kind"] == MKT) & (f["side"] == s) & (q > 0)
            np.add.at(H, i0[m], 1); np.add.at(D, i0[m & dep], 1)
            for k in np.flatnonzero(m):
                R[i0[k]].append(f["qty"][k] / q[k])
        print(f"  {name}: hits {H.sum():.0f}, depleting {D.sum():.0f}, median queue-bin of hits "
              f"{LAB[int(np.searchsorted(np.cumsum(H), H.sum() / 2))]}")
        print("    " + "  ".join(f"{LAB[i]:>6}: {T[i]:6.0f}s {H[i] / max(T[i], 1e-9):5.2f}/s "
                                  f"dep {D[i] / max(H[i], 1):4.2f} size/q {np.median(R[i]) if R[i] else np.nan:4.2f}"
                                  for i in range(nb) if i < 4))
        print("    " + "  ".join(f"{LAB[i]:>6}: {T[i]:6.0f}s {H[i] / max(T[i], 1e-9):5.2f}/s "
                                  f"dep {D[i] / max(H[i], 1):4.2f} size/q {np.median(R[i]) if R[i] else np.nan:4.2f}"
                                  for i in range(nb) if i >= 4))
