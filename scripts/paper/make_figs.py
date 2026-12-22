"""Figures of the paper, typeset by pdflatex in the paper's own font (Latin Modern) so that figure text matches the body.

    PATH=<TinyTeX>/bin/x86_64-linux:$PATH /home/s24124/venv/bin/python scripts/paper/make_figs.py [figure ...]

Reads paper/data, writes paper/figures/<name>.pdf (and a .png preview rendered from the pdf when pypdfium2 is found).
One colour per model across every figure: real data ink, ours blue, queue-reactive orange, Hawkes queue-reactive aqua,
Poisson and superseded variants grey (reference palette slots 1-3, the set that stays distinguishable under colour-vision
deficiency when all pairs are on screen)."""
import json, os, subprocess, sys
from pathlib import Path
import matplotlib; matplotlib.use('pgf')
import matplotlib.pyplot as plt, numpy as np
from matplotlib.lines import Line2D

D, O = Path('paper/data'), Path('paper/figures')
os.environ['TEXINPUTS'] = str(Path(__file__).parent / 'tex') + ':' + os.environ.get('TEXINPUTS', '')
INK, INK2, INK3, GRID, SPINE = '#1E2329', '#4F5964', '#8A939D', '#E4E8EC', '#AEB6BF'
OURS, QR, HQR, POI, OLD, BAND = '#257DE0', '#F47230', '#00B894', '#A3ABB4', '#A3ABB4', '#F3F5F7'
W = 6.38  # text width of the paper in inches: figures are drawn at print size, fonts are true sizes
plt.rcParams.update({
    'pgf.texsystem': 'pdflatex', 'pgf.rcfonts': False, 'font.family': 'serif',
    'pgf.preamble': r'\usepackage[T1]{fontenc}\usepackage{lmodern}\usepackage{amsmath}',
    'font.size': 8, 'axes.titlesize': 8, 'axes.labelsize': 8, 'xtick.labelsize': 7, 'ytick.labelsize': 7, 'legend.fontsize': 7,
    'axes.spines.top': False, 'axes.spines.right': False, 'axes.edgecolor': SPINE, 'axes.linewidth': .6, 'axes.labelcolor': INK2,
    'axes.titlelocation': 'left', 'axes.titlepad': 7, 'axes.titlecolor': INK, 'text.color': INK,
    'xtick.color': SPINE, 'ytick.color': SPINE, 'xtick.labelcolor': INK2, 'ytick.labelcolor': INK2,
    'xtick.major.size': 2.5, 'ytick.major.size': 2.5, 'xtick.major.width': .6, 'ytick.major.width': .6, 'xtick.minor.size': 0, 'ytick.minor.size': 0,
    'xtick.direction': 'out', 'ytick.direction': 'out', 'axes.grid': True, 'axes.grid.axis': 'y', 'grid.color': GRID, 'grid.linewidth': .45,
    'axes.axisbelow': True, 'legend.frameon': False, 'legend.handlelength': 1.6, 'legend.handletextpad': .5, 'legend.columnspacing': 1.4,
    'lines.solid_capstyle': 'round', 'savefig.dpi': 300})
load = lambda n: json.loads((D / n).read_text()) if (D / n).exists() else None
ERA = {'A': '2019--21', 'C': '2025--26'}


def save(f, n):
    f.savefig(O / f'{n}.pdf', bbox_inches='tight', pad_inches=.02); plt.close(f)
    try:  # preview for inspection, rendered from the pdf itself
        import pypdfium2 as P
        P.PdfDocument(str(O / f'{n}.pdf'))[0].render(scale=3).to_pil().save(O / f'{n}.png')
    except ImportError:
        subprocess.run(['/home/s24124/fin_cer/.venv/bin/python', '-c', f"import pypdfium2 as P; P.PdfDocument('{O}/{n}.pdf')[0].render(scale=3).to_pil().save('{O}/{n}.png')"], check=False)
    print(n)


def letter(a, k, title, dx=-.02):
    """panel letter in bold, title in regular weight, flush with the left edge of the axes' label area"""
    a.set_title(r'\textbf{' + k + r'}\quad ' + title, loc='left', x=dx, ha='left')


def logticks(a, ticks, axis='y'):
    lab = [(f'{t:g}' if t < 1e4 else f'{t:.0e}') for t in ticks]
    (a.set_yticks if axis == 'y' else a.set_xticks)(ticks); (a.set_yticklabels if axis == 'y' else a.set_xticklabels)(lab)
    (a.yaxis if axis == 'y' else a.xaxis).set_minor_locator(matplotlib.ticker.NullLocator())


