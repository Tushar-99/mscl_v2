"""Life of new best levels: from an inside-spread ADD that sets a new best at price p until the side's best first
differs from p; ended by 'improved' (a better price) or 'depleted' (the best falls back). Also how many orders
joined it and how often the creator was cancelled while alone."""
import sys
import numpy as np
from mscl_v2.bench.tables import load_unit, ADD, CANCEL, MKT, NS
W = "/var/tmp/s24124/store/lone"
for S in sys.argv[1:]:
    print(S)
    for name in ["real/" + S, "simr_" + S] + [f"simb{b}_" + S for b in (0.03, 0.1, 0.3)] + ["simrb_" + S]:
        u = load_unit(f"{W}/{name}", parts=("flow",)); f = u.flow
        ts = f["ts"].astype(np.int64); k = f["kind"]; off = f["off"]; sd = f["side"]
        res = {"n": 0, "life": [], "improved": 0, "depleted": 0, "joins": []}
        for s, col, better in [(1, "bid", 1), (-1, "ask", -1)]:
            b = f[col].astype(float)  # best before each row
            nb = np.append(b[1:], np.nan)  # best after the row's event
            idx = np.where((k == ADD) & (sd == s) & (off < 0) & (ts >= u.t0) & (ts < u.t1) & (nb == f["price"]))[0]
            ch = np.where(np.diff(b) != 0)[0] + 1  # rows where the best (before) differs from the previous row's
            for i in idx:
                p = f["price"][i]
                j = ch[np.searchsorted(ch, i + 2, side="left"):]
                j = j[0] if len(j) else None
                if j is None:
                    continue
                res["n"] += 1
                res["life"].append((ts[j - 1] - ts[i]) / NS)
                if better * (b[j] - p) > 0:
                    res["improved"] += 1
                else:
                    res["depleted"] += 1
                seg = slice(i + 1, j)
                res["joins"].append(int(((k[seg] == ADD) & (sd[seg] == s) & (f["price"][seg] == p)).sum()))
        L = np.array(res["life"]); J = np.array(res["joins"])
        q = np.quantile(L, [0.25, 0.5, 0.75])
        print(f"  {name:14s} levels {res['n']:5d}  life q25/50/75 {q[0]*1e3:7.1f} {q[1]*1e3:7.1f} {q[2]*1e3:8.1f} ms  "
              f"<1ms {np.mean(L<1e-3):.2f}  >1s {np.mean(L>1):.2f}  improved {res['improved']/res['n']:.2f}  "
              f"joins median {np.median(J):.0f} mean {J.mean():.1f} zero {np.mean(J==0):.2f}")
