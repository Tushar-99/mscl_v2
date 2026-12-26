"""Merge Part A outputs of the same stock-days (same entries) from several run directories into one (rows pooled).
    python scripts/rank/merge_runs.py OUT DIR1 DIR2 [...]"""
import json
import sys
from pathlib import Path

out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
dirs = [Path(d) for d in sys.argv[2:]]
n = 0
for f in sorted(dirs[0].glob("*.json")):
    d = json.loads(f.read_text())
    ok = True
    for other in dirs[1:]:
        g = other / f.name
        if not g.exists():
            ok = False
            break
        e = json.loads(g.read_text())
        assert e["entries"] == d["entries"], f.name
        d["rows"] += e["rows"]
        d["arms"] += e["arms"]
        d["crashed"] += e["crashed"]
    if ok:
        (out / f.name).write_text(json.dumps(d))
        n += 1
print("merged", n, "stock-days into", out)