def endlabel(a, x, y, s, c, dy=0, **k):
    a.annotate(s, (x, y), xytext=(4, dy), textcoords='offset points', va='center', ha='left', fontsize=7, color=INK, **k)
    a.plot([x], [y], 'o', ms=2.2, color=c, zorder=5, clip_on=False)


def endlabels(a, x, ys, texts, gap=8.5, dx=5):
    """labels at the right end of lines, pushed apart vertically so that none overlap (gap in points)"""
    f = a.figure; f.canvas.draw(); tr = a.transData; k = 72 / f.dpi
    P = np.array([tr.transform((x, y))[1] * k for y in ys]); o = np.argsort(P); Q = P.copy()
    for i in range(1, len(o)): Q[o[i]] = max(Q[o[i]], Q[o[i - 1]] + gap)
    sh = (Q[o].mean() - P[o].mean()) if len(o) > 1 else 0; Q -= max(0, min(sh, (Q - P).max() / 2))
    for i in range(1, len(o)): Q[o[i]] = max(Q[o[i]], Q[o[i - 1]] + gap)
    for y, t, p0, q in zip(ys, texts, P, Q): a.annotate(t, (x, y), xytext=(dx, q - p0), textcoords='offset points', va='center', ha='left', fontsize=7, color=INK)


# ---------------------------------------------------------------------------------------------------------------- figures
def forest():
    """headline: error of every baseline relative to ours on the sealed stocks (median over stocks, 95% interval)"""
    from matplotlib.transforms import blended_transform_factory as BT
    T, A = load('seal_tables.json'), load('addendum_seal.json')
    rows = [  # (group, label, source, key, fixed before the sealed run)
        ('Statistical', 'Poisson, order-level', T, 'm3qdrktv<m0', True),
        ('Statistical', 'Queue-reactive', T, 'm3qdrktv<m1', True),
        ('Statistical', 'Hawkes queue-reactive', A, 'm3qdrktv<m3', False),
        ('Neural', 'Recurrent network', T, 'm3qdrktv_hf<neural', True),
        ('Neural', 'Pretrained transformer', A, 'm3qdrktv_hf<tf', False),
        ('Agent-based', 'ABIDES as published', T, 'm3qdrktv_hf<abides_pub', False),
        ('Agent-based', 'ABIDES, best of 128 random draws', T, 'm3qdrktv_hf<abides', True),
        ('Agent-based', 'ABIDES, evolution strategy', A, 'm3qdrktv_hf<abides3', False),
        ('Later days, 16--18 Dec 2025', 'Queue-reactive', T, 'later m3qdrktv_ot<m1_ot', True)]
    R = [(g, l, src['tests'][k], pre) for g, l, src, k, pre in rows if src and k in src.get('tests', {}) and src['tests'][k].get('n', 0) >= 2]
    L, y = [], 0  # layout: a header line per group, one line per comparison
    for i, (g, l, t, pre) in enumerate(R):
        if i == 0 or g != R[i - 1][0]:
            y += .5 if i else 0; L.append(('h', g, -y)); y += 1
        L.append(('r', (l, t, pre), -y)); y += 1
    f = plt.figure(figsize=(W, .2 * y + .62)); a = f.add_axes([.335, .62 / (.2 * y + .62), .47, .2 * y / (.2 * y + .62)])
    tf = BT(f.transFigure, a.transData); hi = max(1 / t['ci'][0] for g, l, t, p in R)
    for kind, v, yy in L:
        if kind == 'h':
            a.text(.004, yy, v, transform=tf, ha='left', va='center', fontsize=7.2, color=INK3, style='italic'); continue
        l, t, pre = v; r, lo, up = 1 / t['ratio'], 1 / t['ci'][1], 1 / t['ci'][0]
        a.text(.022, yy, l, transform=tf, ha='left', va='center', fontsize=7.6, color=INK)
        a.plot([lo, up], [yy, yy], color=OURS, lw=1.3, solid_capstyle='butt', zorder=3)
        a.plot([r], [yy], 'o', ms=5, color=OURS if pre else 'white', markeredgecolor=OURS, markeredgewidth=1.1, zorder=4)
        a.text(.835, yy, f"{t['wins']}/{t['n']}", transform=tf, ha='right', va='center', fontsize=7.2, color=INK)
        a.text(.928, yy, f"{r:.1f}" + r'$\times$', transform=tf, ha='right', va='center', fontsize=7.2, color=INK)
        p = t['p']; a.text(.997, yy, '$<0.001$' if p < 1e-3 else f'${p:.3f}$', transform=tf, ha='right', va='center', fontsize=7.2, color=INK2)
    top = .95
    for x, s in ((.835, 'stocks better'), (.928, 'ratio'), (.997, '$p$')): a.text(x, top, s, transform=tf, ha='right', va='bottom', fontsize=6.8, color=INK3)
    a.set_xscale('log'); a.set_xlim(.75, hi * 1.3); a.axvline(1, color=INK2, lw=.7, ls=(0, (2, 2)), zorder=2)
    a.text(1, top, 'equal error', ha='center', va='bottom', fontsize=6.8, color=INK3)
    logticks(a, [t for t in (1, 2, 5, 10, 20, 50, 100) if t <= hi * 1.3], 'x'); a.grid(axis='x', visible=True); a.grid(axis='y', visible=False)
    a.set_yticks([]); a.set_ylim(-y + .4, top); a.spines['left'].set_visible(False)
    a.set_xlabel(r'baseline error\,/\,our error (median over stocks, 95\% interval)')
    f.legend([Line2D([], [], marker='o', ls='', ms=5, color=OURS), Line2D([], [], marker='o', ls='', ms=5, markerfacecolor='white', markeredgecolor=OURS)],
             ['pre-registered test', 'not pre-registered (added after the sealed run, or reported alongside)'], loc='lower left', bbox_to_anchor=(.0, 0), ncol=1, fontsize=6.8, borderaxespad=0)
    save(f, 'forest')


