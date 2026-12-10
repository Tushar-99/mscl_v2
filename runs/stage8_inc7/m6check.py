"""Stage 8 increment 7, mechanism check: join-order fills on INTC and AMD, 30 Dec 2019, background alone, the plain
in-sample refit (Stage 7 increment 8) vs the M6 hit-queue refit (increment 9), against the replay of the same entries.

    PYTHONPATH=python python runs/stage8_inc7/m6check.py runs/stage8_inc7/m6check OUT.json OUT.md
"""
import json
import sys
from pathlib import Path

from mscl_v2.exp import attribution, underfill

raw, out, md = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
dec = {arm: underfill.analyse(raw, arm) for arm in ("plain", "m6")}
att = attribution.analyse(raw, ("plain", "m6"))
json.dump({"decomposition": dec, "attribution": att}, open(out, "w"), indent=1)


def f(x):
    return "–" if x is None or x != x else f"{x:.3f}"


def dec_row(arm, who, sym, h):
    rs = [r for r in dec[arm]["rows"] if r["who"] == who and r["symbol"] == sym and r["h"] == h and r["q_idx"] < 2]
    out = {}
    for k in ("F", "D", "F|D", "away", "toward"):
        # F|D is a ratio within D: weight it by the used-up count
        w = [r["n"] * (r["D"] if k == "F|D" else 1.0) for r in rs]
        num = sum(wi * r[k] for wi, r in zip(w, rs) if r[k] == r[k])
        out[k] = num / sum(w) if sum(w) > 0 else None
    return out


L = ["# Mechanism check: plain vs M6 background (INTC and AMD, 30 Dec 2019; join orders, 1 lot and median ADD)", "",
     "Both backgrounds are in-sample refits on this day by the same procedure (Stage 7 increments 8 and 9); "
     "no agents. Replay = exact rule on the same entries.", "",
     "| Stock | h (s) | Source | P(F) | P(D) | P(F given D) | P(away) | P(toward) |", "|---|---|---|---|---|---|---|---|"]
for sym in ("INTC", "AMD"):
    for h in (0.1, 1.0, 10.0, 60.0):
        for name, arm, who in (("replay", "plain", "real"), ("plain", "plain", "sim"), ("M6", "m6", "sim")):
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
        for name, who in (("replay", "real"), ("plain", "sim_plain"), ("M6", "sim_m6")):
            r = by.get((who, sym, h))
            if r:
                L.append(f"| {sym} | {h:g} | {name} | " + " | ".join(f(r.get(k)) for k in keys) + " |")
md.write_text("\n".join(L) + "\n")
print("\n".join(L))
