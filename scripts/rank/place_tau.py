"""Development check: does where a new limit order is placed depend on how recently the best price on its side changed,
and how (improved = someone stepped ahead, retreated = the level was cleared)? Real order flow, 09:45-15:45.
Share of adds that join the best (offset 0), improve it (offset < 0) or go behind (offset > 0), by time since the last
same-side best change.        PYTHONPATH=python python scripts/rank/place_tau.py SYM DAY [SYM DAY ...]"""
import sys

import numpy as np

from mscl_v2.bench.tables import ADD, load_unit
from mscl_v2.exp.common import real_stem

BINS = [0, 1e-3, 1e-2, 1e-1, 1, 1e9]
NAMES = ["<1ms", "1-10ms", "10-100ms", "0.1-1s", ">1s"]
a = sys.argv[1:]
for sym, day in zip(a[::2], a[1::2]):
    f = load_unit(real_stem(sym, day), parts=("flow",)).flow
    ts, kind, side, off = (np.asarray(f[k]) for k in ("ts", "kind", "side", "off"))
    bid, ask = np.asarray(f["bid"]), np.asarray(f["ask"])
    res = {(s, typ): np.zeros((len(NAMES), 3)) for s in (1, -1) for typ in ("imp", "ret")}
    last = {1: (None, None), -1: (None, None)}
    pb, pa = bid[0], ask[0]
    for i in range(len(ts)):
        # bid/ask are the quotes before event i; detect changes between consecutive events
        if bid[i] != pb and np.isfinite(bid[i]) and np.isfinite(pb):
            last[1] = (ts[i], "imp" if bid[i] > pb else "ret")
        if ask[i] != pa and np.isfinite(ask[i]) and np.isfinite(pa):
            last[-1] = (ts[i], "imp" if ask[i] < pa else "ret")
        pb, pa = bid[i], ask[i]
        if kind[i] != ADD or not np.isfinite(off[i]):
            continue
        s = int(side[i])
        t0, typ = last.get(s, (None, None))
        if t0 is None:
            continue
        tau = (ts[i] - t0) / 1e9
        b = int(np.searchsorted(BINS, tau, side="right") - 1)
        c = 0 if off[i] == 0 else 1 if off[i] < 0 else 2
        res[(s, typ)][b, c] += 1
    for typ in ("imp", "ret"):
        m = res[(1, typ)] + res[(-1, typ)]
        sh = m / np.maximum(m.sum(1, keepdims=True), 1)
        print(f"{sym} {day} after {typ}: " + "  ".join(f"{n} join {x[0]:.2f} impr {x[1]:.2f} (n {int(k)})" for n, x, k in zip(NAMES, sh, m.sum(1))))
