"""Price paths after the entry times (diag race `mids`): RMS mid move at each lag, the variance ratio, and the
continuation after the first move of the mid, per arm and tick class. Development stocks only.
    python scripts/rank/diag_path_sum.py DIR"""
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

L = [1, 2, 5, 10, 20, 30, 60]
acc = defaultdict(lambda: defaultdict(list))
for f in sorted(Path(sys.argv[1]).glob("*.json")):
    d = json.loads(f.read_text())
    for r in d["rows"]:
        if "mids" not in r or r.get("half0") is None:
            continue
        m = np.array(r["mids"], float)
        if not np.isfinite(m).all():
            continue
        dm = np.diff(m)
        nz = np.nonzero(m != 0)[0]
        cont = {}
        if len(nz):
            k = nz[0]
            s0 = np.sign(m[k])
            cont = {l: s0 * m[min(k + l, 60)] for l in (0, 5, 10, 30)}
            cont["first_t"] = k
            cont["first_size"] = abs(m[k])
        for grp in ("all",):
            a = acc[(r["arm"], grp)]
            a["m"].append(m)
            if cont:
                a["c"].append([cont[0], cont[5], cont[10], cont[30]])
arms = ["real", "ours", "hqr", "qr", "pois", "ours_f", "ours_r", "ours_bh", "ours_frbh", "ours_s", "ours_sr"]
print("RMS mid move (bp) at lag (s):", L)
for arm in arms:
    a = acc.get((arm, "all"))
    if not a:
        continue
    M = np.array(a["m"])
    rms = [np.sqrt(np.mean(M[:, l] ** 2)) for l in L]
    vr = np.mean(M[:, 60] ** 2) / (12 * np.mean(np.diff(M[:, ::5], axis=1) ** 2))
    vr1 = np.mean(M[:, 60] ** 2) / (60 * np.mean(np.diff(M, axis=1) ** 2))
    C = np.array(a["c"])
    print(f"{arm:5s} n {len(M):6d} rms " + " ".join(f"{x:5.2f}" for x in rms) + f" | VR(5s) {vr:4.2f} VR(1s) {vr1:4.2f}"
          f" | after 1st move: size {C[:, 0].mean():4.2f} +5s {C[:, 1].mean():4.2f} +10s {C[:, 2].mean():4.2f} +30s {C[:, 3].mean():4.2f}")
