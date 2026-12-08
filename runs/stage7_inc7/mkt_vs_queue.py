"""Market orders against the opposite best queue (Stage 7 increment 7 §3): the displayed opposite queue when a market
order arrives (shares), the executed visible quantity, r = executed / queue, and the share clearing the level."""
import sys
import numpy as np
from mscl_v2.bench.tables import load_unit, MKT
W = "/var/tmp/s24124/store/lone"
for S in sys.argv[1].split(","):
    print(S)
    for name in [f"real/{S}"] + [f"{x}_{S}" for x in (sys.argv[2].split(",") if len(sys.argv) > 2 else ["simr"])]:
        u = load_unit(f"{W}/{name}", parts=("flow",)); f = u.flow
        ts = f["ts"].astype(np.int64)
        m = (f["kind"] == MKT) & (f["side"] != 0) & (ts >= u.t0) & (ts < u.t1)
        q = np.where(f["side"][m] > 0, f["qa"][m], f["qb"][m]).astype(float)
        ex = f["vis_qty"][m].astype(float)
        ok = q > 0
        r = ex[ok] / q[ok]
        qq = np.quantile(q[ok], [0.25, 0.5, 0.75]); eq = np.quantile(ex[ok], [0.25, 0.5, 0.75])
        print(f"  {name:10s} MKT {m.sum():5d}  opp queue q25/50/75 {qq[0]:6.0f} {qq[1]:6.0f} {qq[2]:6.0f}  executed {eq[0]:5.0f} {eq[1]:5.0f} {eq[2]:6.0f}"
              f"  r median {np.median(r):.2f}  clears (r ≥ 1) {np.mean(r >= 1):.2f}  queue ≤ 200 sh {np.mean(q[ok] <= 200):.2f}")