def spread():
    R = load('fig_data.json')['spread']; f, ax = plt.subplots(1, 3, figsize=(W, 1.95), sharey=True)
    for a, k, (s, d, t) in zip(ax, 'abc', (('AMZN', '2019-08-30', 'AMZN, 30 Aug 2019'), ('GOOG', '2019-10-18', 'GOOG, 18 Oct 2019'), ('COST', '2026-05-15', 'COST, 15 May 2026'))):
        x = lambda p: 9.75 + (np.arange(len(p)) + .5) / 60
        for kk in (1, 2, 3):
            p = R[f'm3qdrkt/{s}/{d}/{kk}']; a.plot(x(p), p, color=OLD, lw=.75, zorder=1)
        for kk in (1, 2, 3):
            p = R[f'm3qdrktv/{s}/{d}/{kk}']; a.plot(x(p), p, color=OURS, lw=.55, alpha=.8, zorder=2)
        p = R[f'real/{s}/{d}']; a.plot(x(p), p, color=INK, lw=1.0, zorder=3)
        a.set_yscale('log'); letter(a, k, t); a.set_xticks([10, 12, 14]); a.set_xticklabels(['10:00', '12:00', '14:00']); a.set_xlim(9.75, 15.75)
    logticks(ax[0], [1, 10, 100, 1000, 10000]); ax[0].set_yticklabels(['1', '10', '100', '$10^3$', '$10^4$']); ax[0].set_ylabel('spread (ticks, 1-min median)')
    h = [Line2D([], [], color=INK, lw=1.0), Line2D([], [], color=OURS, lw=1.0), Line2D([], [], color=OLD, lw=1.0)]
    f.legend(h, ['real day', 'ours, three runs', 'before the wide-spread repair, three runs'], loc='lower center', ncol=3, bbox_to_anchor=(.5, .97))
    f.tight_layout(w_pad=.8); save(f, 'spread')


