"""Fill numbers and figure of the talk after queue-sized market orders (Stage 8 increment 8, EXP-5 rerun).

Reads the increment-6 results (runs/stage8_inc6/exp5_results.json.gz) and the rerun (runs/stage8_inc8/exp5_results.json)
and writes
  assets/numbers_m7.tex     macros \\mq...: the same quantities as numbers_exp5.tex (\\ex...) for the rerun
  figures/fig_fill_m7.pdf   P(any fill within h) of join orders: real queue (exact replay, strict-upper band), the
                            simulation before (increment 6) and with queue-sized market orders (increment 8)
Same definitions as make_assets.py (fine cells for the pass shares; coarse join cells, mean over cells, for the curves).
Run with /home/s24124/venv/bin/python make_assets_m7.py
"""

from __future__ import annotations

from collections import defaultdict

import numpy as np

import figstyle as fs
from figstyle import INK, INK2, MM, REAL as REPLAY, SIM, BG, plt
from make_assets import ASSETS, FIG, METRICS, ROOT, fmt, load, rows


def curves(arm):
    cv = defaultdict(lambda: defaultdict(list))
    for r in rows(arm, "coarse", "M-EX-01 any"):
        if r["cell"][0] != 0:
            continue
        for k in ("strict", "exact", "upper", "sim"):
            cv[(r["era"], r["h"])][k].append(r[k])
    H = sorted({h for _, h in cv})
    return H, {e: {k: np.array([np.mean(cv[(e, h)][k]) for h in H]) for k in ("strict", "exact", "upper", "sim")}
               for e in ("A", "C")}


def numbers(main_):
    N = {}
    tot_c = tot_p = 0
    for i, m in enumerate(METRICS):
        rs = rows(main_, "fine", m)
        k = sum(r["pass"] for r in rs)
        key = "abcdef"[i]
        N[f"mqCells{key}"], N[f"mqPass{key}"] = len(rs), k
        N[f"mqShare{key}"] = f"{100 * k / len(rs):.0f}"
        tot_c, tot_p = tot_c + len(rs), tot_p + k
    N["mqCells"], N["mqPass"], N["mqShare"] = tot_c, tot_p, f"{100 * tot_p / tot_c:.0f}"
    f01 = [r for r in rows(main_, "fine", "M-EX-01 any") if not r["pass"]]
    N["mqUnder"] = sum(r["sim"] < r["strict"] for r in f01)
    N["mqOver"] = sum(r["sim"] > r["upper"] for r in f01)
    N["mqDays"] = main_["stock_days"]
    N["mqRunsM"] = fmt(main_["runs"] / 1e6, 1)
    return N


