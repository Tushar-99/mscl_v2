"""Figures for the ranking study (Part A), from the output of `python -m mscl_v2.rank.analyze ... --part A`.
    python scripts/rank/figures.py ANALYSIS.json OUT_PREFIX [TITLE_NOTE]
Writes OUT_PREFIX_metrics.{png,pdf} (rank agreement, pairwise error, regret by simulator, 95 % CI over stocks) and
OUT_PREFIX_tactics.{png,pdf} (each arm's tactic costs centred on its own mean, so only the trade-offs show)."""
import json
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ARMS = ["ours", "hqr", "qr", "pois"]
NAME = {"ours": "Ours", "hqr": "Hawkes queue-reactive", "qr": "Queue-reactive", "pois": "Poisson", "real": "Real replay"}
COL = {"ours": "#257de0", "hqr": "#f47230", "qr": "#00b894", "pois": "#f2a600", "real": "#191919"}
INK, INK2, GRID = "#191919", "#666666", "#e4e4e4"
TACT = {"cross": "cross", "join_10": "join 10 s", "join_30": "join 30 s", "join_120": "join 2 min",
        "static_30": "static 30 s", "static_120": "static 2 min", "behind_30": "behind 30 s",
        "behind_120": "behind 2 min", "improve_30": "improve 30 s", "imb_30": "imbalance 30 s"}

plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 9, "axes.edgecolor": INK2, "axes.linewidth": 0.6,
                     "xtick.color": INK2, "ytick.color": INK2, "axes.labelcolor": INK, "text.color": INK,
                     "xtick.major.width": 0.6, "ytick.major.width": 0.6, "savefig.dpi": 220})


def _clean(ax, grid_axis="x"):
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.grid(axis=grid_axis, color=GRID, linewidth=0.5)
    ax.set_axisbelow(True)


def metrics(res, out, note):
    S = res["summary"]
    panels = [("rho", "Rank agreement ρ\n(higher better)", 0.0, "none"),
              ("pde", "Error in cost gaps\n(bp, lower better)", None, None),
              ("regret", "Regret of tactic picked\n(0 real best, 1 random)", 0.5, "P4 bound")]
    fig, axes = plt.subplots(1, 3, figsize=(7.6, 2.8), sharey=True)
    ys = list(range(len(ARMS)))[::-1]
    for ax, (key, title, ref, reflab) in zip(axes, panels):
        for y, a in zip(ys, ARMS):
            v = S[key][a]
            ax.plot([v["lo"], v["hi"]], [y, y], color=COL[a], linewidth=2, solid_capstyle="round")
            ax.plot(v["mean"], y, "o", ms=7, color=COL[a], markeredgecolor="white", markeredgewidth=1.2, zorder=3)
            ax.annotate(f"{v['mean']:.2f}", (v["mean"], y), xytext=(0, 8), textcoords="offset points",
                        ha="center", va="bottom", fontsize=8, color=INK)
        if ref is not None:
            ax.axvline(ref, color=INK2, linewidth=0.8, linestyle=(0, (3, 3)))
            ax.annotate(reflab, (ref, -0.65), xytext=(3, 0), textcoords="offset points", fontsize=7.5, color=INK2,
                        va="center")
        ax.set_title(title, fontsize=9, loc="left", color=INK)
        ax.set_ylim(-0.9, len(ARMS) - 0.4)
        _clean(ax)
        ax.tick_params(axis="y", length=0)
    axes[0].set_yticks(ys)
    axes[0].set_yticklabels([NAME[a] for a in ARMS])
    fig.text(0.01, 0.01, f"Dots: mean over stocks; lines: 95 % bootstrap interval over stocks. {note}",
             fontsize=7.5, color=INK2)
    fig.tight_layout(rect=(0, 0.05, 1, 1))
    for ext in ("png", "pdf"):
        fig.savefig(f"{out}_metrics.{ext}", bbox_inches="tight")
    plt.close(fig)


def tactics(res, out, note):
    B, T = res["bias"], res["strategies"]
    lvl = {"real": [B["real_level"][s]["mean"] for s in T]}
    for a in ARMS:
        lvl[a] = [B["real_level"][s]["mean"] + B[a][s]["mean"] for s in T]
    cen = {a: [x - sum(v) / len(v) for x in v] for a, v in lvl.items()}
    fig, ax = plt.subplots(figsize=(7.6, 3.3))
    off = {"real": 0.0, "ours": -0.24, "hqr": -0.08, "qr": 0.08, "pois": 0.24}
    for i, s in enumerate(T):
        ax.plot([i - 0.34, i + 0.34], [cen["real"][i]] * 2, color=COL["real"], linewidth=2, solid_capstyle="round",
                zorder=3)
        for a in ARMS:
            ax.plot(i + off[a], cen[a][i], "o", ms=6.5, color=COL[a], markeredgecolor="white", markeredgewidth=1.5,
                    zorder=4)
    ax.axhline(0, color=INK2, linewidth=0.6)
    ax.set_xticks(range(len(T)))
    ax.set_xticklabels([TACT.get(s, s).replace(" ", "\n", 1) for s in T], fontsize=8)
    ax.set_ylabel("cost vs the arm's mean (bp)")
    ax.set_title("Cost of each tactic, centred on each arm's own mean (a common shift does not change a ranking)",
                 fontsize=8.5, loc="left")
    _clean(ax, "y")
    h = [plt.Line2D([], [], color=COL["real"], linewidth=2, label=NAME["real"])]
    h += [plt.Line2D([], [], marker="o", linestyle="", ms=6.5, color=COL[a], markeredgecolor="white",
                     label=NAME[a]) for a in ARMS]
    ax.legend(handles=h, ncol=5, frameon=False, fontsize=7.5, loc="upper center", bbox_to_anchor=(0.5, -0.2),
              handletextpad=0.3, columnspacing=1.0)
    fig.text(0.01, 0.0, f"Buy and sell averaged; mean over stocks of each tactic's mean entry cost. {note}",
             fontsize=7.5, color=INK2)
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    for ext in ("png", "pdf"):
        fig.savefig(f"{out}_tactics.{ext}", bbox_inches="tight")
    plt.close(fig)


if __name__ == "__main__":
    res = json.load(open(sys.argv[1]))
    note = sys.argv[3] if len(sys.argv) > 3 else ""
    metrics(res, sys.argv[2], note)
    tactics(res, sys.argv[2], note)
