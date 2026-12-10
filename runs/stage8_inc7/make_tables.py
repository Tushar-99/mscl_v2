"""Stage 8 increment 7: every table of the report (decomposition, attribution, replay fill types, order presence, no-order
control, start queue, M6 check), from the JSON outputs in this directory.

    python runs/stage8_inc7/make_tables.py > runs/stage8_inc7/tables.md

Gap split of P(F) = P(D)·P(F|D) + P(¬D)·P(F|¬D) between replay (r) and simulation (s), symmetric (Shapley):
  D part   = (D_r − D_s)·(F|D_r + F|D_s)/2 − (D_r − D_s)·(F|¬D_r + F|¬D_s)/2
  F|D part = (F|D_r − F|D_s)·(D_r + D_s)/2
  rest     = (F|¬D_r − F|¬D_s)·((1 − D_r) + (1 − D_s))/2
The three parts add up to P(F)_r − P(F)_s exactly.
"""
import json
from pathlib import Path

H = Path(__file__).resolve().parent


def f(x, d=3):
    return "–" if x is None or x != x else f"{x:.{d}f}"


def split(r, s):
    dD = r["D"] - s["D"]
    pD = dD * (r["F|D"] + s["F|D"]) / 2 - dD * (r["F|notD"] + s["F|notD"]) / 2
    pF = (r["F|D"] - s["F|D"]) * (r["D"] + s["D"]) / 2
    rest = (r["F|notD"] - s["F|notD"]) * ((1 - r["D"]) + (1 - s["D"])) / 2
    return pD, pF, rest


out = []
for arm, name in (("main", "selected configuration"), ("bg", "background alone")):
    u = json.loads((H / f"underfill_{arm}.json").read_text())
    P = {(x["who"], x["era"], x["h"]): x for x in u["pooled_small"]}
    out += [f"### Decomposition, {name} ({u['stock_days']} stock-days; join orders, 1 lot and median ADD)", "",
            "| Era | h (s) | P(F) replay / sim | P(D) replay / sim | P(F given D) replay / sim | Gap | from D | from F given D "
            "| P(away) replay / sim | P(toward) replay / sim | P(toward and F) replay / sim |",
            "|---|---|---|---|---|---|---|---|---|---|---|"]
    for era in ("A", "C"):
        for h in (0.1, 1.0, 10.0, 60.0):
            r, s = P[("real", era, h)], P[("sim", era, h)]
            pD, pF, rest = split(r, s)
            tf = lambda x: x["toward"] * x["F|toward"]  # noqa: E731
            out.append(f"| {era} | {h:g} | {f(r['F'])} / {f(s['F'])} | {f(r['D'])} / {f(s['D'])} | "
                       f"{f(r['F|D'])} / {f(s['F|D'])} | {f(r['F'] - s['F'])} | {f(pD)} | {f(pF)} | "
                       f"{f(r['away'])} / {f(s['away'])} | {f(r['toward'])} / {f(s['toward'])} | "
                       f"{f(tf(r))} / {f(tf(s))} |")
    out.append("")
    # per stock-era at 1 s: away vs toward
    rows = {(x["who"], x["symbol"], x["era"], x["q_idx"], x["h"]): x for x in u["rows"]}
    out += [f"#### Price movement after arrival by stock-era, {name}, h = 1 s (1 lot and median ADD)", "",
            "| Stock-era | P(away) replay | P(toward) replay | P(away) sim | P(toward) sim |", "|---|---|---|---|---|"]
    for era in ("A", "C"):
        for sym in ("AMD", "INTC", "MSFT", "NVDA"):
            v = []
            for who in ("real", "sim"):
                rs = [rows[(who, sym, era, q, 1.0)] for q in (0, 1) if (who, sym, era, q, 1.0) in rows]
                n = sum(x["n"] for x in rs)
                v += [sum(x[k] * x["n"] for x in rs) / n for k in ("away", "toward")]
            out.append(f"| {sym} {era} | " + " | ".join(f(x) for x in v) + " |")
    out.append("")

att = H / "attribution.json"
if att.exists():
    a = json.loads(att.read_text())
    P = {(x["who"], x["era"], x["h"]): x for x in a["pooled_small"]}
    keys = [("xa_share", "removed by trades"), ("ca_share", "removed by cancels"), ("xl_rel", "traded at price / queue"),
            ("nb", "trade batches"), ("dep_exec", "used up by a trade"), ("dep_cancel", "used up by a cancel"),
            ("fill_after_exec", "fill after trade"), ("fill_after_cancel", "fill after cancel"),
            ("sweep", "ending trade ≥ 1.5 × queue"), ("impr", "better price on own side"), ("fill", "fill")]
    out += [f"### Attribution ({a['arms']['main']['stock_days']} + {a['arms']['bg']['stock_days']} stock-days; "
            "join orders, 1 lot and median ADD; replay / selected / background alone)", "",
            "| Era | h (s) | " + " | ".join(k[1] for k in keys) + " |", "|---|---|" + "---|" * len(keys)]
    for era in ("A", "C"):
        for h in (0.1, 1.0, 10.0, 60.0):
            rs = [P.get((w, era, h)) for w in ("real", "sim_main", "sim_bg")]
            if all(rs):
                out.append(f"| {era} | {h:g} | " + " | ".join(
                    " / ".join(f(x.get(k), 2 if k in ("nb", "xl_rel") else 3) for x in rs) for k, _ in keys) + " |")
    out.append("")

