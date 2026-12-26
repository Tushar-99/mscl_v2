"""Development check, real vs simulated: share of new limit orders that join / improve / go behind the best, by time
since the last same-side best change and its type (improvement or retreat). Simulates the day (09:45-15:45, no
agents, leave-one-day-out fit) with each model tag and runs the same count on the simulated order flow.
    PYTHONPATH=python FLOWSIM=bin/flow-sim python scripts/rank/place_tau_sim.py OUT.json TAG[,TAG] SYM DAY [SYM DAY ...]"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

from mscl_v2.bench.tables import ADD, load_unit
from mscl_v2.exp.common import DATA, real_stem
from mscl_v2.exp.m1_screen import params_path

BINS = [0, 1e-3, 1e-2, 1e-1, 1, 1e9]
NAMES = ["<1ms", "1-10ms", "10-100ms", "0.1-1s", ">1s"]


def count(f, t0=None, t1=None):
    ts, kind, side, off = (np.asarray(f[k]) for k in ("ts", "kind", "side", "off"))
    bid, ask = np.asarray(f["bid"], float), np.asarray(f["ask"], float)
    res = {typ: np.zeros((len(NAMES), 3)) for typ in ("imp", "ret")}
    last = {1: None, -1: None}
    pb, pa = bid[0], ask[0]
    for i in range(len(ts)):
        if bid[i] != pb and np.isfinite(bid[i]) and np.isfinite(pb):
            last[1] = (ts[i], "imp" if bid[i] > pb else "ret")
        if ask[i] != pa and np.isfinite(ask[i]) and np.isfinite(pa):
            last[-1] = (ts[i], "imp" if ask[i] < pa else "ret")
        pb, pa = bid[i], ask[i]
        if kind[i] != ADD or not np.isfinite(off[i]) or (t0 is not None and not (t0 <= ts[i] < t1)):
            continue
        lt = last.get(int(side[i]))
        if lt is None:
            continue
        b = int(np.searchsorted(BINS, (ts[i] - lt[0]) / 1e9, side="right") - 1)
        res[lt[1]][b, 0 if off[i] == 0 else 1 if off[i] < 0 else 2] += 1
    return {k: v.tolist() for k, v in res.items()}


def main():
    out, tags, a = sys.argv[1], sys.argv[2].split(","), sys.argv[3:]
    fs = os.environ.get("FLOWSIM", "bin/flow-sim")
    res = {}
    for sym, day in zip(a[::2], a[1::2]):
        u = load_unit(real_stem(sym, day), parts=("flow",))
        res[f"{sym} {day} real"] = count(u.flow, u.t0, u.t1)
        for tag in tags:
            with tempfile.TemporaryDirectory(dir="/var/tmp/s24124") as tmp:
                stem = Path(tmp) / "run"
                cmd = [fs, str(DATA / "nasdaq/itch" / day), sym, "--model", tag[:2], "--params",
                       str(params_path(tag, sym, day)), "--from", "09:45", "--to", "15:45", "--seed", "1", "--out", str(stem)]
                subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
                v = load_unit(stem, parts=("flow",))
                res[f"{sym} {day} {tag}"] = count(v.flow, v.t0, v.t1)
        Path(out).write_text(json.dumps(res))
    for k, r in res.items():
        for typ in ("imp", "ret"):
            m = np.asarray(r[typ])
            sh = m / np.maximum(m.sum(1, keepdims=True), 1)
            print(f"{k:32s} {typ}: " + "  ".join(f"{n} j{x[0]:.2f} i{x[1]:.2f} ({int(c)})" for n, x, c in zip(NAMES, sh, m.sum(1))))


main()
