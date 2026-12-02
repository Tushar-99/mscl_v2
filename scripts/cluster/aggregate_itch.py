"""Summarise the T-D1 runs on n65: ingestion (per raw day) and replay / BRACE comparison / M2 check (per symbol-day).

Usage (n65): python3 scripts/cluster/aggregate_itch.py data/nasdaq/itch > runs/itch_summary.json
Standard library only.
"""
import json
import sys
from collections import defaultdict
from pathlib import Path

root = Path(sys.argv[1])
days, rows = [], []
for d in sorted(p for p in root.iterdir() if p.is_dir()):
    ing = json.loads((d / "ingest.json").read_text()) if (d / "ingest.json").exists() else None
    if ing:
        s = ing["summary"]
        days.append({"date": d.name, "raw": Path(ing["raw"]["path"]).name, "raw_bytes": ing["raw"]["bytes"],
                     "raw_sha256": ing["raw"]["sha256"], "messages": s["messages"], "length_errors": s["length_errors"],
                     "unknown_types": s["unknown_types"], "ts_decreases": s["ts_decreases"],
                     "symbols": len(s["symbols"]), "missing": s["missing_symbols"], "seconds": ing["seconds"]})
    for f in sorted(d.glob("*.integrity.json")):
        j = json.loads(f.read_text())
        i, b = j["integrity"], j.get("brace")
        rows.append({"date": d.name, "symbol": j["symbol"], "messages": i["messages"], "clean": j["clean"],
                     "unknown_ref": sum(i["unknown_ref"].values()), "seed_orders": i["seed_orders"],
                     "anomalies": i["replay_anomalies"], "crossed_pre": i["crossed_pre"],
                     "crossed_regular": i["crossed_regular"], "crossed_post": i["crossed_post"],
                     "exec_off_best": i["exec_off_best"], "fifo_oldest": i["fifo_oldest"],
                     "fifo_not_oldest": i["fifo_not_oldest"], "m2_mismatches": i.get("m2_mismatches"),
                     "lobster_rows": i["lobster_rows"], "trades": j["trades"],
                     "brace_rows": b["brace_rows"] if b else None, "brace_mismatches": b["mismatches"] if b else None,
                     "seconds": j["seconds"]})
tot = defaultdict(int)
for r in rows:
    for k in ("messages", "unknown_ref", "seed_orders", "anomalies", "crossed_pre", "crossed_regular", "crossed_post",
              "exec_off_best", "fifo_oldest", "fifo_not_oldest", "lobster_rows", "trades"):
        tot[k] += r[k]
    tot["m2_mismatches"] += r["m2_mismatches"] or 0
    tot["m2_checked"] += r["m2_mismatches"] is not None
    if r["brace_rows"] is not None:
        tot["brace_symbol_days"] += 1
        tot["brace_rows"] += r["brace_rows"]
        tot["brace_mismatches"] += r["brace_mismatches"]
tot["symbol_days"] = len(rows)
tot["clean_symbol_days"] = sum(r["clean"] for r in rows)
tot["raw_days"] = len(days)
tot["raw_messages"] = sum(d["messages"] for d in days)
fifo = defaultdict(lambda: [0, 0])
for r in rows:
    fifo[r["symbol"]][0] += r["fifo_oldest"]
    fifo[r["symbol"]][1] += r["fifo_not_oldest"]
by_sym = {s: round(a / (a + b), 4) for s, (a, b) in sorted(fifo.items()) if a + b}
print(json.dumps({"totals": tot, "fifo_share_by_symbol": by_sym, "days": days, "symbol_days": rows}, indent=1))
