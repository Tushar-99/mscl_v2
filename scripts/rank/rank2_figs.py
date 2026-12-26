"""Figures of the second ranking study from the rank2_eval.py output.
    python scripts/rank/rank2_figs.py RESULT.json OUT_DIR [VARIANT]
fig 1  rank agreement, error in cost differences, regret: mean over stocks with 95 % bootstrap CI per arm, and
       another real day of the same stock (split half) as a reference line
fig 2  bias by tactic (simulated - real cost, bp), stock-clustered 95 % CI"""
import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

COL = {"ours": "#257de0", "tfx": "#f47230", "hqr": "#00b894", "qr": "#f2a600", "pois": "#8a8f98"}
NAME = {"ours": "Ours", "tfx": "Transformer", "hqr": "Hawkes QR", "qr": "Queue-reactive", "pois": "Poisson"}
TAC = {"cross": "cross", "join_10": "join 10 s", "join_30": "join 30 s", "join_120": "join 120 s",
       "static_30": "static 30 s", "static_120": "static 120 s", "behind_30": "behind 30 s",
       "behind_120": "behind 120 s", "improve_30": "improve 30 s", "imb_30": "imbalance 30 s"}
INK, MUTED, GRID = "#1f2328", "#5b616b", "#e3e6ea"
XMAX = 1.5  # bias axis limit (bp); larger values are drawn as labelled edge markers


def style(ax):
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.spines["bottom"].set_color(MUTED)
    ax.spines["bottom"].set_linewidth(0.6)
    ax.tick_params(colors=MUTED, labelsize=8, length=0)
    ax.grid(axis="x", color=GRID, linewidth=0.5)
    ax.set_axisbelow(True)


def fig_metrics(r, out):
    arms = [a for a in COL if a in r["summary"]["rho"]]
    mets = [("rho", "Rank agreement ρ (higher is better)"), ("pde", "Error in cost differences, bp (lower is better)"),
            ("regret", "Regret (0 = real best, 1 = random)")]
    fig, axes = plt.subplots(1, 3, figsize=(10.5, 2.9), sharey=True)
    for ax, (k, title) in zip(axes, mets):
        for i, a in enumerate(arms):
            v = r["summary"][k][a]
            y = len(arms) - 1 - i
            ax.plot([v["lo"], v["hi"]], [y, y], color=COL[a], lw=1.6, solid_capstyle="round")
            ax.plot(v["mean"], y, "o", ms=6.5, color=COL[a], mec="white", mew=1.2, zorder=3)
            ax.text(v["hi"], y + 0.22, f"{v['mean']:.2f}", fontsize=7.5, color=INK, ha="right", va="bottom")
        h = r.get("split_half", {}).get("hist", {}).get(k)
        if h and h.get("mean") == h.get("mean"):
            ax.axvline(h["mean"], color=INK, lw=0.8, ls=(0, (3, 2)))
            ax.text(h["mean"], len(arms) - 0.35, " another real day", fontsize=7, color=MUTED, va="bottom")
        ax.set_title(title, fontsize=8.5, color=INK, loc="left")
        style(ax)
        ax.set_ylim(-0.6, len(arms) - 0.1)
    axes[0].set_yticks(range(len(arms)))
    axes[0].set_yticklabels([NAME[a] for a in reversed(arms)], fontsize=8.5, color=INK)
    fig.tight_layout(w_pad=2.0)
    for ext in ("pdf", "png"):
        fig.savefig(out / f"rank2_metrics.{ext}", dpi=220)
    plt.close(fig)


def fig_bias(r, out):
    b = r["bias"]
    arms = [a for a in COL if a in b]
    tacs = [t for t in TAC if t in b[arms[0]]]
    fig, ax = plt.subplots(figsize=(7.2, 4.0))
    n = len(arms)
    for i, a in enumerate(arms):
        for j, t in enumerate(tacs):
            v = b[a][t]
            y = len(tacs) - 1 - j - (i - (n - 1) / 2) * 0.15
            if v["mean"] > XMAX:  # off-scale point: an edge marker with its value, so the scale stays readable
                ax.plot(XMAX - 0.05, y, ">", ms=4, color=COL[a], zorder=3)
                ax.text(XMAX - 0.18, y, f"{NAME[a]} {v['mean']:+.1f} bp", fontsize=7, color=INK, ha="right",
                        va="center")
                continue
            ax.plot([v["lo"], min(v["hi"], XMAX)], [y, y], color=COL[a], lw=1.1, solid_capstyle="round")
            ax.plot(v["mean"], y, "o", ms=4, color=COL[a], mec="white", mew=0.6, zorder=3,
                    label=NAME[a] if j == 0 else None)
    ax.set_xlim(None, XMAX)
    ax.axvline(0, color=INK, lw=0.8)
    ax.set_yticks(range(len(tacs)))
    ax.set_yticklabels([TAC[t] for t in reversed(tacs)], fontsize=8.5, color=INK)
    ax.set_xlabel("Simulated minus real cost (bp); left of 0: the tactic looks too cheap", fontsize=8.5, color=MUTED)
    style(ax)
    ax.legend(frameon=False, fontsize=8, ncol=n, loc="lower center", bbox_to_anchor=(0.45, 1.0), handletextpad=0.2,
              columnspacing=1.0)
    fig.tight_layout()
    for ext in ("pdf", "png"):
        fig.savefig(out / f"rank2_bias.{ext}", dpi=220)
    plt.close(fig)


if __name__ == "__main__":
    res = json.loads(Path(sys.argv[1]).read_text())
    out = Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    r = res[sys.argv[3] if len(sys.argv) > 3 else "primary"]
    fig_metrics(r, out)
    fig_bias(r, out)
    print("figures in", out)
