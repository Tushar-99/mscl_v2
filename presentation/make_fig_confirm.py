"""Figures of the pre-registered confirmation study (new instruments, later days), read from its result files.

  fig_confirm_ll.pdf   held-out log-likelihood gains per unit (stock-era or instrument), sorted, with day-bootstrap
                       95 % intervals: our order flow over Poisson (nats / event) and Hawkes over queue-reactive
                       (nats / arrival); new instruments (both eras) and the later days
  fig_venues.pdf       exploratory: share of visible executions that hit the oldest order at their price, per day,
                       on Nasdaq, BX and PSX (runs/confirm/venues.json); PSX allocated pro rata by size before 1 Nov 2019
  fig_confirm_j.pdf    held-out moment error J: each unit's ratio of ours to the comparison model (log scale; below 1 =
                       ours closer to the real day), for the four pre-registered J comparisons, new instruments and
                       later days side by side; ratios beyond 0.01x-100x (runaway simulations) as counted triangles
                       at the axis edge; above each column: wins / units and the Holm-adjusted p

Input: runs/confirm/results.json (`python -m mscl_v2.exp.confirm analyze runs/confirm/results`).
Run with /home/s24124/venv/bin/python make_fig_confirm.py [RESULTS.json]
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

import figstyle as fs
from figstyle import BG, INK, INK2, MM, REAL, SIM, plt

HERE = Path(__file__).resolve().parent
RES = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE.parent / "runs/confirm/results.json"
# the two parts are both model results, so they get their own hues (not the deck's real-blue / simulation-orange);
# validated for colour-vision deficiency (validate_palette.js, light mode: all checks pass)
NEWC, LATERC = "#3D4F9F", "#17A398"
COMPARE = [("J_full", "J_bg_eval", "Agents vs. order flow alone"), ("J_m3qdrkt", "J_m1", "Ours vs. queue-reactive"),
           ("J_m3qdrkt", "J_m0", "Ours vs. Poisson"), ("J_m3qdrkt", "J_m3qdrk", "Queue-sized market orders")]


def ll_panel(ax, rows, key, title, xlabel):
    pts = [(r[key]["per_event"], r[key]["ci"][0], r[key]["ci"][1], r) for r in rows if key in r]
    pts.sort(key=lambda p: p[0])
    x = np.arange(len(pts))
    m = np.array([p[0] for p in pts])
    lo = np.array([p[1] for p in pts])
    hi = np.array([p[2] for p in pts])
    col = [LATERC if p[3]["era"] == "OOT" else NEWC for p in pts]
    ax.axhline(0, color=BG, lw=1.6, zorder=2)
    for xi, l, h, c in zip(x, lo, hi, col):
        if np.isfinite(l):
            ax.vlines(xi, l, h, color=c, lw=1.4, alpha=0.75, zorder=3)
    ax.scatter(x, m, s=13, c=col, edgecolors="white", linewidths=0.6, zorder=4)
    top = np.nanmax(np.r_[hi, m]) * 1.08
    ax.set_ylim(min(-0.08 * top, np.nanmin(np.r_[lo, m]) * 1.1), top)
    ax.set_xlim(-1, len(pts))
    ax.set_xticks([])
    ax.set_xlabel(xlabel)
    fs.style(ax, grid="y")
    pos = int(np.sum(m > 0))
    above = int(np.sum(lo > 0))
    fs.tag(ax, title)
    ax.text(0.02, 0.95, f"{pos} of {len(pts)} above 0\n{above} with the interval above 0", transform=ax.transAxes,
            ha="left", va="top", fontsize=6.4, color=INK, fontfamily=fs.MONO)


def fig_ll(res):
    rows = res["ooi"]["rows"] + res["oot"]["rows"]
    fig = plt.figure(figsize=(146 * MM, 56 * MM))
    g = fig.add_gridspec(1, 2, left=0.085, right=0.99, bottom=0.14, top=0.80, wspace=0.30)
    a, b = fig.add_subplot(g[0]), fig.add_subplot(g[1])
    ll_panel(a, rows, "ll1", "Ours over Poisson", "units, sorted by gain")
    a.set_ylabel("nats per event, held out")
    ll_panel(b, rows, "ll3", "Adding Hawkes clustering", "units, sorted by gain")
    b.set_ylabel("nats per arrival, held out")
    for ax in (a, b):
        fs.mono_ticks(ax)
    fs.legend_row(fig, [fs.dot_key(NEWC, "white", ms=5, mew=0.8), fs.dot_key(LATERC, "white", ms=5, mew=0.8)],
                  ["new instrument, held-out day (stock-era)", "later days, 16–18 Dec 2025 (instrument)"], y=1.0)
    dst = HERE / "figures/fig_confirm_ll.pdf"
    fig.savefig(dst)
    print(f"wrote {dst}")


def fig_j(res):
    """Ratios beyond CLIP (runaway simulations, J in the hundreds to millions) are drawn as triangles at the edge of the
    axis, with their count; every unit is shown and counted, none is dropped."""
    CLIP = 2.0  # log10: the axis shows 0.01x to 100x
    fig = plt.figure(figsize=(146 * MM, 60 * MM))
    g = fig.add_gridspec(1, len(COMPARE), left=0.105, right=0.99, bottom=0.2, top=0.8, wspace=0.12)
    rng = np.random.default_rng(3)
    axes = []
    for k, (a_key, b_key, title) in enumerate(COMPARE):
        ax = fig.add_subplot(g[k])
        axes.append(ax)
        for j, (part, c) in enumerate((("ooi", NEWC), ("oot", LATERC))):
            v = np.array([r[a_key] / r[b_key] for r in res[part]["rows"]
                          if r.get(a_key) is not None and r.get(b_key) is not None and r[b_key] > 0])
            if not len(v):
                continue
            lv = np.log10(v)
            xj = j + rng.uniform(-0.18, 0.18, len(lv))
            inside = np.abs(lv) <= CLIP
            ax.scatter(xj[inside], lv[inside], s=11, c=c, edgecolors="white", linewidths=0.5, zorder=4, alpha=0.9)
            for sgn, mk in ((1, "^"), (-1, "v")):
                out = sgn * lv > CLIP
                if out.any():
                    ax.scatter(xj[out], np.full(out.sum(), sgn * (CLIP + 0.12)), s=16, marker=mk, c=c,
                               edgecolors="white", linewidths=0.5, zorder=4, clip_on=False)
                    ax.text(j + 0.3, sgn * (CLIP + 0.12), f"{int(out.sum())}", ha="left", va="center", fontsize=5.6,
                            color=INK2, fontfamily=fs.MONO)
            med = float(np.median(lv))
            ax.hlines(med, j - 0.3, j + 0.3, color=INK, lw=1.6, zorder=5)
            t = res[part]["tests"].get({"Agents vs. order flow alone": "J-agents", "Ours vs. queue-reactive": "J-vs-M1",
                                        "Ours vs. Poisson": "J-vs-M0", "Queue-sized market orders": "J-M7"}[title], {})
            ph = t.get("p_holm")
            lab = f"{int(np.sum(lv < 0))}/{len(lv)}" + ("" if ph is None else f"\np={ph:.2g}")
            ax.text(j, 1.02, lab, transform=ax.get_xaxis_transform(), ha="center", va="bottom", fontsize=6.0,
                    color=INK, fontfamily=fs.MONO)
        ax.axhline(0, color=BG, lw=1.6, zorder=2)
        ax.set_xticks([0, 1])
        ax.set_xticklabels(["new\nstocks", "later\ndays"])
        ax.set_xlim(-0.6, 1.6)
        fs.style(ax, grid="y")
        ax.text(0.5, -0.27, title, transform=ax.transAxes, ha="center", va="top", fontsize=6.6, color=INK)
    ticks = [-2, -1, 0, 1, 2]
    for k, ax in enumerate(axes):
        ax.set_ylim(-CLIP - 0.3, CLIP + 0.3)
        ax.set_yticks(ticks)
        ax.set_yticklabels([f"{10 ** t:g}×" for t in ticks] if k == 0 else [])
        fs.mono_ticks(ax)
    axes[0].set_ylabel("J ours / J other (below 1 = ours closer)")
    fs.legend_row(fig, [fs.dot_key(NEWC, "white", ms=5, mew=0.8), fs.dot_key(LATERC, "white", ms=5, mew=0.8),
                        fs.line_key(INK, marker="", lw=1.6)],
                  ["new stock (one stock-era)", "later days (one stock)", "median"], y=1.0)
    dst = HERE / "figures/fig_confirm_j.pdf"
    fig.savefig(dst)
    print(f"wrote {dst}")


def fig_venues(ven):
    import datetime as dt
    by = ven["by_day"]
    days = sorted({v["date"] for v in by.values()})
    x = np.arange(len(days))
    fig, ax = plt.subplots(figsize=(100 * MM, 50 * MM))
    series = [("Nasdaq", [by[f"BX {d}"]["nasdaq_fifo"] for d in days], BG, "s", -1.1),
              ("BX", [by[f"BX {d}"]["fifo"] for d in days], REAL, "o", 0.6),
              ("PSX", [by[f"PSX {d}"]["fifo"] for d in days], "#D6336C", "o", -2.3)]
    cut = sum(d < "2019-11-01" for d in days) - 0.5
    ax.axvline(cut, color=INK2, lw=1.0, ls=(0, (3, 2)), zorder=2)
    ax.text(cut - 0.12, 84.2, "PSX shares fills\npro rata by size", ha="right", va="bottom", fontsize=6.4, color=INK2)
    ax.text(cut + 0.12, 84.2, "PSX: first come,\nfirst served", ha="left", va="bottom", fontsize=6.4, color=INK2)
    for name, y, c, mk, dy in series:
        ax.plot(x, [100 * v for v in y], color=c, lw=1.8, marker=mk, ms=4.6, mec="white", mew=1.0, zorder=4)
        ax.text(x[-1] + 0.25, 100 * y[-1] + dy, name, ha="left", va="center", fontsize=6.6, color=INK)
    ax.set_ylim(83.5, 101)
    ax.set_xlim(-0.4, len(days) - 0.1)
    ax.set_xticks(x)
    ax.set_xticklabels([dt.date.fromisoformat(d).strftime("%b\n%Y") for d in days])
    ax.set_yticks([85, 90, 95, 100])
    ax.set_yticklabels(["85 %", "90 %", "95 %", "100 %"])
    fs.style(ax, grid="y")
    ax.set_ylabel("trades that hit the oldest order")
    fig.subplots_adjust(left=0.15, right=0.98, bottom=0.17, top=0.97)
    dst = HERE / "figures/fig_venues.pdf"
    fig.savefig(dst)
    print(f"wrote {dst}")


if __name__ == "__main__":
    ven = RES.parent / "venues.json"
    if ven.exists():
        fig_venues(json.loads(ven.read_text()))
    if RES.exists():
        r = json.loads(RES.read_text())
        fig_ll(r)
        fig_j(r)
