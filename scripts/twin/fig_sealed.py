"""Summary figure of the live twin's sealed test against development (numbers from reports/live_twin.md).

    /home/s24124/venv/bin/python scripts/twin/fig_sealed.py      -> reports/figures/live_twin_sealed.{pdf,png}

Each row: a difference with its 95 % interval over stock-eras; development (blue) and sealed (orange). Lower is
better in every panel. Panels have their own scales (different units), so they are small multiples, not one axis."""
from pathlib import Path
import matplotlib; matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D

INK, INK2, GRID, SPINE = '#1E2329', '#4F5964', '#E4E8EC', '#AEB6BF'
DEV, SEAL = '#257DE0', '#F47230'
plt.rcParams.update({
    'font.family': 'serif', 'font.size': 8, 'axes.titlesize': 8, 'axes.labelsize': 7.5, 'xtick.labelsize': 7, 'ytick.labelsize': 7.5,
    'axes.spines.top': False, 'axes.spines.right': False, 'axes.spines.left': False, 'axes.edgecolor': SPINE, 'axes.linewidth': .6,
    'axes.labelcolor': INK2, 'axes.titlelocation': 'left', 'axes.titlecolor': INK, 'text.color': INK,
    'xtick.color': SPINE, 'ytick.color': SPINE, 'xtick.labelcolor': INK2, 'ytick.labelcolor': INK,
    'xtick.major.size': 2.5, 'ytick.major.size': 0, 'xtick.major.width': .6, 'axes.grid': True, 'axes.grid.axis': 'x',
    'grid.color': GRID, 'grid.linewidth': .45, 'axes.axisbelow': True, 'legend.frameon': False, 'savefig.dpi': 300})

# (label, development (est, lo, hi) or None, sealed (est, lo, hi))
PANELS = [
    ('a', 'Forecast of the next half hour', r'difference in mean $z^2$', [
        ('book statistics, vs static', (-0.35, -0.66, -0.06), (-3.33, -7.18, -0.59)),
        ('untargeted statistics, vs static', (0.28, -0.02, 0.64), (0.62, 0.28, 1.02)),
        ('all 13 statistics, vs static', (-0.24, -0.53, 0.06), (-2.17, -4.32, -0.63)),
        ('all 13 statistics, vs persistence', (1.60, 1.17, 2.07), (1.12, 0.11, 1.93))]),
    ('b', 'Passive fills, twin vs static', 'difference in fill-share error', [
        ('filled within 1 s', (0.032, -0.002, 0.080), (0.005, 0.0003, 0.011)),
        ('filled within 10 s', (-0.011, -0.063, 0.039), (0.023, -0.002, 0.052)),
        ('filled within 60 s', (-0.022, -0.046, -0.004), (0.016, -0.006, 0.042))]),
    ('c', 'Scenarios, scenario vs twin', r'difference in mean $z^2$', [
        ('volatile', (-0.04, -0.45, 0.28), (-0.01, -0.12, 0.09)),
        ('thin', (0.08, -0.05, 0.23), (0.13, 0.04, 0.21)),
        ('wide', (0.10, 0.02, 0.20), (0.09, -0.01, 0.21)),
        ('busy', (-0.08, -0.40, 0.08), (0.08, -0.04, 0.21)),
        ('quiet', (-0.33, -0.54, -0.15), (0.28, -0.30, 1.54))]),
]

f, axes = plt.subplots(3, 1, figsize=(6.38, 5.0), gridspec_kw={'height_ratios': [4, 3, 5], 'hspace': .85})
for a, (k, title, xlabel, rows) in zip(axes, PANELS):
    n = len(rows)
    for i, (lab, dev, seal) in enumerate(rows):
        y = n - 1 - i
        for (e, lo, hi), c, dy in ((dev, DEV, .14), (seal, SEAL, -.14)):
            a.plot([lo, hi], [y + dy] * 2, color=c, lw=1.4, solid_capstyle='round', zorder=3)
            a.plot([e], [y + dy], 'o', ms=4.2, color=c, mec='white', mew=.8, zorder=4)
    a.axvline(0, color=INK2, lw=.7, zorder=2)
    a.set_yticks(range(n)); a.set_yticklabels([r[0] for r in rows][::-1]); a.set_ylim(-.6, n - .4)
    a.set_xlabel(xlabel + r'  (left of 0: better)')
    a.set_title(r'$\bf{' + k + r'}$   ' + title, x=-.43 if k == 'a' else -.43, ha='left')
axes[0].legend(handles=[Line2D([], [], color=DEV, marker='o', lw=1.4, ms=4.2, mec='white', label='development'),
                        Line2D([], [], color=SEAL, marker='o', lw=1.4, ms=4.2, mec='white', label='sealed test')],
               loc='lower right', bbox_to_anchor=(1, 1.02), ncol=2, handlelength=1.8)
out = Path('reports/figures'); out.mkdir(parents=True, exist_ok=True)
for ext in ('pdf', 'png'):
    f.savefig(out / f'live_twin_sealed.{ext}', bbox_inches='tight', pad_inches=.03)
print('written', out / 'live_twin_sealed.pdf')
