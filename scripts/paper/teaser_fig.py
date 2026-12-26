"""Headline figure: book realism against decision realism on the 32 fresh stocks of the second ranking test.
    python scripts/paper/teaser_fig.py runs/rank2/rank2_fresh_j.json runs/rank2/fresh_partA.json paper/figures
(a) book error J per stock-period (median, interquartile range over the 64 stock-periods), log scale;
    dashed: J = 2, the expected error of another real day
(b) rank agreement rho of ten execution tactics (mean over 32 stocks, 95 % bootstrap interval);
    dashed: another real day of the same stock (split half)
Reads saved results only; computes nothing new except the interquartile range of the saved per-unit J."""
import json
import sys
from pathlib import Path

import matplotlib
import numpy as np

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import matplotlib.ticker  # noqa: E402

COL = {"ours": "#257de0", "tfx": "#f47230", "hqr": "#00b894", "qr": "#f2a600", "pois": "#8a8f98"}
NAME = {"ours": "Ours", "tfx": "Transformer", "hqr": "Hawkes QR", "qr": "Queue-reactive", "pois": "Poisson"}
INK, MUTED, GRID = "#1f2328", "#5b616b", "#e3e6ea"
ARMS = ["ours", "tfx", "hqr", "qr", "pois"]


def style(ax):
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.spines["bottom"].set_color(MUTED)
    ax.spines["bottom"].set_linewidth(0.6)
    ax.tick_params(colors=MUTED, labelsize=7.5, length=0)
    ax.grid(axis="x", color=GRID, linewidth=0.5, which="both")
    ax.set_axisbelow(True)


def main(jfile, rfile, out):
    J = json.load(open(jfile))["per_unit"]
    R = json.load(open(rfile))["primary"]
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(7.0, 2.5), sharey=True)
    n = len(ARMS)
    for i, a in enumerate(ARMS):
        y = n - 1 - i
        v = np.array([u[a]["J"] for u in J.values() if a in u and np.isfinite(u[a]["J"])])
        if len(v):
            q1, med, q3 = np.percentile(v, [25, 50, 75])
            a1.plot([q1, q3], [y, y], color=COL[a], lw=1.6, solid_capstyle="round")
            a1.plot(med, y, "o", ms=5.5, color=COL[a], mec="white", mew=1.0, zorder=3)
            a1.text(q3 * 1.06, y, f"{med:.1f}", fontsize=7, color=INK, ha="left", va="center")
        else:
            a1.text(2.25, y, "book not measured here", fontsize=7, color=MUTED, ha="left", va="center")
        s = R["summary"]["rho"][a]
        a2.plot([s["lo"], s["hi"]], [y, y], color=COL[a], lw=1.6, solid_capstyle="round")
        a2.plot(s["mean"], y, "o", ms=5.5, color=COL[a], mec="white", mew=1.0, zorder=3)
        a2.text(s["lo"] - 0.008, y, f"{s['mean']:.2f}", fontsize=7, color=INK, ha="right", va="center")
    a1.set_xscale("log")
    a1.set_xlim(1.5, 40)
    a1.xaxis.set_minor_locator(matplotlib.ticker.NullLocator())
    a1.set_xticks([2, 5, 10, 20])
    a1.set_xticklabels(["2", "5", "10", "20"])
    a1.axvline(2, color=INK, lw=0.8, ls=(0, (3, 2)))
    a1.text(2.04, n - 0.45, "another real day", fontsize=6.5, color=MUTED, va="bottom")
    a1.set_title("(a) Book: error vs the real day (lower is better)", fontsize=8, color=INK, loc="left")
    h = R["split_half"]["hist"]["rho"]["mean"]
    a2.axvline(h, color=INK, lw=0.8, ls=(0, (3, 2)))
    a2.text(h - 0.004, n - 0.45, "another real day ", fontsize=6.5, color=MUTED, va="bottom", ha="right")
    a2.set_xlim(0.5, 1.0)
    a2.set_title("(b) Decisions: rank agreement ρ (higher is better)", fontsize=8, color=INK,
                 loc="left")
    for ax in (a1, a2):
        style(ax)
        ax.set_ylim(-0.6, n - 0.05)
    a1.set_yticks(range(n))
    a1.set_yticklabels([NAME[a] for a in reversed(ARMS)], fontsize=8, color=INK)
    fig.tight_layout(w_pad=1.2)
    out = Path(out)
    for ext in ("pdf", "png"):
        fig.savefig(out / f"teaser.{ext}", dpi=220)
    plt.close(fig)


if __name__ == "__main__":
    main(*sys.argv[1:4])
