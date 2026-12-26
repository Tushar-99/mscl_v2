"""Development diagnostic (third ranking study): where does the resting-order bias come from? Per arm and tactic:
share of the order filled passively, cost when fully filled passively, cost otherwise, on the second study's rows
(development data now). Post hoc, development only.
    python scripts/rank/hyb/dev_fills.py PLACE_DIR TFX_DIR OUT.json [N_FILES]"""
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

place, tfx, out = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
n = int(sys.argv[4]) if len(sys.argv) > 4 else 10 ** 9
ARMS = {"real": "real", "ours_ja_hf": "ours", "hqr_hf": "hqr", "qr_hf": "qr", "tfx": "tfx"}
acc = defaultdict(lambda: defaultdict(list))
files = sorted(place.glob("*.json"))
rng = np.random.default_rng(0)
files = [files[i] for i in sorted(rng.choice(len(files), min(n, len(files)), replace=False))]
for f in files:
    rows = json.loads(f.read_text())["rows"] + json.loads((tfx / f.name).read_text())["rows"]
    for r in rows:
        a = ARMS.get(r["arm"])
        if a is None or r["is"] is None or r["tac"] == "cross":
            continue
        k = (a, r["tac"])
        mk = r["maker"] if r["maker"] is not None else 0.0
        full = mk >= 0.999 and (r["completion"] or 0) >= 0.999
        acc[k]["maker"].append(mk)
        acc[k]["is_full" if full else "is_other"].append(r["is"])
        acc[k]["full"].append(float(full))
        if r["t_fill"] is not None and full:
            acc[k]["t_fill"].append(r["t_fill"])
res = {}
for (a, t), d in sorted(acc.items()):
    res.setdefault(t, {})[a] = {"passive_share": float(np.mean(d["maker"])), "full_passive": float(np.mean(d["full"])),
                                "is_full": float(np.mean(d["is_full"])) if d["is_full"] else None,
                                "is_other": float(np.mean(d["is_other"])) if d["is_other"] else None,
                                "t_fill_med": float(np.median(d["t_fill"])) if d["t_fill"] else None, "n": len(d["full"])}
Path(out).write_text(json.dumps({"files": len(files), "by_tactic": res}, indent=1))
for t, v in res.items():
    print(t, "  ".join(f"{a}: full {x['full_passive']:.2f} isF {x['is_full'] if x['is_full'] is None else round(x['is_full'], 2)} isO {x['is_other'] if x['is_other'] is None else round(x['is_other'], 2)}" for a, x in v.items()))
