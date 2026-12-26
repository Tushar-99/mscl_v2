"""Eligibility of the fresh stocks (runs/rank2/FRESH_STOCKS.md): clean flow tables on all 19 study days.
    python3 scripts/rank/fresh/elig.py   (in the fresh tree)  ->  runs/elig.json, prints failures with the reason"""
import json, os, sys
from pathlib import Path
syms = os.environ["FRESH"].split()
days = [l.split()[1] for l in Path("days.txt").read_text().splitlines() if l.strip()]
out, bad = {}, {}
for s in syms:
    why = []
    for d in days:
        for kind in ("flow", "line"):
            p = Path(f"data/flow/real/{d}/{s}.{kind}.json")
            if not p.exists() or p.stat().st_size == 0:
                why.append(f"{d} {kind} missing"); continue
            try:
                j = json.loads(p.read_text())
            except Exception as e:  # noqa: BLE001
                why.append(f"{d} {kind} unreadable {e!r}"); continue
            if j.get("clean") is not True:
                why.append(f"{d} {kind} not clean (anomalies {j.get('counts', {}).get('anomalies')})")
    out[s] = {"eligible": not why, "reasons": why}
    if why:
        bad[s] = why
Path("runs/elig.json").write_text(json.dumps({"days": days, "stocks": out}, indent=1))
print(f"{sum(v['eligible'] for v in out.values())} of {len(syms)} eligible over {len(days)} days")
for s, w in bad.items():
    print(s, "; ".join(w[:6]), "..." if len(w) > 6 else "")