def main():
    r6, _ = load(None)
    r8, src = load(ROOT / "runs/stage8_inc8/exp5_results.json")
    m6, m8 = r6["arms"]["main"], r8["arms"]["main"]
    N = numbers(m8)
    H, C6 = curves(m6)
    H8, C8 = curves(m8)
    assert H == H8
    for e in ("A", "C"):
        i = H.index(1.0)
        N[f"mqFill{e}OneSim"] = fmt(C8[e]["sim"][i])
        N[f"mqFill{e}OneExact"] = fmt(C8[e]["exact"][i])
        N[f"mqFill{e}OneBefore"] = fmt(C6[e]["sim"][i])
        gap6 = C6[e]["exact"][i] - C6[e]["sim"][i]
        gap8 = C8[e]["exact"][i] - C8[e]["sim"][i]
        N[f"mqGapClosed{e}"] = f"{100 * (1 - gap8 / gap6):.0f}"
    # failing fill-probability cells before: under / over (increment 6), for the slide
    f01 = [r for r in rows(m6, "fine", "M-EX-01 any") if not r["pass"]]
    N["mqUnderBefore"] = sum(r["sim"] < r["strict"] for r in f01)
    N["mqOverBefore"] = sum(r["sim"] > r["upper"] for r in f01)

    fig, axs = plt.subplots(1, 2, figsize=(118 * MM, 54 * MM), sharey=True)
    for ax, e, title in ((axs[0], "A", "Era A · 2019–21"), (axs[1], "C", "Era C · 2025–26")):
        a, b = C6[e], C8[e]
        ax.fill_between(H, b["strict"], b["upper"], color=REPLAY, alpha=0.18, lw=0, zorder=2)
        ax.plot(H, b["exact"], color=REPLAY, lw=1.8, marker="o", ms=4.6, mec="white", mew=1.0, zorder=4)
        ax.plot(H, a["sim"], color=BG, lw=1.4, ls=(0, (3, 2)), marker="s", ms=3.8, mec="white", mew=0.8, zorder=3)
        ax.plot(H, b["sim"], color=SIM, lw=1.8, marker="o", ms=4.6, mec="white", mew=1.0, zorder=5)
        ax.set_xscale("log")
        ax.set_xlim(H[0] * 0.75, H[-1] * 1.35)
        ax.set_ylim(0, 1)
        ax.set_xticks(H)
        ax.set_xticklabels([f"{h:g}" for h in H])
        ax.set_yticks([0, 0.25, 0.5, 0.75, 1.0])
        ax.set_yticklabels(["0", ".25", ".50", ".75", "1"])
        fs.style(ax)
        fs.tag(ax, title)
        i1 = list(H).index(1.0)
        ax.axvline(1.0, color=fs.INK3, lw=0.7, ls=(0, (1, 1.6)), zorder=3)
        ax.text(0.105, 0.745, "within 1 s", fontsize=6, fontfamily=fs.MONO, color=INK2, va="center")
        for yy, col, v, lab, mk in ((0.665, REPLAY, b["exact"][i1], "real", "o"), (0.585, SIM, b["sim"][i1], "now", "o"),
                                    (0.505, BG, a["sim"][i1], "before", "s")):
            ax.plot(0.118, yy, mk, ms=4.4, color=col, mec="white", mew=1.0, zorder=6)
            ax.text(0.15, yy, f"{v:.2f} {lab}", fontsize=6.8, fontfamily=fs.MONO, color=INK, va="center")
        ax.set_xlabel("seconds after the order arrives")
    axs[0].set_ylabel("share filled within h")
    fs.legend_row(fig, [fs.line_key(REPLAY), fs.line_key(BG, ls=(0, (3, 2)), marker="s", lw=1.4, ms=3.8),
                        fs.line_key(SIM)],
                  ["real queue (replay)", "simulation before", "with queue-sized market orders"], y=1.0)
    fig.subplots_adjust(left=0.085, right=0.985, bottom=0.19, top=0.80, wspace=0.08)
    fig.savefig(FIG / "fig_fill_m7.pdf")
    plt.close(fig)

    tex = ["% Fill numbers after queue-sized market orders (Stage 8 increment 8). Generated by make_assets_m7.py from "
           "runs/stage8_inc8/exp5_results.json; do not edit."]
    for k, v in N.items():
        if isinstance(v, (int, np.integer)) and not isinstance(v, bool) and v >= 1000:
            v = f"{int(v):,}".replace(",", "\\,")
        tex.append(f"\\newcommand{{\\{k}}}{{{v}}}")
    (ASSETS / "numbers_m7.tex").write_text("\n".join(tex) + "\n")
    print(f"{len(N)} numbers; {N['mqPass']}/{N['mqCells']} pass ({N['mqShare']} %); "
          f"1 s era A {N['mqFillAOneBefore']} -> {N['mqFillAOneSim']} (real {N['mqFillAOneExact']}), "
          f"gap closed A {N['mqGapClosedA']} %, C {N['mqGapClosedC']} %; under/over {N['mqUnder']}/{N['mqOver']}")


if __name__ == "__main__":
    main()