ft = H / "fill_type.json"
if ft.exists():
    t = json.loads(ft.read_text())
    out += ["### How the exact-rule replay fills a join order (1 lot and median ADD; share of all entries)", "",
            "| Era | h (s) | P(F) | trade at the price | trade at a worse price | crossing order (upper bound of the "
            "invisible-order artifact) | P(F) without crossing |", "|---|---|---|---|---|---|---|"]
    for r in t["pooled"]:
        out.append(f"| {r['era']} | {r['h']:g} | {f(r['F'])} | {f(r['in_place'])} | {f(r['through'])} | "
                   f"{f(r['crossing'])} | {f(r['F'] - r['crossing'])} |")
    out.append("")

pr = H / "presence.json"
if pr.exists():
    p = json.loads(pr.read_text())
    out += ["### Price moves by placement and order size (h = 1 s; away / toward)", "",
            "| Era | Placement | Q | replay | selected configuration | background alone |", "|---|---|---|---|---|---|"]
    for era in ("A", "C"):
        for pl in ("join", "behind", "inside"):
            for q, qn in enumerate(("1 lot", "median ADD", "5 × median ADD")):
                xs = [p.get(f"{w}|{era}|{pl}|{q}|1") for w in ("real", "sim_main", "sim_bg")]
                if all(xs):
                    out.append(f"| {era} | {pl} | {qn} | " + " | ".join(
                        f"{f(x['away'])} / {f(x['toward'])}" for x in xs) + " |")
    out.append("")

no = H / "noorder.json"
if no.exists():
    n = json.loads(no.read_text())
    out += [f"### No-order control ({n['stock_days']} stock-days, background alone; join orders, 1 lot and median ADD;"
            " away / toward)", "",
            "| Era | h (s) | replay | simulation with the order | simulation without it |", "|---|---|---|---|---|"]
    for r in n["pooled_join_small"]:
        out.append(f"| {r['era']} | {r['h']:g} | {f(r['away_replay'])} / {f(r['toward_replay'])} | "
                   f"{f(r['away_with'])} / {f(r['toward_with'])} | {f(r['away_without'])} / {f(r['toward_without'])} |")
    out += ["", "| Stock-era (h = 1 s) | replay | with the order | without it |", "|---|---|---|---|"]
    for r in n["by_stock"]:
        if r["h"] == 1.0:
            out.append(f"| {r['symbol']} {r['era']} | {f(r['away_replay'])} / {f(r['toward_replay'])} | "
                       f"{f(r['away_with'])} / {f(r['toward_with'])} | {f(r['away_without'])} / "
                       f"{f(r['toward_without'])} |")
    out.append("")

sq = H / "start_queue.json"
if sq.exists():
    q = json.loads(sq.read_text())
    lat = {0: "0", 1: "50 µs", 2: "1 ms", -1: "all"}
    out += ["### Queue ahead at arrival, simulation vs replay (join orders, 1 lot and median ADD)", "",
            "| Arm | Era | Latency | same | longer in sim | shorter in sim | mean real | mean sim | P(F ≤ 1 s) real / sim, "
            "all runs | same queue only | P(F ≤ 10 s), same queue only |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    for arm, name in (("main", "selected"), ("bg", "background alone")):
        for r in q[arm]["rows"]:
            out.append(f"| {name} | {r['era']} | {lat[r['lat_idx']]} | {f(r['same'])} | {f(r['longer'])} | "
                       f"{f(r['shorter'])} | {r['mean_real']:.0f} | {r['mean_sim']:.0f} | "
                       f"{f(r['F_real_all_1'])} / {f(r['F_sim_all_1'])} | {f(r['F_real_same_1'])} / "
                       f"{f(r['F_sim_same_1'])} | {f(r['F_real_same_10'])} / {f(r['F_sim_same_10'])} |")
    out.append("")

m6 = H / "m6check" / "m6check.md"
if m6.exists():
    out += ["### Mechanism check: plain vs M6 background (from `m6check/m6check.md`)", "",
            m6.read_text().split("\n", 2)[2].strip(), ""]
print("\n".join(out))