def place():
    """real data: where limit orders arrive inside a wide spread"""
    P = load('fig_data.json')['place']; B = ['5-10', '10-20', '20-35', '35-50', '50-75', '75-100', '100-150', '150-250']; X = np.array([7, 14, 27, 42, 61, 87, 122, 193])
    f, ax = plt.subplots(1, 2, figsize=(W, 1.95)); Y = {0: [], 1: []}
    for k, H in P.items():
        y0, y1, xs = [], [], []
        for b, u in zip(B, X):
            t, i, one, h = H[b]
            if i < 500: y0.append(np.nan); y1.append(np.nan); continue
            h = np.array(h); cs = np.cumsum(h) / h.sum(); y0.append(np.interp(.5, np.r_[0, cs], np.linspace(0, 1, 21))); y1.append(i / t)
        for j, y in ((0, y0), (1, y1)):
            ax[j].plot(X, y, color='#B9C3CE', lw=.7, zorder=1); Y[j].append(y)
    for j, a in enumerate(ax):
        m = np.nanmedian(np.array(Y[j], float), 0); ok = np.isfinite(m)
        a.plot(X[ok], m[ok], color=OURS, lw=1.6, marker='o', ms=3.2, markeredgecolor='white', markeredgewidth=.5, zorder=3)
        a.set_xscale('log'); logticks(a, [7, 14, 27, 61, 122], 'x'); a.set_xlabel('spread when the order arrives (ticks)'); a.set_ylim(0, None); a.set_xlim(6, 230)
        a.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f'{100 * v:.0f}\\%'))
    LG = ([Line2D([], [], color='#B9C3CE', lw=.8), Line2D([], [], color=OURS, lw=1.6, marker='o', ms=3.2, markeredgecolor='white', markeredgewidth=.5)], ['one stock-era (seven in all, real data)', 'median over the seven'])
    letter(ax[0], 'a', 'Median price improvement, as a share of the spread'); letter(ax[1], 'b', 'Share of limit orders placed inside the spread')
    f.tight_layout(w_pad=1.6, rect=(0, .09, 1, 1)); f.legend(*LG, loc='lower center', ncol=2, bbox_to_anchor=(.5, 0)); save(f, 'place')


def jstock(src, name):
    """error of every stock-era: ours against the two queue-reactive baselines (Poisson is in the summary figure and the tables)"""
    T = load(src); A = load(src.replace('seal_tables', 'addendum_seal').replace('dev_tables', 'addendum_dev'))
    if not T: return
    hq = {(r['sym'], r['era']): r['J'].get('m3') for r in (A or {}).get('rows', [])}
    R = sorted([r for r in T['rows'] if 'm3qdrktv' in r['J'] and 'm1' in r['J'] and r['sym'] != 'BKNG'], key=lambda r: r['J']['m3qdrktv'])
    for r in R: r['J']['m3'] = hq.get((r['sym'], r['era']))
    f, a = plt.subplots(figsize=(W, 2.35)); x = np.arange(len(R)); CL = 300
    S = [('m1', QR, 'queue-reactive', 'D', 11), ('m3', HQR, 'Hawkes queue-reactive', 's', 11), ('m3qdrktv', OURS, 'ours', 'o', 17)]
    S = [s for s in S if any(r['J'].get(s[0]) is not None for r in R)]
    a.axhspan(.5, 2, color=BAND, zorder=0, lw=0); a.axhline(2, color=INK2, lw=.6, ls=(0, (2, 2)), zorder=1)
    best = np.array([min([r['J'][m] for m, *_ in S if m != 'm3qdrktv' and r['J'].get(m) is not None] or [np.nan]) for r in R]); ours = np.array([r['J']['m3qdrktv'] for r in R])
    a.vlines(x, np.minimum(ours, CL), np.minimum(best, CL), color='#CDD4DB', lw=.7, zorder=1)
    for m, c, l, mk, s in S:
        y = np.array([np.nan if r['J'].get(m) is None else r['J'][m] for r in R]); o = y > CL
        a.scatter(x[~o], y[~o], s=s, color=c, marker=mk, zorder=3 if m != 'm3qdrktv' else 4, edgecolor='white', linewidth=.35, label=l)
        a.scatter(x[o], np.full(o.sum(), CL), s=s + 6, color=c, marker='^', zorder=4 if m != 'm3qdrktv' else 5, clip_on=False, edgecolor='white', linewidth=.35)
    a.set_yscale('log'); a.set_ylim(.85, CL); logticks(a, [1, 2, 5, 10, 20, 50, 100, 300]); a.set_xlim(-.8, len(R) - .2)
    a.text(len(R) - .6, 1.9, 'expected error of another real day', fontsize=6.6, color=INK2, va='top', ha='right')
    a.set_xticks(x); a.set_xticklabels([f"{r['sym']}\\,{'19' if r['era'] == 'A' else '25'}" for r in R], rotation=90, fontsize=5.8); a.tick_params(axis='x', length=0, pad=2)
    a.grid(axis='x', visible=False); a.set_ylabel('error $J$ (log scale)')
    h, l = a.get_legend_handles_labels(); h.append(Line2D([], [], marker='^', ls='', ms=4.2, color=INK3)); l.append('above 300 (drawn at the top)')
    a.legend(h, l, loc='lower left', bbox_to_anchor=(0, 1.0), ncol=len(h), markerscale=1.1, handletextpad=.2); save(f, name)


