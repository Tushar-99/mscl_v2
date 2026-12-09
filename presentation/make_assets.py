"""Numbers and figures of the MSCL v2 status talk that come from EXP-5 (Stage 8 increment 6).

Reads the EXP-5 results (`runs/stage8_inc6/exp5_results.json`, or `.json.gz`, or a path given as the first argument)
and writes
  assets/numbers_exp5.tex   LaTeX macros for every EXP-5 number on the slides and in the speaker script
  assets/numbers_exp5.json  the same numbers for make_speaker_script.py
  figures/fig_fill.pdf      P(any fill within h): exact replay (with its strict-upper interval), simulation, touch rule
  figures/fig_pass.pdf      share of cell x horizon tests passing the >= 90 %-of-days rule, by metric
Numbers from earlier stages are fixed in assets/numbers_static.tex with their sources.

Run with a Python that has matplotlib (for example /home/s24124/venv/bin/python make_assets.py).
"""

from __future__ import annotations

import gzip
import json
import sys
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib import font_manager as fm  # noqa: E402

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
FIG, ASSETS = HERE / "figures", HERE / "assets"
FIG.mkdir(exist_ok=True)
ASSETS.mkdir(exist_ok=True)

FONTS = Path("/home/s24124/fin_cer/final_presentation/fonts")
for f in ("FiraSans-Regular.otf", "FiraSans-Medium.otf", "FiraSans-SemiBold.otf", "FiraSans-Book.otf"):
    if (FONTS / f).exists():
        fm.fontManager.addfont(str(FONTS / f))
INK, INK2, GRID, AXIS = "#1E2329", "#5E6875", "#E3E7EC", "#B8C0C9"
# categorical slots 1-3 of the reference palette, validated (all pairs, light): replay, simulation, touch rule
REPLAY, SIM, TOUCH = "#257DE0", "#F47230", "#00B894"
plt.rcParams.update({"font.family": "Fira Sans", "font.size": 8.5, "pdf.fonttype": 42, "axes.unicode_minus": True,
                     "axes.edgecolor": AXIS, "axes.labelcolor": INK2, "xtick.color": INK2, "ytick.color": INK2,
                     "axes.linewidth": 0.7, "xtick.major.width": 0.7, "ytick.major.width": 0.7,
                     "xtick.major.size": 3, "ytick.major.size": 0, "axes.labelsize": 8.5, "xtick.labelsize": 8,
                     "ytick.labelsize": 8})
MM = 1 / 25.4
METRICS = ("M-EX-01 any", "M-EX-01 full", "M-EX-02", "M-EX-03", "M-EX-04", "M-EX-05")
MLABEL = {"M-EX-01 any": "Fill probability, any fill", "M-EX-01 full": "Fill probability, full fill",
          "M-EX-02": "Time-to-fill survival", "M-EX-03": "Fill-ratio distribution", "M-EX-04": "Queue advance",
          "M-EX-05": "Markouts after a fill"}


def load(path: Path | None) -> dict:
    cands = [path] if path else [ROOT / "runs/stage8_inc6/exp5_results.json", ROOT / "runs/stage8_inc6/exp5_results.json.gz"]
    for p in cands:
        if p and p.exists():
            return json.loads(gzip.open(p).read() if p.suffix == ".gz" else p.read_text()), p
    raise SystemExit(f"no EXP-5 results among {cands}")


def rows(arm, lvl, m):
    return arm.get("tests", {}).get(lvl, {}).get(m, [])


def fmt(x, nd=2):
    return f"{x:.{nd}f}"


