"""How best levels end (Stage 7 increment 7 §3): every change of a side's best price in 09:45–15:45 is classified by
the row that made it: a better price (ADD inside the spread), the level's last visible quantity taken by a market
order (MKT), or cancelled (CANCEL). For depletions, the displayed queue at the best just before (shares, and orders
when the row records them)."""
import sys
import numpy as np
from mscl_v2.bench.tables import load_unit, ADD, CANCEL, MKT
W = "/var/tmp/s24124/store/lone"
for S in sys.argv[1].split(","):
    print(S)
    for name in [f"real/{S}"] + [f"{x}_{S}" for x in (sys.argv[2].split(",") if len(sys.argv) > 2 else ["simr"])]:
        u = load_unit(f"{W}/{name}", parts=("flow",)); f = u.flow
        ts = f["ts"].astype(np.int64); k = f["kind"]
        res = {"better": 0, "mkt": 0, "cancel": 0, "other": 0}
        q_mkt, q_can, nl_can = [], [], []
        for s, col, qcol, better in [(1, "bid", "qb", 1), (-1, "ask", "qa", -1)]:
            b = np.nan_to_num(f[col].astype(float), nan=0.0)
            i = np.where(b[1:] != b[:-1])[0]  # row i changed the best
            i = i[(ts[i] >= u.t0) & (ts[i] < u.t1) & (b[i] > 0) & (b[i + 1] > 0)]
            up = better * (b[i + 1] - b[i]) > 0
            res["better"] += int((up & (k[i] == ADD)).sum())
            dn = ~up
            for kind, key, store in ((MKT, "mkt", q_mkt), (CANCEL, "cancel", q_can)):
                m = dn & (k[i] == kind)
                res[key] += int(m.sum())
                store.extend(f[qcol][i[m]].astype(float))
                if kind == CANCEL:
                    nl_can.extend(np.nan_to_num(f["n_level"][i[m]]))
            res["other"] += int((up & (k[i] != ADD)).sum() + (dn & (k[i] != MKT) & (k[i] != CANCEL)).sum())
        n = sum(res.values())
        qm, qc = np.array(q_mkt), np.array(q_can)
        print(f"  {name:10s} best changes {n:6d}  better {res['better']/n:.2f}  by MKT {res['mkt']/n:.2f}  by cancel {res['cancel']/n:.2f}  other {res['other']/n:.2f}"
              f" | queue before MKT depletion median {np.median(qm):.0f} sh, before cancel depletion median {np.median(qc):.0f} sh, last-order cancels {np.mean(np.array(nl_can)==1):.2f}")