def bystat(src, name):
    T = load(src); A = load(src.replace('seal_tables', 'addendum_seal').replace('dev_tables', 'addendum_dev'))
    if not T: return
    N = ['limit orders, buy', 'limit orders, sell', 'cancellations, buy', 'cancellations, sell', 'market orders, buy', 'market orders, sell',
         'best bid size', 'best ask size', 'mean spread', 'sign memory, lag 1', 'sign memory, lag 10', 'price changes', 'volatility']
    G = [(0, 6, 'order flow'), (6, 9, 'book'), (9, 13, 'prices and signs')]
    R = [r for r in T['rows'] if r['sym'] != 'BKNG']; Z = {}
    for m in ('m0', 'm1', 'm3qdrktv'): Z[m] = np.array([r['z2'][m] for r in R if m in r['z2']])
    if A: Z['m3'] = np.array([r['z2']['m3'] for r in A['rows'] if 'm3' in r.get('z2', {}) and r['sym'] != 'BKNG'])
    y = np.zeros(13); yy = 0
    for i in range(13):
        if i in (6, 9): yy += .7
        y[i] = -yy; yy += 1
    f, a = plt.subplots(figsize=(4.4, 3.0))
    a.axvspan(.05, 2 ** .5, color=BAND, zorder=0, lw=0); a.axvline(2 ** .5, color=INK2, lw=.6, ls=(0, (2, 2)))
    S = [(m, c, l, mk, s) for m, c, l, mk, s in (('m0', POI, 'Poisson', 's', 13), ('m1', QR, 'queue-reactive', 'D', 13), ('m3', HQR, 'Hawkes queue-reactive', '^', 16), ('m3qdrktv', OURS, 'ours', 'o', 22)) if m in Z and len(Z[m])]
    V = {m: np.sqrt(np.median(Z[m], 0)) for m, *_ in S}
    lo, hi = np.min([V[m] for m in V], 0), np.max([V[m] for m in V], 0); a.hlines(y, lo, hi, color='#CDD4DB', lw=.7, zorder=1)
    for m, c, l, mk, s in S: a.scatter(V[m], y, color=c, s=s, marker=mk, label=l, zorder=3 if m != 'm3qdrktv' else 4, edgecolor='white', linewidth=.35)
    a.set_xscale('log'); logticks(a, [.5, 1, 2, 5, 10, 20], 'x'); a.set_xlim(.3, max(30, hi.max() * 1.3)); a.grid(axis='x', visible=True); a.grid(axis='y', visible=False)
    a.set_yticks(y); a.set_yticklabels(N); a.tick_params(axis='y', length=0, labelcolor=INK); a.spines['left'].set_visible(False); a.set_ylim(y.min() - .8, .8)
    for s0, s1, g in G: a.text(-.62, y[s0] + .55, g, transform=a.get_yaxis_transform(), fontsize=6.8, color=INK3, style='italic', ha='left')
    a.text(2 ** .5 * .95, y.min() - .6, 'another real day', fontsize=6.5, color=INK2, ha='right', va='bottom')
    a.set_xlabel('typical distance from the real day (day-to-day deviations, log scale)'); a.legend(loc='lower left', bbox_to_anchor=(-.02, 1.0), ncol=len(S), handletextpad=.1, columnspacing=1.0)
    save(f, name)