def main():
    res, src = load(Path(sys.argv[1]) if len(sys.argv) > 1 else None)
    main_, bg = res["arms"]["main"], res["arms"].get("bg", {})
    N = {}
    N["exDays"] = main_["stock_days"]
    N["exDaysBg"] = bg.get("stock_days", 0)
    N["exRunsM"] = fmt(main_["runs"] / 1e6, 1)
    N["exRunsBgM"] = fmt(bg.get("runs", 0) / 1e6, 1)
    N["exFailedRuns"] = main_["failed_runs"] + bg.get("failed_runs", 0)
    N["exCpuH"] = int(round(main_["cpu_hours"] + bg.get("cpu_hours", 0)))
    N["exEntriesK"] = f"{main_['entries'] / 1e3:.0f}"
    # cells x horizons passing (fine cells, the written definition)
    tot_c = tot_p = small_c = small_p = 0
    for i, m in enumerate(METRICS):
        rs = rows(main_, "fine", m)
        k = sum(r["pass"] for r in rs)
        key = "abcdef"[i]
        N[f"exCells{key}"], N[f"exPass{key}"] = len(rs), k
        N[f"exShare{key}"] = f"{100 * k / len(rs):.0f}" if rs else "--"
        tot_c, tot_p = tot_c + len(rs), tot_p + k
        small_c += sum(r["cell"][1] < 2 for r in rs)
        small_p += sum(r["pass"] and r["cell"][1] < 2 for r in rs)
    N["exCells"], N["exPass"], N["exFail"] = tot_c, tot_p, tot_c - tot_p
    N["exShare"] = f"{100 * tot_p / tot_c:.0f}"
    N["exShareSmall"] = f"{100 * small_p / small_c:.0f}"
    N["exMet"] = "met" if tot_p == tot_c else "not met"
    # direction of the M-EX-01 any failures
    f01 = [r for r in rows(main_, "fine", "M-EX-01 any") if not r["pass"]]
    N["exUnder"] = sum(r["sim"] < r["strict"] for r in f01)
    N["exOver"] = sum(r["sim"] > r["upper"] for r in f01)
    f01all = f01 + [r for r in rows(main_, "fine", "M-EX-01 full") if not r["pass"]]
    N["exZeroBand"] = sum(r["band"] == 0 for r in f01all)
    N["exFailZeroOf"] = len(f01all)
    # markouts by horizon
    for h, key in ((0.1, "a"), (60.0, "d")):
        rs = [r for r in rows(main_, "fine", "M-EX-05") if r["h"] == h]
        N[f"exMk{key}"] = f"{sum(r['pass'] for r in rs)}\\,/\\,{len(rs)}"
    # background alone vs selected, M-EX-01 any (fine)
    for arm, key in ((main_, "Sel"), (bg, "Bg")):
        rs = rows(arm, "fine", "M-EX-01 any")
        N[f"exAny{key}"] = f"{100 * sum(r['pass'] for r in rs) / len(rs):.0f}" if rs else "--"
    # naive rules: mean share of days passing the same rule, M-EX-01 any, fine cells
    a = rows(main_, "fine", "M-EX-01 any")
    N["exNvSim"] = f"{100 * np.mean([r['frac'] for r in a]):.0f}"
    for nv, key in (("touch", "Touch"), ("through", "Through"), ("mbp1", "MbpA"), ("mbp3", "MbpC")):
        N[f"exNv{key}"] = f"{100 * np.mean([r[f'{nv}_frac'] for r in a]):.0f}"
        N[f"exErr{key}"] = fmt(np.mean([abs(r[nv] - r["exact"]) for r in a]), 3)
    N["exErrSim"] = fmt(np.mean([abs(r["sim"] - r["exact"]) for r in a]), 3)
    # fill curves: join orders, coarse cells, mean over cells, by era
    curves = defaultdict(lambda: defaultdict(list))
    for r in rows(main_, "coarse", "M-EX-01 any"):
        if r["cell"][0] != 0:
            continue
        for k in ("strict", "exact", "upper", "sim", "touch"):
            curves[(r["era"], r["h"])][k].append(r[k])
    H = sorted({h for _, h in curves})
    C = {e: {k: np.array([np.mean(curves[(e, h)][k]) for h in H]) for k in ("strict", "exact", "upper", "sim", "touch")}
         for e in ("A", "C")}
    for e in ("A", "C"):
        for h, key in ((1.0, "One"), (60.0, "Sixty")):
            i = H.index(h)
            N[f"exFill{e}{key}Exact"] = fmt(C[e]["exact"][i])
            N[f"exFill{e}{key}Sim"] = fmt(C[e]["sim"][i])
            N[f"exFill{e}{key}Touch"] = fmt(C[e]["touch"][i])
    # latency: P(any fill <= 1 s), join, by latency, era C (sim and exact)
    lat = defaultdict(lambda: [[], []])
    for r in main_.get("latency", []):
        if r["h"] == 1.0:
            lat[(r["era"], r["latency_ns"])][0].append(r["exact"])
            lat[(r["era"], r["latency_ns"])][1].append(r["sim"])
    for e in ("A", "C"):
        for ns, key in ((0, "Zero"), (1_000_000, "Ms")):
            ex, si = lat[(e, ns)]
            N[f"exLat{e}{key}"] = fmt(np.mean(ex)) if ex else "--"
    # queue advance E[A(t_a + 10 s) / A(t_a)], coarse cells, mean over cells, by era
    for e in ("A", "C"):
        rs = [r for r in rows(main_, "coarse", "M-EX-04") if r["era"] == e]
        N[f"exAdv{e}Sim"] = fmt(np.nanmean([r["adv_sim"][2] for r in rs]))
        N[f"exAdv{e}Real"] = fmt(np.nanmean([r["adv_exact"][2] for r in rs]))
    N["exSource"] = str(src.relative_to(ROOT)) if src.is_relative_to(ROOT) else str(src)

    # ---------------------------------------------------------------- figure 1: fill curves
    fig, axs = plt.subplots(1, 2, figsize=(124 * MM, 56 * MM), sharey=True)
    for ax, e, title in ((axs[0], "A", "Era A (2019–2021)"), (axs[1], "C", "Era C (2025–2026)")):
        c = C[e]
        ax.fill_between(H, c["strict"], c["upper"], color=REPLAY, alpha=0.18, lw=0)
        ax.plot(H, c["exact"], color=REPLAY, lw=2, marker="o", ms=4.5, mec="white", mew=1.2, zorder=3)
        ax.plot(H, c["sim"], color=SIM, lw=2, marker="o", ms=4.5, mec="white", mew=1.2, zorder=4)
        ax.plot(H, c["touch"], color=TOUCH, lw=1.6, ls=(0, (3, 2)), marker="o", ms=4, mec="white", mew=1.0, zorder=2)
        ax.set_xscale("log")
        ax.set_xticks(H)
        ax.set_xticklabels([f"{h:g}" for h in H])
        ax.set_xlim(H[0] * 0.7, H[-1] * 1.4)
        ax.set_ylim(0, 1)
        ax.set_yticks([0, 0.25, 0.5, 0.75, 1.0])
        ax.grid(axis="y", color=GRID, lw=0.6)
        ax.set_axisbelow(True)
        for s in ("top", "right", "left"):
            ax.spines[s].set_visible(False)
        ax.set_title(title, loc="left", fontsize=8.5, color=INK, fontweight="medium", pad=4)
        ax.set_xlabel("horizon h after the order arrives (s)")
    axs[0].set_ylabel("P(any fill within h)")
    from matplotlib.lines import Line2D
    handles = [Line2D([], [], color=REPLAY, lw=2, marker="o", ms=4.5, mec="white", mew=1.2),
               Line2D([], [], color=SIM, lw=2, marker="o", ms=4.5, mec="white", mew=1.2),
               Line2D([], [], color=TOUCH, lw=1.6, ls=(0, (3, 2)), marker="o", ms=4, mec="white", mew=1.0)]
    fig.legend(handles, ["real replay (exact rule)", "simulation", "touch rule on the real replay"],
               loc="upper center", ncol=3, frameon=False, fontsize=7.5, handlelength=2.0, columnspacing=1.6,
               bbox_to_anchor=(0.54, 1.0))
    fig.subplots_adjust(left=0.1, right=0.98, bottom=0.2, top=0.8, wspace=0.18)
    fig.savefig(FIG / "fig_fill.pdf")
    plt.close(fig)

    # ---------------------------------------------------------------- figure 2: share passing by metric
    fig, ax = plt.subplots(figsize=(84 * MM, 50 * MM))
    shares = [100 * N[f"exPass{k}"] / N[f"exCells{k}"] for k in "abcdef"]
    labels = [MLABEL[m] for m in METRICS]
    y = np.arange(len(METRICS))[::-1]
    ax.barh(y, shares, height=0.56, color=REPLAY, zorder=2)
    for yi, s, k in zip(y, shares, "abcdef"):
        ax.text(s + 1.5, yi, f"{s:.0f} %  ({N[f'exPass{k}']}/{N[f'exCells{k}']})", va="center", fontsize=7, color=INK)
    ax.set_yticks(y)
    ax.set_yticklabels(labels, color=INK)
    ax.set_xlim(0, 100)
    ax.set_xticks([0, 25, 50, 75, 100])
    ax.set_xticklabels(["0", "25", "50", "75", "100 %"])
    ax.axvline(100, color=INK2, lw=0.8, ls=(0, (2, 2)))
    ax.grid(axis="x", color=GRID, lw=0.6)
    ax.set_axisbelow(True)
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.set_xlabel("share of cell × horizon tests passing")
    fig.subplots_adjust(left=0.37, right=0.9, bottom=0.21, top=0.97)
    fig.savefig(FIG / "fig_pass.pdf")
    plt.close(fig)

    # ---------------------------------------------------------------- numbers
    tex = ["% EXP-5 numbers (Stage 8 increment 6). Generated by make_assets.py from " + N["exSource"] + "; do not edit."]
    for k, v in N.items():
        if k == "exSource":
            continue
        if isinstance(v, (int, np.integer)) and not isinstance(v, bool) and v >= 1000:
            v = f"{int(v):,}".replace(",", "\\,")
        tex.append(f"\\newcommand{{\\{k}}}{{{v}}}")
    (ASSETS / "numbers_exp5.tex").write_text("\n".join(tex) + "\n")
    (ASSETS / "numbers_exp5.json").write_text(json.dumps(N, indent=1, default=str) + "\n")
    print(f"{len(N)} numbers from {N['exSource']}; {N['exDays']} stock-days; {N['exPass']}/{N['exCells']} pass")


if __name__ == "__main__":
    main()
