"""Impact figure of the MSCL v2 talk: paired live / dry probes of Experiment 14 (Stage 7 increment 5).

Reads runs/stage7_inc5/probe_labc.json (background + agents, the selected configuration) and probe_m3qdr.json
(background alone). Each value is a mean over 1 216 live / dry pairs per participation level: the same seed run with
and without one TWAP metaorder (30 min from 10:30) on held-out days of 8 stock-eras.
Writes figures/fig_impact.pdf:
  left   impact at the end of execution, I/sigma, against phi = Q / daily volume (log-log), with the square-root law
         at Y = 1 drawn as the literature anchor (an external diagnostic, not an acceptance criterion); only levels
         whose mean impact is at least 2 standard errors above zero are drawn (delta is fitted on all levels)
  right  share of the end-of-execution impact left 30 and 60 min later, for the two largest metaorders, with the
         literature range 1/2 - 2/3
Run with /home/s24124/venv/bin/python make_fig_impact.py
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

import figstyle as fs  # shared look of every plot: fonts, panel, colours (figstyle.py)
from figstyle import INK, MM, REAL, SIM, BG, plt

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


def load(name):
    d = json.loads((ROOT / f"runs/stage7_inc5/{name}.json").read_text())
    phis = sorted(d["by_phi"], key=float)
    return d, np.array([float(p) for p in phis]), [d["by_phi"][p] for p in phis]


def main():
    ag, phi, A = load("probe_labc")
    bg, _, B = load("probe_m3qdr")
    fig, (ax, bx) = plt.subplots(1, 2, figsize=(96 * MM, 54 * MM), gridspec_kw={"width_ratios": [1.3, 1]})
    # ---- left: build-up
    xs = np.logspace(-4.1, -2, 50)
    ax.plot(xs, np.sqrt(xs), color=REAL, lw=1.5, ls=(0, (3.2, 2)), zorder=2, label="square root, Y = 1")
    for rows, col, mk, lab in ((A, SIM, "o", f"with agents, δ = {ag['fit_end']['delta']:.2f}"),
                               (B, BG, "s", f"flow alone, δ = {bg['fit_end']['delta']:.2f}")):
        y = np.array([r["I_end"] for r in rows])
        se = np.array([r["I_end_se"] for r in rows])
        ok = y > 2 * se  # levels where the mean impact is at least 2 standard errors above zero
        ax.errorbar(phi[ok], y[ok], yerr=se[ok], color=col, lw=1.8, marker=mk, ms=4.6, capsize=0, elinewidth=0.9,
                    zorder=3, markeredgecolor="white", markeredgewidth=1.0, label=lab)
    h, l = ax.get_legend_handles_labels()
    fs.legend_row(fig, h[1:] + h[:1], l[1:] + l[:1], y=1.0, columnspacing=1.3)
    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.set_xlim(7e-5, 3e-2)
    ax.set_ylim(4e-3, 1.0)
    ax.set_yticks([0.01, 0.1, 1])
    ax.set_yticklabels([".01", ".1", "1"])
    ax.set_xticks([1e-4, 1e-3, 1e-2])
    ax.set_xticklabels(["0.01 %", "0.1 %", "1 %"])
    fs.style(ax)
    fs.tag(ax, "Impact at the end")
    ax.set_xlabel("size φ, share of daily volume")
    ax.set_ylabel("I / σ  (log)")
    # ---- right: relaxation
    t = np.array([0, 30, 60])
    bx.axhspan(0.5, 2 / 3, color=REAL, alpha=0.13, lw=0, zorder=1)
    bx.text(3, 0.585, "literature: ½–⅔ left", color=INK, fontsize=6.4, ha="left", va="center")
    for rows, col, mk, i in ((A, SIM, "o", 4), (A, SIM, "o", 3), (B, BG, "s", 4)):
        r = rows[i]
        y = np.array([1.0, r["decay_30"], r["decay_60"]])
        ls = "-" if i == 4 else (0, (3, 1.6))
        bx.plot(t, y, color=col, lw=1.8, ls=ls, marker=mk, ms=4.6, markeredgecolor="white", markeredgewidth=1.0,
                zorder=3)
    bx.text(66, A[4]["decay_60"], "agents, 1 %", color=INK, fontsize=6.4, ha="left", va="center")
    bx.text(66, A[3]["decay_60"], "agents, 0.3 %", color=INK, fontsize=6.4, ha="left", va="center")
    bx.text(1, 1.095, "flow alone, 1 %", color=INK, fontsize=6.4, ha="left", va="center")
    bx.set_xlim(-5, 108)
    bx.set_ylim(0.4, 1.15)
    bx.set_xticks([0, 30, 60])
    bx.set_yticks([0.4, 0.6, 0.8, 1.0])
    bx.set_yticklabels([".4", ".6", ".8", "1"])
    fs.style(bx)
    fs.tag(bx, "Share left after")
    bx.set_xlabel("minutes after the end")
    fig.subplots_adjust(left=0.115, right=0.985, bottom=0.2, top=0.8, wspace=0.28)
    dst = HERE / "figures/fig_impact.pdf"
    fig.savefig(dst)
    print(f"wrote {dst}")


if __name__ == "__main__":
    main()