def costly(src='seal'):
    """the eight stocks of the costly comparisons: ours (half fits) against the first and the stronger neural and agent-based baseline.
    Stronger baselines in dark ink, the pre-registered ones hollow grey; a cross at the right edge marks a stock-era the baseline
    could not finish (a test run incomplete), which drops it from that comparison."""
    T, A = load(f'{src}_tables.json'), load(f'addendum_{src}.json')
    if not T or not A: return
    J = {(r['sym'], r['era']): dict(r['J']) for r in T['rows']}
    for r in A['rows']:
        if (r['sym'], r['era']) in J: J[(r['sym'], r['era'])].update({k: v for k, v in r['J'].items() if k in ('tf', 'abides3')})
    R = sorted([k for k, v in J.items() if 'm3qdrktv_hf' in v], key=lambda k: -J[k]['m3qdrktv_hf']); y = np.arange(len(R)); CL, LO = 1000, .7
    f, ax = plt.subplots(1, 2, figsize=(W, .17 * len(R) + 1.0), sharey=True)
    for a, k, (t, new, old, ln, lo_) in zip(ax, 'ab', (('Neural: transformer and recurrent network', 'tf', 'neural', 'pretrained transformer', 'recurrent network'),
                                                      ('ABIDES: evolution strategy and random search', 'abides3', 'abides', 'tuned by evolution strategy', 'best of 128 random draws'))):
        a.axvspan(LO, 2, color=BAND, zorder=0, lw=0); a.axvline(2, color=INK2, lw=.6, ls=(0, (2, 2)), zorder=1)
        g = lambda m: np.array([J[q].get(m, np.nan) for q in R], float); o, n, b = g('m3qdrktv_hf'), g(new), g(old)
        a.hlines(y, np.minimum(o, CL), np.minimum(np.where(np.isfinite(n), n, o), CL), color='#CDD4DB', lw=.8, zorder=1)
        for v, kw in ((b, dict(s=16, facecolor='white', edgecolor=INK3, linewidth=.7, zorder=2)), (n, dict(s=17, color=INK, edgecolor='white', linewidth=.35, zorder=3))):
            ok = v <= CL; a.scatter(v[ok], y[ok], marker='o' if v is b else 'D', clip_on=False, **kw)
            a.scatter(np.full((~ok & np.isfinite(v)).sum(), CL), y[~ok & np.isfinite(v)], marker='>', clip_on=False, **dict(kw, s=kw['s'] + 4))
        a.scatter(o, y, s=20, color=OURS, edgecolor='white', linewidth=.35, zorder=4)
        miss = ~np.isfinite(n) & (len(A['rows']) > 0)
        if new in {m for r in A['rows'] for m in r['J']}: a.scatter(np.full(miss.sum(), CL), y[miss], marker='x', s=14, color=INK, linewidth=.8, zorder=3, clip_on=False)
        a.set_xscale('log'); a.set_xlim(LO, CL); logticks(a, [1, 2, 10, 100, 1000], 'x'); a.grid(axis='x', visible=True); a.grid(axis='y', visible=False)
        a.set_xlabel('error $J$ (log scale)'); letter(a, k, t); a.spines['left'].set_visible(False); a.tick_params(axis='y', length=0, labelcolor=INK)
    ax[0].set_yticks(y); ax[0].set_yticklabels([f"{s} {ERA[e]}" for s, e in R]); ax[0].set_ylim(-.7, len(R) - .3)
    h = [Line2D([], [], marker='o', ls='', ms=4.6, color=OURS, markeredgecolor='white', markeredgewidth=.35),
         Line2D([], [], marker='D', ls='', ms=4.0, color=INK, markeredgecolor='white', markeredgewidth=.35),
         Line2D([], [], marker='o', ls='', ms=4.2, markerfacecolor='white', markeredgecolor=INK3, markeredgewidth=.7),
         Line2D([], [], marker='>', ls='', ms=4.2, color=INK3), Line2D([], [], marker='x', ls='', ms=4.2, color=INK, markeredgewidth=.8)]
    L = ['ours (half fits)', 'stronger baseline (added after the sealed run)', 'pre-registered baseline', 'above 1000', 'incomplete test run']
    f.tight_layout(w_pad=1.5, rect=(0, .065, 1, 1)); f.legend(h, L, loc='lower center', bbox_to_anchor=(.5, 0), ncol=5, handletextpad=.2, columnspacing=1.1, fontsize=6.6)
    save(f, f'costly_{src}' if src != 'seal' else 'costly')


