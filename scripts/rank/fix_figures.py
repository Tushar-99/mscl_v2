"""Figures for the passive-bias fix (reports/ranking_fix.md), from scripts/rank/fixtest.py outputs.
    python scripts/rank/fix_figures.py NEW.json EARLIER.json OUT_PREFIX
Writes OUT_PREFIX_bias.{png,pdf} (per-tactic cost bias, simulator minus real, paper model and fixed model, new stocks
and earlier test stocks) and OUT_PREFIX_metrics.{png,pdf} (gap error, error in cost gaps, rank agreement on the new
stocks, 95 % CI over stocks)."""
import json
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ARMS = ["ours", "ours_sr", "hqr", "qr"]
NAME = {"ours": "Paper model", "ours_sr": "With the fix", "hqr": "Hawkes queue-reactive", "qr": "Queue-reactive"}
COL = {"ours": "#257de0", "ours_sr": "#f47230", "hqr": "#00b894", "qr": "#f2a600"}
INK, INK2, GRID = "#191919", "#666666", "#e4e4e4"
TACT = {"cross": "cross at once", "join_10": "join 10 s", "join_30": "join 30 s", "join_120": "join 2 min",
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


def _dot(ax, v, y, col, label=True):
    ax.plot([v["lo"], v["hi"]], [y, y], color=col, linewidth=2, solid_capstyle="round")
    ax.plot(v["mean"], y, "o", ms=7, color=col, markeredgecolor="white", markeredgewidth=1.2, zorder=3)
    if label:
        ax.annotate(f"{v['mean']:.2f}", (v["mean"], y), xytext=(0, 7), textcoords="offset points", ha="center",
                    va="bottom", fontsize=7.5, color=INK)


def bias(new, old, out):
    sets = [("New stocks (confirmation)", new), ("Earlier test stocks (before/after)", old)]
    S = new["analyse"]["strategies"]
    fig, axes = plt.subplots(1, 2, figsize=(7.6, 3.6), sharey=True)
    ys = list(range(len(S)))[::-1]
    for ax, (title, res) in zip(axes, sets):
        B = res["analyse"]["bias"]
        for k, a in enumerate(("ours", "ours_sr")):
            off = 0.17 if k == 0 else -0.17
            for y, s in zip(ys, S):
                _dot(ax, B[a][s], y + off, COL[a], label=False)
        ax.axvline(0, color=INK2, linewidth=0.8)
        ax.set_title(title, fontsize=9, loc="left")
        ax.set_xlabel("Simulated minus real cost (bp)")
        _clean(ax)
        ax.tick_params(axis="y", length=0)
    axes[0].set_yticks(ys)
    axes[0].set_yticklabels([TACT[s] for s in S])
    h = [plt.Line2D([], [], marker="o", color=COL[a], linewidth=2, ms=6, markeredgecolor="white") for a in ("ours", "ours_sr")]
    fig.legend(h, [NAME["ours"], NAME["ours_sr"]], loc="upper right", ncol=2, frameon=False, fontsize=8)
    fig.text(0.01, 0.01, "Left of 0: the simulator makes the tactic too cheap. Dots: mean over stocks; lines: 95 % "
             "bootstrap interval over stocks.", fontsize=7.5, color=INK2)
    fig.tight_layout(rect=(0, 0.04, 1, 0.94))
    for ext in ("png", "pdf"):
        fig.savefig(f"{out}_bias.{ext}")
    plt.close(fig)


def metrics(new, out):
    an = new["analyse"]["summary"]
    G = new["gap"]
    panels = [("gap", "Crossing-vs-resting\ngap error (bp, 0 = right)", lambda a: G[a]["mean"], 0.0),
              ("pde", "Error in cost gaps\n(bp, lower better)", lambda a: an["pde"][a], None),
              ("rho", "Rank agreement ρ\n(higher better)", lambda a: an["rho"][a], None)]
    fig, axes = plt.subplots(1, 3, figsize=(7.6, 2.6), sharey=True)
    ys = list(range(len(ARMS)))[::-1]
    for ax, (key, title, get, ref) in zip(axes, panels):
        for y, a in zip(ys, ARMS):
            _dot(ax, get(a), y, COL[a])
        if ref is not None:
            ax.axvline(ref, color=INK2, linewidth=0.8)
        ax.set_title(title, fontsize=9, loc="left")
        ax.set_ylim(-0.6, len(ARMS) - 0.3)
        _clean(ax)
        ax.tick_params(axis="y", length=0)
    axes[0].set_yticks(ys)
    axes[0].set_yticklabels([NAME[a] for a in ARMS])
    fig.text(0.01, 0.01, "New stocks, 380 stock-days. Dots: mean over stocks; lines: 95 % bootstrap interval over "
             "stocks. Poisson is in the text.", fontsize=7.5, color=INK2)
    fig.tight_layout(rect=(0, 0.05, 1, 1))
    for ext in ("png", "pdf"):
        fig.savefig(f"{out}_metrics.{ext}")
    plt.close(fig)


if __name__ == "__main__":
    new, old = (json.loads(open(p).read()) for p in sys.argv[1:3])
    bias(new, old, sys.argv[3])
    metrics(new, sys.argv[3])
