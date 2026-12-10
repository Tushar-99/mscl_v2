"""Numbers and the figure of the MSCL v2 status talk that come from the under-fill diagnosis (Stage 8 increment 7).

Reads runs/stage8_inc7/ (underfill_main.json, fill_type.json, noorder.json, attribution.json, m6check/m6check.json)
and writes
  assets/numbers_inc7.tex     LaTeX macros for every increment-7 number on the slides and in the speaker script
  assets/numbers_inc7.json    the same numbers for make_speaker_script.py
  figures/fig_toward.pdf      P(mid moved >= 1 tick away from / toward a join order within 1 s): real replay,
                              simulation with the order, simulation without it (background alone), by era
The EXP-5 numbers of increment 6 stay in make_assets.py.

Run with a Python that has matplotlib (for example /home/s24124/venv/bin/python make_assets_inc7.py).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import figstyle as fs  # shared look of every plot: fonts, panel, colours (figstyle.py)
from figstyle import INK, INK2, MM, REAL as REPLAY, SIM, plt

HERE = Path(__file__).resolve().parent
RUN = HERE.parent / "runs/stage8_inc7"
FIG, ASSETS = HERE / "figures", HERE / "assets"


def d3(x):
    return f"{x:.3f}"


def d2(x):
    return f"{x:.2f}"


def main():
    N = {}
    uf = json.loads((RUN / "underfill_main.json").read_text())
    P = {(x["who"], x["era"], x["h"]): x for x in uf["pooled_small"]}
    for era in ("A", "C"):
        for h, hk in ((1.0, "One"), (10.0, "Ten")):
            r, s = P[("real", era, h)], P[("sim", era, h)]
            dD = r["D"] - s["D"]
            pD = dD * (r["F|D"] + s["F|D"]) / 2 - dD * (r["F|notD"] + s["F|notD"]) / 2
            pF = (r["F|D"] - s["F|D"]) * (r["D"] + s["D"]) / 2
            k = f"uf{era}{hk}"
            N[f"{k}FReal"], N[f"{k}FSim"] = d3(r["F"]), d3(s["F"])
            N[f"{k}DReal"], N[f"{k}DSim"] = d3(r["D"]), d3(s["D"])
            N[f"{k}FDReal"], N[f"{k}FDSim"] = d2(r["F|D"]), d2(s["F|D"])
            N[f"{k}Gap"], N[f"{k}GapD"], N[f"{k}GapFD"] = d3(r["F"] - s["F"]), d3(pD), d3(pF)
            N[f"{k}AwayReal"], N[f"{k}TowReal"] = d3(r["away"]), d3(r["toward"])
            N[f"{k}AwaySim"], N[f"{k}TowSim"] = d3(s["away"]), d3(s["toward"])
            tr, ts = r["toward"] * r["F|toward"], s["toward"] * s["F|toward"]
            N[f"{k}TowFReal"], N[f"{k}TowFSim"] = d3(tr), d3(ts)
            N[f"{k}OthFReal"], N[f"{k}OthFSim"] = d3(r["F"] - tr), d3(s["F"] - ts)
    ft = json.loads((RUN / "fill_type.json").read_text())
    for r in ft["pooled"]:
        if r["h"] == 1.0:
            k = f"uf{r['era']}One"
            N[f"{k}Cross"], N[f"{k}NoCross"] = d3(r["crossing"]), d3(r["F"] - r["crossing"])
            N[f"{k}InPlace"], N[f"{k}Through"] = d3(r["in_place"]), d3(r["through"])

    no_path = Path(sys.argv[1]) if len(sys.argv) > 1 else RUN / "noorder.json"  # another file only for layout tests
    no = json.loads(no_path.read_text()) if no_path.exists() else None
    if no:
        N["ufNoDays"] = no["stock_days"]
        for r in no["pooled_join_small"]:
            if r["h"] in (1.0, 10.0):
                k = f"uf{r['era']}{'One' if r['h'] == 1.0 else 'Ten'}"
                for a, b in (("away_with", "AwayWith"), ("toward_with", "TowWith"), ("away_without", "AwayWithout"),
                             ("toward_without", "TowWithout"), ("away_replay", "AwayRep"),
                             ("toward_replay", "TowRep")):
                    N[f"{k}{b}"] = d3(r[a])

    att_path = RUN / "attribution.json"
    if att_path.exists():
        att = json.loads(att_path.read_text())
        A = {(x["who"], x["era"], x["h"]): x for x in att["pooled_small"]}
        for era in ("A", "C"):
            for h, hk in ((1.0, "One"), (10.0, "Ten")):
                k = f"at{era}{hk}"
                for who, wk in (("real", "Real"), ("sim_main", "Sim"), ("sim_bg", "Bg")):
                    x = A.get((who, era, h))
                    if not x:
                        continue
                    for s, sk in (("xa_share", "Xa"), ("ca_share", "Ca"), ("dep_exec", "DepX"),
                                  ("dep_cancel", "DepC"), ("fill_after_exec", "FaX"), ("fill_after_cancel", "FaC"),
                                  ("sweep", "Sweep"), ("nb", "Nb"), ("impr", "Impr")):
                        if x.get(s) is not None:
                            N[f"{k}{sk}{wk}"] = d2(x[s]) if s in ("nb",) else d3(x[s])

    m6_path = RUN / "m6check/m6check.json"
    if m6_path.exists():
        m6 = json.loads(m6_path.read_text())["decomposition"]
        # P(fill within h) per stock, 1 lot and median ADD pooled (weighted by n), as in m6check.md
        for arm, ak in (("plain", "Plain"), ("m6", "Six")):
            for who, wk in (("real", "Rep"), ("sim", ak)):
                for sym in ("INTC", "AMD"):
                    for h, hk in ((1.0, "One"), (10.0, "Ten")):
                        xs = [x for x in m6[arm]["rows"]
                              if x["who"] == who and x["symbol"] == sym and x["h"] == h and x["q_idx"] < 2]
                        n = sum(x["n"] for x in xs)
                        if n:
                            N[f"msix{sym}{hk}F{wk}"] = d3(sum(x["F"] * x["n"] for x in xs) / n)

    # ---------------------------------------------------------------- figure: toward / away, with and without the order
    if no:
        R = {(r["era"], r["h"]): r for r in no["pooled_join_small"]}
        fig, axs = plt.subplots(1, 2, figsize=(84 * MM, 43 * MM))
        rowsd = (("real queue", "replay", REPLAY),
                 ("simulation,\nwith order", "with", SIM),
                 ("simulation,\nwithout order", "without", SIM))
        for ax, era, title in ((axs[0], "A", "Era A · 2019–21"), (axs[1], "C", "Era C · 2025–26")):
            r = R[(era, 1.0)]
            ys = [2, 1, 0]
            for y, (lab, key, colr) in zip(ys, rowsd):
                aw, tw = r[f"away_{key}"], r[f"toward_{key}"]
                ax.plot([min(aw, tw), max(aw, tw)], [y, y], color=colr, lw=2.6, alpha=0.35, zorder=2)
                ax.plot(aw, y, "o", ms=7, mfc="white", mec=colr, mew=1.8, zorder=3)
                ax.plot(tw, y, "o", ms=7, mfc=colr, mec="white", mew=1.0, zorder=4)
            # the intervention: placing our order lowers the simulated "toward" moves
            t0, t1 = r["toward_without"], r["toward_with"]
            ax.annotate("", xy=(t1, 1.17), xytext=(t0, 0.2),
                        arrowprops=dict(arrowstyle="-|>,head_length=0.32,head_width=0.16", color=INK2, lw=0.8,
                                        shrinkA=3, shrinkB=4, connectionstyle="arc3,rad=-0.35"), zorder=5)
            ax.text(t0 + 0.0115 * (1 if era == "A" else 2), 0.0, f"{100 * (t1 / t0 - 1):+.0f} %".replace("-", "−"),
                    ha="left", va="center", fontsize=6.4, fontfamily=fs.MONO, color=INK)
            ax.set_yticks(ys)
            ax.set_yticklabels([x[0] for x in rowsd] if era == "A" else [], fontsize=6.6, color=INK, linespacing=1.05)
            ax.set_ylim(-0.6, 2.6)
            hi = max(r[f"{s_}_{k}"] for s_ in ("away", "toward") for k in ("replay", "with", "without"))
            step = 0.05 if hi < 0.15 else 0.1
            top = step * (int(hi * 1.08 / step) + 1)  # headroom for the marker
            ax.set_xlim(0, top)
            ax.set_xticks([step * i for i in range(int(round(top / step)) + 1)])
            ax.set_xticklabels([f"{step * i:.2f}".lstrip("0") if i else "0" for i in range(int(round(top / step)) + 1)])
            fs.style(ax, grid="x")
            for t in ax.get_yticklabels():
                t.set_fontfamily("Fira Sans")
            fs.tag(ax, title)
            ax.set_xlabel("P(mid moved) within 1 s")
        fs.legend_row(fig, [fs.dot_key("white", INK2, ms=6.5), fs.dot_key(INK2, "white", ms=6.5, mew=1.0)],
                      ["mid moved away from the order", "toward the order"], x=0.58, y=1.0, columnspacing=1.2)
        fig.subplots_adjust(left=0.19, right=0.965, bottom=0.225, top=0.765, wspace=0.17)
        fig.savefig(FIG / "fig_toward.pdf")
        plt.close(fig)

    tex = ["% Under-fill diagnosis numbers (Stage 8 increment 7). Generated by make_assets_inc7.py from "
           "runs/stage8_inc7/; do not edit."]
    for k, v in N.items():
        tex.append(f"\\newcommand{{\\{k}}}{{{v}}}")
    (ASSETS / "numbers_inc7.tex").write_text("\n".join(tex) + "\n")
    (ASSETS / "numbers_inc7.json").write_text(json.dumps(N, indent=1) + "\n")
    print(f"{len(N)} numbers; figure {'written' if no else 'skipped (no noorder.json yet)'}")


if __name__ == "__main__":
    main()
