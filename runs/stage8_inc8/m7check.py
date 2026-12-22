"""Stage 8 increment 8, mechanism check of M7 on EXP-5 entries (INTC and AMD, 30 Dec 2019, held-out day of the
leave-one-day-out parameters; background alone; 8 seeds per entry): m3qdrx (the Stage 7 background) vs m3qdrxt (+ M7
market-order sizes by the queue hit) vs m3qdrx7 (+ M7 sizes and the M6 rate, refitted jointly), against the replay of
the same entries (exact rule). Same tables as the M6 check of increment 7 (`runs/stage8_inc7/m6check.py`).

    PYTHONPATH=python python runs/stage8_inc8/m7check.py RAW_DIR OUT.json OUT.md
"""
import json
import sys
from pathlib import Path

from mscl_v2.exp import attribution, underfill

ARMS = (("m3qdrx", "Stage 7 bg"), ("m3qdrxt", "M7 sizes"), ("m3qdrx7", "M7 sizes + rate"))
raw, out, md = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
dec = {arm: underfill.analyse(raw, arm) for arm, _ in ARMS}
att = attribution.analyse(raw, tuple(a for a, _ in ARMS))
json.dump({"decomposition": dec, "attribution": att}, open(out, "w"), indent=1)


def f(x):
    return "–" if x is None or x != x else f"{x:.3f}"


def dec_row(arm, who, sym, h):
    rs = [r for r in dec[arm]["rows"] if r["who"] == who and r["symbol"] == sym and r["h"] == h and r["q_idx"] < 2]
    o = {}
    for k in ("F", "D", "F|D", "away", "toward"):
        w = [r["n"] * (r["D"] if k == "F|D" else 1.0) for r in rs]
        num = sum(wi * r[k] for wi, r in zip(w, rs) if r[k] == r[k])
        o[k] = num / sum(w) if sum(w) > 0 else None
    return o


L = ["# Mechanism check: M7 market-order sizes (INTC and AMD, 30 Dec 2019; join orders, 1 lot and median ADD)", "",
     "Background alone, leave-one-day-out parameters (the day is held out); 8 seeds per entry. Replay = exact rule on "
     "the same entries.", "",
     "| Stock | h (s) | Source | P(F) | P(D) | P(F given D) | P(away) | P(toward) |", "|---|---|---|---|---|---|---|---|"]
for sym in ("INTC", "AMD"):
    for h in (0.1, 1.0, 10.0, 60.0):
        rows = [("replay", ARMS[0][0], "real")] + [(name, arm, "sim") for arm, name in ARMS]
        for name, arm, who in rows:
            r = dec_row(arm, who, sym, h)
            if r["F"] is None:
                continue
            L.append(f"| {sym} | {h:g} | {name} | " + " | ".join(f(r[k]) for k in ("F", "D", "F|D", "away", "toward"))
                     + " |")
keys = ("xa_share", "ca_share", "nb", "dep_exec", "dep_cancel", "fill_after_cancel", "impr", "fill")
L += ["", "| Stock | h (s) | Source | " + " | ".join(keys) + " |", "|---|---|---|" + "---|" * len(keys)]
by = {(r["who"], r["symbol"], r["h"]): r for r in att["rows"] if r["small"]}
for sym in ("INTC", "AMD"):
    for h in (1.0, 10.0):
        for name, who in [("replay", "real")] + [(n, "sim_" + a) for a, n in ARMS]:
            r = by.get((who, sym, h))
            if r:
                L.append(f"| {sym} | {h:g} | {name} | " + " | ".join(f(r.get(k)) for k in keys) + " |")
md.write_text("\n".join(L) + "\n")
print("\n".join(L))
