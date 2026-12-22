"""Baseline comparisons of the talk: where each layer of the simulator beats the classical model before it.

All numbers are held-out results copied from the repository reports (no new runs):
  fig_ladder.pdf   left    held-out log-likelihood of our order flow (queue-reactive rates, cancels by age) over the
                           Poisson baseline, nats per event, day-bootstrap 95 % interval
                           (reports/stage7_increment2.md §6, column "All four")
                   middle  gain from Hawkes clustering over the queue-reactive flow, nats per arrival
                           (reports/stage7_increment3.md §6, second round, column "Arrivals M3 - M2")
                   right   cancel lifetimes, AMD 2019-21: share of cancelled orders still resting after 1 ms, 1 s,
                           60 s; real, our order flow, Poisson baseline (reports/stage7_increment2.md §8)
  fig_heldout.pdf  held-out moment error J per stock-era (13 closed-loop moments, units of the real across-day sd):
                   order flow alone and with agents (reports/stage7_increment10.md §2), and with agents plus market
                   orders sized by the queue they hit (held-out screen of 10 Dec 2026, runs/stage8_inc8, watch.log)
Run with /home/s24124/venv/bin/python make_fig_wins.py
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

import figstyle as fs
from figstyle import BG, INK, INK2, MM, REAL, SIM, plt

HERE = Path(__file__).resolve().parent
CELLS = ["AMD A", "AMD C", "MSFT A", "MSFT C", "INTC A", "INTC C", "NVDA A", "NVDA C"]

# held-out log-likelihood, mean over days [95 % interval]
FLOW_OVER_POISSON = [(1.25, 1.12, 1.37), (1.20, 1.04, 1.35), (0.74, 0.66, 0.83), (0.72, 0.63, 0.83),
                     (1.26, 1.19, 1.36), (2.65, 2.22, 3.28), (0.70, 0.60, 0.83), (1.05, 0.88, 1.25)]
HAWKES_OVER_QR = [(3.765, 3.662, 3.872), (3.491, 3.336, 3.646), (3.317, 3.048, 3.537), (4.081, 3.913, 4.312),
                  (3.886, 3.738, 4.041), (3.839, 3.480, 4.259), (3.160, 3.000, 3.316), (2.841, 2.730, 2.966)]
# cancel lifetimes, AMD 2019-21
LIFE_T = [1e-3, 1.0, 60.0]
LIFE = {"real": [0.755, 0.327, 0.044], "ours": [0.762, 0.312, 0.036], "poisson": [0.999, 0.617, 0.118]}
# held-out J
J_FLOW = [3.09, 10.10, 2.20, 5.10, 2.56, 2.12, 4.04, 6.22]
J_AGENTS = [1.84, 6.01, 1.25, 4.22, 2.25, 1.42, 3.35, 2.41]
J_NEWMO = [1.79, 5.27, 1.25, 2.97, 1.53, 1.63, 2.60, 2.50]


def ladder_panel(ax, rows, xmax, ticks, title):
    y = np.arange(len(CELLS))[::-1]
    m = np.array([r[0] for r in rows])
    lo = np.array([r[1] for r in rows])
    hi = np.array([r[2] for r in rows])
    ax.axvline(0, color=BG, lw=1.6, zorder=2)
    ax.hlines(y, lo, hi, color=SIM, lw=2.0, zorder=3)
    ax.plot(m, y, ls="", marker="o", ms=5.2, mfc=SIM, mec="white", mew=1.1, zorder=4)
    ax.set_xlim(-0.12 * xmax / 3.5, xmax)
    ax.set_ylim(-0.7, len(CELLS) - 0.3)
    ax.set_yticks(y)
    ax.set_xticks(ticks)
    fs.style(ax, grid="x")
    fs.tag(ax, title)


def fig_ladder():
    fig = plt.figure(figsize=(146 * MM, 45 * MM))
    g1 = fig.add_gridspec(1, 2, left=0.075, right=0.63, bottom=0.22, top=0.76, wspace=0.08)
    g2 = fig.add_gridspec(1, 1, left=0.725, right=0.985, bottom=0.22, top=0.76)
    a, b, c = fig.add_subplot(g1[0]), fig.add_subplot(g1[1]), fig.add_subplot(g2[0])
    ladder_panel(a, FLOW_OVER_POISSON, 3.5, [0, 1, 2, 3], "Ours over Poisson")
    a.set_yticklabels(CELLS)
    a.set_xlabel("nats per event, held out")
    ladder_panel(b, HAWKES_OVER_QR, 4.6, [0, 1, 2, 3, 4], "Adding Hawkes clustering")
    b.set_yticklabels([])
    b.set_xlabel("nats per arrival, held out")
    for ax in (a, b):
        fs.mono_ticks(ax)
    # cancel lifetimes: real drawn wide underneath, so that ours (on top) visibly runs inside it
    c.plot(LIFE_T, LIFE["poisson"], color=BG, lw=1.8, marker="s", ms=4.6, mec="white", mew=1.0, zorder=3)
    c.plot(LIFE_T, LIFE["real"], color=REAL, lw=4.6, alpha=0.45, zorder=3, solid_capstyle="round")
    c.plot(LIFE_T, LIFE["ours"], color=SIM, lw=1.6, marker="o", ms=4.4, mec="white", mew=1.0, zorder=4)
    c.text(1.6, 0.64, "Poisson", color=INK, fontsize=6.4, ha="left", va="bottom")
    c.text(0.025, 0.38, "real and ours", color=INK, fontsize=6.4, ha="right", va="top")
    c.set_xscale("log")
    c.set_xlim(4e-4, 160)
    c.set_ylim(-0.03, 1.08)
    c.set_xticks(LIFE_T)
    c.set_xticklabels(["1 ms", "1 s", "60 s"])
    c.set_yticks([0, 0.25, 0.5, 0.75, 1])
    c.set_yticklabels(["0", ".25", ".50", ".75", "1"])
    fs.style(c)
    fs.tag(c, "Cancel lifetimes · AMD A")
    c.set_xlabel("time since the order was placed")
    c.set_ylabel("share still resting")
    fs.legend_row(fig, [fs.line_key(SIM), fs.line_key(BG, marker="s"), fs.line_key(REAL, marker="", lw=4.0)],
                  ["our order flow (95 % interval)", "Poisson baseline", "real"], y=1.0)
    dst = HERE / "figures/fig_ladder.pdf"
    fig.savefig(dst)
    print(f"wrote {dst}")


def fig_heldout():
    fig, ax = plt.subplots(figsize=(88 * MM, 52 * MM))
    n = len(CELLS)
    y = np.arange(n)[::-1] + 1.4
    means = [float(np.mean(v)) for v in (J_FLOW, J_AGENTS, J_NEWMO)]
    ys = np.append(y, 0.0)
    f = J_FLOW + [means[0]]
    g = J_AGENTS + [means[1]]
    h = J_NEWMO + [means[2]]
    for yy, a, b, c in zip(ys, f, g, h):
        ax.plot([a, b], [yy, yy], color=BG, lw=2.4, alpha=0.45, zorder=2, solid_capstyle="round")
        ax.plot([b, c], [yy, yy], color=SIM, lw=1.6, alpha=0.6, zorder=2, solid_capstyle="round")
    ax.plot(f, ys, ls="", marker="s", ms=5.4, mfc=BG, mec="white", mew=1.0, zorder=3)
    ax.plot(g, ys, ls="", marker="o", ms=5.8, mfc="white", mec=SIM, mew=1.6, zorder=4)
    ax.plot(h, ys, ls="", marker="o", ms=5.4, mfc=SIM, mec="white", mew=1.0, zorder=5)
    ax.axhline(0.7, color="white", lw=2.2, zorder=1)
    ax.text(5.6, 0.0, f"{means[0]:.2f}  \u2192  {means[1]:.2f}  \u2192  {means[2]:.2f}", ha="left", va="center",
            fontsize=6.8, color=INK, fontfamily=fs.MONO, fontweight="medium")
    ax.set_yticks(ys)
    ax.set_yticklabels(CELLS + ["Mean"])
    ax.set_ylim(-1.05, n + 0.95)
    ax.set_xlim(0, 10.8)
    ax.set_xticks([0, 2, 4, 6, 8, 10])
    fs.style(ax, grid="x")
    for t in ax.get_yticklabels():
        if t.get_text() == "Mean":
            t.set_fontweight("bold")
            t.set_color(INK)
    ax.set_xlabel("held-out moment error J (lower = closer to the real day)")
    fs.legend_row(fig, [fs.dot_key(BG, "white", ms=5.4, mew=1.0), fs.dot_key("white", SIM),
                        fs.dot_key(SIM, "white", ms=5.4, mew=1.0)],
                  ["order flow alone", "with agents", "+ queue-sized market orders"], y=1.0, columnspacing=1.2,
                  handletextpad=0.3)
    fig.legends[0].legend_handles[0].set_marker("s")
    fig.subplots_adjust(left=0.15, right=0.97, bottom=0.17, top=0.885)
    dst = HERE / "figures/fig_heldout.pdf"
    fig.savefig(dst)
    print(f"wrote {dst}; means " + ", ".join(f"{m:.3f}" for m in means))


if __name__ == "__main__":
    fig_ladder()
    fig_heldout()
