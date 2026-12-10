"""Shared figure style of the talk: one look for every plot, matched to the slide theme (assets/theme.tex).

Each plot area is a light panel (the colour of the slide cards) with white hairline grid lines and no frame. Tick
labels use Fira Mono, as in the header band and footer; everything else is Fira Sans. Panel titles are small
upper-case tags. Marks use the validated categorical colours of the slides: real = blue, simulation = orange,
touch rule = green, order flow alone = grey. Text is never set in a series colour.
"""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import font_manager as fm  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import FancyBboxPatch  # noqa: E402

for d, names in ((Path("/home/s24124/fin_cer/final_presentation/fonts"),
                  ("FiraSans-Regular.otf", "FiraSans-Medium.otf", "FiraSans-SemiBold.otf", "FiraSans-Book.otf")),
                 (Path("/home/s24124/fin_cer/.tools/.TinyTeX/texmf-dist/fonts/opentype/public/fira"),
                  ("FiraMono-Regular.otf", "FiraMono-Medium.otf"))):
    for f in names:
        if (d / f).exists():
            fm.fontManager.addfont(str(d / f))

MM = 1 / 25.4
INK, INK2, INK3 = "#1E2329", "#5E6875", "#8A939D"
PANEL, GRIDW = "#F1F4F7", "#FFFFFF"
NAVY = "#1C3557"
REAL, SIM, TOUCH, BG = "#257DE0", "#F47230", "#00B894", "#8A939D"
MONO = "Fira Mono"

plt.rcParams.update({
    "font.family": "Fira Sans", "font.size": 7.5, "pdf.fonttype": 42, "axes.unicode_minus": True,
    "axes.facecolor": PANEL, "axes.edgecolor": PANEL, "axes.linewidth": 0, "axes.labelcolor": INK2,
    "axes.labelsize": 7.2, "axes.labelpad": 3, "axes.axisbelow": True,
    "xtick.color": INK2, "ytick.color": INK2, "xtick.labelsize": 6.4, "ytick.labelsize": 6.4,
    "xtick.major.size": 0, "ytick.major.size": 0, "xtick.minor.size": 0, "ytick.minor.size": 0,
    "xtick.major.pad": 3, "ytick.major.pad": 3,
    "grid.color": GRIDW, "grid.linewidth": 0.9,
    "lines.solid_capstyle": "round", "lines.solid_joinstyle": "round", "lines.dash_capstyle": "round",
    "legend.frameon": False, "legend.fontsize": 6.8, "legend.handlelength": 2.0, "legend.labelcolor": INK,
})


def style(ax, grid="both"):
    """Panel look: no frame, white hairline grid, mono tick labels, no minor ticks."""
    for s in ax.spines.values():
        s.set_visible(False)
    ax.minorticks_off()
    if grid:
        ax.grid(True, axis=grid, which="major")
    for t in ax.get_xticklabels() + ax.get_yticklabels():
        t.set_fontfamily(MONO)
    ax.tick_params(which="both", length=0)


def mono_ticks(ax):
    """Re-apply the mono font after tick labels were set."""
    for t in ax.get_xticklabels() + ax.get_yticklabels():
        t.set_fontfamily(MONO)


def tag(ax, text, x=0.0, y=1.035):
    """Small upper-case panel title, left-aligned above the panel."""
    ax.text(x, y, text.upper(), transform=ax.transAxes, ha="left", va="bottom", fontfamily=MONO, fontsize=6.4,
            color=INK, fontweight="medium")


def line_key(color, ls="-", marker="o", lw=1.8, ms=4.6, mfc=None):
    return Line2D([], [], color=color, lw=lw, ls=ls, marker=marker, ms=ms, mfc=mfc or color, mec="white", mew=1.0)


def dot_key(mfc, mec, ms=6, mew=1.6):
    return Line2D([], [], ls="", marker="o", ms=ms, mfc=mfc, mec=mec, mew=mew)


def legend_row(fig, handles, labels, y=1.0, x=0.5, ncol=None, **kw):
    opts = dict(columnspacing=1.6, handletextpad=0.6, borderaxespad=0.0)
    opts.update(kw)
    fig.legend(handles, labels, loc="upper center", bbox_to_anchor=(x, y), ncol=ncol or len(handles), **opts)


def hbar(ax, y, length, height, color, frac=0.55, zorder=2, **kw):
    """Horizontal bar from 0 with a rounded data end and a square baseline end.

    Call after the axes limits and the figure layout are fixed: the corner radius is converted to data units so that
    the corner is round on the page. `frac` is the corner radius as a share of half the bar height.
    """
    if length <= 0:
        return
    bb = ax.get_window_extent()
    (x0, x1), (y0, y1) = ax.get_xlim(), ax.get_ylim()
    pxx, pxy = bb.width / (x1 - x0), bb.height / abs(y1 - y0)
    a = pxx / pxy                      # y data units per x data unit of equal page length
    r_x = min(frac * height / 2 / a, length / 2)
    ax.add_patch(FancyBboxPatch((0, y - height / 2), length, height, mutation_aspect=a, lw=0, fc=color, zorder=zorder,
                                boxstyle=f"round,pad=0,rounding_size={r_x}", **kw))
    ax.add_patch(plt.Rectangle((0, y - height / 2), min(r_x * 1.02, length), height, lw=0, fc=color, zorder=zorder,
                               **kw))