def impact():
    V, M = load('probe_v.json'), load('probe_m.json'); f, ax = plt.subplots(1, 2, figsize=(W, 2.1)); K = sorted(V['by_phi'], key=float)
    x = np.geomspace(1e-4, 1e-2, 20); ax[0].plot(x, x ** .5, color=INK, lw=.9, ls=(0, (3, 2)), zorder=2)
    E0, E1 = [], []
    for R, c, l in ((M, OLD, 'price memory'), (V, OURS, 'ours')):
        xx = np.array([float(k) for k in K]); yv = np.array([R['by_phi'][k]['I_end'] for k in K]); e = np.array([R['by_phi'][k]['I_end_se'] for k in K])
        ax[0].errorbar(xx, yv, yerr=1.96 * e, color=c, lw=1.4, marker='o', ms=3.2, markeredgecolor='white', markeredgewidth=.5, elinewidth=.7, capsize=0, zorder=3)
        m = np.array(R['by_phi'][K[-1]]['mean_curve']); t = np.arange(len(m)) * .5; ax[1].plot(t, m, color=c, lw=1.4)
        E0.append((xx[-1], yv[-1], l)); E1.append((t[-1], m[-1], l))
    ax[0].set_xscale('log'); ax[0].set_yscale('log'); ax[0].set_ylim(3e-3, 1.2); ax[0].set_xlim(8e-5, 3.5e-2); logticks(ax[0], [1e-4, 1e-3, 1e-2], 'x'); logticks(ax[0], [.01, .1, 1])
    ax[0].set_xticklabels(['0.01\\%', '0.1\\%', '1\\%']); ax[0].set_xlabel(r'order size / daily volume, $\varphi$'); ax[0].set_ylabel('price move / daily volatility')
    ax[0].annotate(r'$\sqrt{\varphi}$, empirical scale', (3e-3, 3e-3 ** .5), xytext=(2, -9), textcoords='offset points', fontsize=7, color=INK, ha='left')
    ax[1].axvspan(0, 30, color=BAND, zorder=0, lw=0); ax[1].text(13, .97, 'child orders sent', fontsize=6.8, color=INK2, ha='center', va='top', transform=ax[1].get_xaxis_transform())
    ax[1].set_xlabel('minutes from the first child order'); ax[1].set_ylim(0, None); ax[1].set_xlim(0, E1[0][0] * 1.32)
    letter(ax[0], 'a', 'Impact at the end of execution'); letter(ax[1], 'b', r'Price path for $\varphi=1\%$')
    f.tight_layout(w_pad=2.2)
    endlabels(ax[0], E0[0][0], [e[1] for e in E0], [e[2] for e in E0]); endlabels(ax[1], E1[0][0], [e[1] for e in E1], [e[2] for e in E1])
    save(f, 'impact')


def flowresp():
    """price response to ordinary signed market-order flow: regression slope by horizon, median and quartiles over stock-eras"""
    f, ax = plt.subplots(1, 2, figsize=(W, 2.05), sharey=True); H = (60, 300, 1800); x = np.log10(H); LB = []
    for a, k, (src, t) in zip(ax, 'ab', (('dev', 'Development stocks'), ('seal', 'Sealed stocks'))):
        R = load(f'flow_{src}.json')
        if not R: continue
        ix = {(r['sym'], r['era'], r['model'], r['T']): r for r in R}; E = []
        for m, c, l in (('m1', QR, 'queue-reactive'), ('m3qdrktv', OURS, 'ours'), ('real', INK, 'real days')):
            Q = [np.array([ix[(s, e, m, T)]['slope'] for (s, e, mm, tt) in ix if mm == 'real' and tt == T and s != 'BKNG']) for T in H]
            md = [np.median(q) for q in Q]
            a.fill_between(x, [np.quantile(q, .25) for q in Q], [np.quantile(q, .75) for q in Q], color=c, alpha=.10 if m == 'real' else .13, lw=0)
            a.plot(x, md, color=c, lw=1.5, marker='o', ms=3.2, markeredgecolor='white', markeredgewidth=.5, zorder=3)
            E.append((md[-1], l))
        a.set_xticks(x); a.set_xticklabels(['1 min', '5 min', '30 min']); letter(a, k, t); a.set_xlabel('horizon'); a.set_ylim(0, None); a.set_xlim(x[0] - .12, x[-1] + .55)
        a.spines['bottom'].set_bounds(x[0], x[-1]); LB.append((a, E))
    ax[0].set_ylabel('return per unit of signed flow'); f.tight_layout(w_pad=1.2)
    for a, E in LB: endlabels(a, x[-1], [e[0] for e in E], [e[1] for e in E])
    save(f, 'flowresp')


if __name__ == '__main__':
    for g in sys.argv[1:] or ['forest', 'spread', 'place', "jstock('dev_tables.json','jstock_dev')", "jstock('seal_tables.json','jstock_seal')",
                              "bystat('dev_tables.json','bystat_dev')", "bystat('seal_tables.json','bystat_seal')", 'impact', 'flowresp']:
        try: eval(g if '(' in g else g + '()')
        except Exception as e: print(g, 'skipped', repr(e)[:300])
