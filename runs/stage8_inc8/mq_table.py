"""EV-26 table: per stock-era (half day excluded), by bin of the queue hit, the market-order hit rate per second, the
share of hits that clear the level and the median r = visible executed / queue (from mq_diag.py per-stem sums).
Usage: mq_table.py MQ.json [OUT.md]"""
import json
import sys

import numpy as np

sys.path.insert(0, "python")
from mscl_v2.exp.common import ERAS, HALF_DAYS  # noqa: E402

LAB = ["< 100", "100–200", "200–500", "500–1k", "1–2k", "2–5k", "≥ 5k"]
RB = np.linspace(0, 1, 21)
d = json.load(open(sys.argv[1]))
L = ["| Stock-era | Quantity | " + " | ".join(LAB) + " |", "|---|---|" + "---|" * len(LAB)]
for sym in ("AMD", "MSFT", "INTC", "NVDA"):
    for era in ("A", "C"):
        st = [v for k, v in d.items() if k.endswith("/" + sym) and k.split("/")[-2] in ERAS[era]
              and k.split("/")[-2] not in HALF_DAYS]
        if not st:
            continue
        T = sum(np.array(v["T"]).sum(1) for v in st)
        H = sum(np.array(v["H"]).sum(1) for v in st)
        C = sum(np.array(v["clear"]) for v in st)
        rp = sum(np.array(v["rpart"]) for v in st)
        # median r over all hits: clears count as r = 1
        med = []
        for b in range(len(LAB)):
            n = H[b]
            cum = np.cumsum(rp[b])
            k = np.searchsorted(cum, n / 2)
            med.append(1.0 if k >= len(cum) else RB[k + 1])
        L.append(f"| {sym} {era} ({len(st)} d) | hits / s | " + " | ".join(f"{h / max(t, 1e-9):.2f}" for h, t in zip(H, T)) + " |")
        L.append("| | clear share | " + " | ".join(f"{c / max(h, 1):.2f}" for c, h in zip(C, H)) + " |")
        L.append("| | median r (≤) | " + " | ".join(f"{m:.2f}" for m in med) + " |")
        L.append("| | share of time | " + " | ".join(f"{t / T.sum():.3f}" for t in T) + " |")
out = "\n".join(L) + "\n"
print(out)
if len(sys.argv) > 2:
    open(sys.argv[2], "w").write(out)
