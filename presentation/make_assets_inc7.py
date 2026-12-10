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

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import font_manager as fm  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402

HERE = Path(__file__).resolve().parent
RUN = HERE.parent / "runs/stage8_inc7"
FIG, ASSETS = HERE / "figures", HERE / "assets"

FONTS = Path("/home/s24124/fin_cer/final_presentation/fonts")
for f in ("FiraSans-Regular.otf", "FiraSans-Medium.otf", "FiraSans-SemiBold.otf", "FiraSans-Book.otf"):
    if (FONTS / f).exists():
        fm.fontManager.addfont(str(FONTS / f))
INK, INK2, GRID, AXIS = "#1E2329", "#5E6875", "#E3E7EC", "#B8C0C9"
REPLAY, SIM = "#257DE0", "#F47230"  # the deck's real / simulation colours (validated in make_assets.py)
plt.rcParams.update({"font.family": "Fira Sans", "font.size": 8.5, "pdf.fonttype": 42, "axes.unicode_minus": True,
                     "axes.edgecolor": AXIS, "axes.labelcolor": INK2, "xtick.color": INK2, "ytick.color": INK,
                     "axes.linewidth": 0.7, "xtick.major.width": 0.7, "ytick.major.width": 0,
                     "xtick.major.size": 3, "ytick.major.size": 0, "axes.labelsize": 8.5, "xtick.labelsize": 8,
                     "ytick.labelsize": 8})
MM = 1 / 25.4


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
        fig, axs = plt.subplots(1, 2, figsize=(118 * MM, 49 * MM))
        rowsd = (("real replay", "replay", REPLAY),
                 ("simulation,\nwith the order", "with", SIM),
                 ("simulation,\nwithout the order", "without", SIM))
        for ax, era, title in ((axs[0], "A", "Era A (2019–2021)"), (axs[1], "C", "Era C (2025–2026)")):
            r = R[(era, 1.0)]
            ys = [2, 1, 0]
            for y, (lab, key, colr) in zip(ys, rowsd):
                aw, tw = r[f"away_{key}"], r[f"toward_{key}"]
                ax.plot([min(aw, tw), max(aw, tw)], [y, y], color=colr, lw=2, alpha=0.45, solid_capstyle="round",
                        zorder=2)
                ax.plot(aw, y, "o", ms=7, mfc="white", mec=colr, mew=1.8, zorder=3)
                ax.plot(tw, y, "o", ms=7, mfc=colr, mec="white", mew=1.0, zorder=4)
            ax.set_yticks(ys)
            ax.set_yticklabels([x[0] for x in rowsd] if era == "A" else [])
            ax.set_ylim(-0.6, 2.6)
            hi = max(r[f"{s}_{k}"] for s in ("away", "toward") for k in ("replay", "with", "without"))
            step = 0.05 if hi < 0.25 else 0.1
            top = step * (int(hi * 1.08 / step) + 1)  # headroom for the marker
            ax.set_xlim(0, top)
            ax.set_xticks([step * i for i in range(int(round(top / step)) + 1)])
            ax.set_xticklabels([f"{step * i:.2f}".rstrip("0").rstrip(".") if i else "0"
                                for i in range(int(round(top / step)) + 1)])
            ax.grid(axis="x", color=GRID, lw=0.6)
            ax.set_axisbelow(True)
            for sp in ("top", "right", "left"):
                ax.spines[sp].set_visible(False)
            ax.set_title(title, loc="left", fontsize=8.5, color=INK, fontweight="medium", pad=4)
            ax.set_xlabel("probability within 1 s")
        handles = [Line2D([], [], ls="", marker="o", ms=7, mfc="white", mec=INK2, mew=1.8),
                   Line2D([], [], ls="", marker="o", ms=7, mfc=INK2, mec="white", mew=1.0)]
        fig.legend(handles, ["mid moved away from the order", "mid moved toward the order"], loc="upper center",
                   ncol=2, frameon=False, fontsize=7.5, columnspacing=1.8, handletextpad=0.4,
                   bbox_to_anchor=(0.6, 1.01))
        fig.subplots_adjust(left=0.205, right=0.975, bottom=0.255, top=0.77, wspace=0.14)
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
