"""T-M1 spot check: share of ADD prices off the $0.01 grid (and off the $0.005 grid) per symbol-day, all 20 days.
Run on n65 (flow tables there): .venv/bin/python scripts/cluster/tick_check.py > runs/stage7_inc1/tick_check.txt"""
import os
import sys

import numpy as np
import pyarrow.ipc as ipc

days = [l.split()[1] for l in open("scripts/cluster/itch_days.txt")]
syms = sorted({f.split(".")[0] for d in days for f in os.listdir(f"data/flow/real/{d}") if f.endswith(".flow.json")})
print("date", *syms)
for d in days:
    out = []
    for s in syms:
        p = f"data/flow/real/{d}/{s}.flow.arrow"
        if not os.path.exists(p):
            out.append("-")
            continue
        with ipc.open_file(p) as f:
            t = f.read_all().select(["kind", "price"])
        k, px = t.column("kind").to_numpy(), t.column("price").to_numpy()
        a = px[k == 1]
        off1, off05 = np.mean(a % 100 != 0), np.mean(a % 50 != 0)
        out.append(f"{off1:.4f}/{off05:.4f}")
    print(d, *out, flush=True)
