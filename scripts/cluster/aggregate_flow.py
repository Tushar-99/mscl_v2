"""Aggregate the flow-extract summaries of every real symbol-day (Stage 7 increment 1).
Run on n65: .venv/bin/python scripts/cluster/aggregate_flow.py > runs/stage7_inc1/flow_extract_summary.json"""
import glob
import json

KINDS = ["", "add", "cancel", "pcancel", "mkt", "session"]
days, tot = [], {"symbol_days": 0, "clean": 0, "rows": {k: 0 for k in KINDS[1:]}, "orders": 0, "replaces": 0,
                 "hidden_only_groups": 0, "unknown_side_groups": 0, "anomalies": 0, "seconds": 0.0}
for f in sorted(glob.glob("data/flow/real/*/*.flow.json")):
    d = json.load(open(f))
    c = d["counts"]
    tot["symbol_days"] += 1
    tot["clean"] += bool(d["clean"])
    for i, k in enumerate(KINDS[1:], 1):
        tot["rows"][k] += c["rows"][i]
    for k in ("orders", "replaces", "hidden_only_groups", "unknown_side_groups", "anomalies"):
        tot[k] += c[k]
    tot["seconds"] += d["seconds"]
    days.append({"symbol": d["symbol"], "date": d["date"], "clean": d["clean"], "rows": c["rows"][1:5],
                 "replaces": c["replaces"], "hidden_only_groups": c["hidden_only_groups"],
                 "unknown_side_groups": c["unknown_side_groups"], "anomalies": c["anomalies"],
                 "input_sha256": d["input"]["sha256"], "seconds": round(d["seconds"], 2)})
tot["unknown_side_share_of_mkt"] = tot["unknown_side_groups"] / max(tot["rows"]["mkt"], 1)
tot["replace_share_of_adds"] = tot["replaces"] / max(tot["rows"]["add"], 1)
print(json.dumps({"totals": tot, "symbol_days": days}, indent=1))
