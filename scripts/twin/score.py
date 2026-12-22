"""Score the forecasts of the next 30 minutes (live intraday twin, steps 3-4).

    score.py HEADROOM.json FCDIR[,FCDIR2...] [OUT.json]     (arms of the same window in several directories are merged)

For window k of stock-day (s, d), z = (forecast - real) / sd_k, sd_k the across-day standard deviation of window k in the
stock-era; J = mean of z^2 over the 13 statistics (another real day: 2 in expectation, as in the paper); Jb = the same
over the 7 book statistics only (best sizes, spread, sign memory, price changes, volatility); Jn = over the 4 that no\narm sets or targets (sign memory lag 1 and 10, price changes, volatility).
Forecasters without simulation: usual (mean of window k over the other days), persistence (usual + beta_i x the day's
deviation in window k-1, beta_i pooled per statistic over the development stocks), and their past-only versions
(usual_p, persist_p: only days before d, at least two), which is what a desk would have in real time.
Twin arms: the mean of their runs. Coverage: share of windows whose real value lies inside the range of the runs
(n runs: n/(n+1) if calibrated). Onset subsets use only what is known at the decision time (window k-1 against the
usual): top decile of volatility, bottom decile of best sizes, top decile of spread, top decile of one-sided trading."""
import json, os, sys
from pathlib import Path
import numpy as np
sys.path.insert(0, 'python')
from mscl_v2.twin.winstats import NAMES, NS, hm  # noqa: E402

L = 30 * 60 * NS; BOOK = list(range(6, 13)); FREE = [9, 10, 11, 12]; BASE = ['usual', 'persist', 'usual_p', 'persist_p']


def persist_betas(H):
    P = []
    for u, D in H.items():
        X = np.array(list(D.values()), float)
        if len(X) < 4: continue
        base = (np.nansum(X, 0)[None] - X) / (len(X) - 1); dev = X - base
        P.append(np.stack([dev[:, :-1], dev[:, 1:]], -1).reshape(-1, 13, 2))
    P = np.concatenate(P); b = []
    for i in range(13):
        a, c = P[:, i, 0], P[:, i, 1]; ok = np.isfinite(a) & np.isfinite(c); b.append(float(a[ok] @ c[ok] / (a[ok] @ a[ok])))
    return np.array(b)


def nm(x):
    return float(np.nanmean(x)) if np.isfinite(x).any() else np.nan


def boot_mean_diff(rows, a, b, key='J', n=2000, seed=0):
    """mean of J_a - J_b over windows, 95 % interval by resampling stock-eras (windows of one stock-era move together)"""
    by = {}
    for r in rows:
        if a in r[key] and b in r[key]: by.setdefault((r['sym'], r['era']), []).append(r[key][a] - r[key][b])
    if not by: return np.nan, np.nan, np.nan
    G = [np.array(v) for v in by.values()]; rng = np.random.default_rng(seed)
    est = float(np.mean(np.concatenate(G))); bs = []
    for _ in range(n):
        idx = rng.integers(0, len(G), len(G)); bs.append(np.mean(np.concatenate([G[i] for i in idx])))
    return est, float(np.percentile(bs, 2.5)), float(np.percentile(bs, 97.5))


def table(rows, A, title):
    print(f'\n== {title}: windows {len(rows)}, stock-days {len({(r["sym"], r["day"]) for r in rows})}')
    for key in ('J', 'Jb', 'Jn'):
        print(f'median {key:2s} ' + '  '.join(f'{a} {np.median([r[key][a] for r in rows if a in r[key]]):.2f}' for a in A if any(a in r[key] for r in rows)))
        print(f'mean   {key:2s} ' + '  '.join(f'{a} {np.mean([r[key][a] for r in rows if a in r[key]]):.2f}' for a in A if any(a in r[key] for r in rows)))


def main(hpath, fcdir, out=None):
    H = json.loads(Path(hpath).read_text()); rows = []
    # sealed test: the persistence forecast keeps its development weights (env SCORE_BETA_HEADROOM = development headroom)
    B = persist_betas(json.loads(Path(os.environ['SCORE_BETA_HEADROOM']).read_text()) if os.environ.get('SCORE_BETA_HEADROOM') else H)
    unit_of = {(u.split('/')[0], d): u for u, D in H.items() for d in D}
    dirs = fcdir.split(','); A = list(BASE)
    for f in sorted(Path(dirs[0]).glob('*.json')):
        sym, day, t = f.stem.split('_'); t = int(t) * NS; k = (t - hm('09:45')) // L; u = unit_of[(sym, day)]
        D = H[u]; X = np.array([D[x][k] for x in D], float); real = np.array(D[day][k], float)
        sd = np.nanstd(X, 0, ddof=1)
        oth = np.array([D[x][k] for x in D if x != day], float); usual = np.nanmean(oth, 0)
        dprev = np.array(D[day][k - 1], float) - np.nanmean(np.array([D[x][k - 1] for x in D if x != day], float), 0)
        F = {'usual': usual, 'persist': usual + B * np.nan_to_num(dprev)}
        past = [x for x in D if x < day]
        if len(past) >= 2:
            up = np.nanmean(np.array([D[x][k] for x in past], float), 0)
            dp = np.array(D[day][k - 1], float) - np.nanmean(np.array([D[x][k - 1] for x in past], float), 0)
            F['usual_p'] = up; F['persist_p'] = up + B * np.nan_to_num(dp)
        R = json.loads(f.read_text())['arms']
        for d2 in dirs[1:]:
            g = Path(d2) / f.name
            if g.exists(): R.update(json.loads(g.read_text())['arms'])
        row = {'sym': sym, 'era': u.split('/')[1], 'day': day, 'k': int(k), 'J': {}, 'Jb': {}, 'Jn': {}, 'z': {}, 'cover': {},
               'onset': (dprev / sd).tolist(), 'realdev': ((real - usual) / sd).tolist()}
        for arm in R:
            runs = np.array([v for v in R[arm].values() if isinstance(v, list)], float)
            if len(runs) < len(R[arm]):  # a failed run: the window is not scored for this arm
                row.setdefault('failed', []).append(arm); continue
            if arm not in A: A.append(arm)
            F[arm] = np.nanmean(runs, 0)
            row['cover'][arm] = ((real >= np.nanmin(runs, 0)) & (real <= np.nanmax(runs, 0))).astype(float).tolist(); row['n_runs'] = len(runs)
        for a, x in F.items():
            z = (x - real) / sd; row['z'][a] = z.tolist(); row['J'][a] = nm(z ** 2); row['Jb'][a] = nm(z[BOOK] ** 2); row['Jn'][a] = nm(z[FREE] ** 2)
        rows.append(row)
    sims = [a for a in A if a not in BASE]
    nf = sum('failed' in r for r in rows)
    table(rows, A, f'all windows (windows with a failed run, arm left out: {nf})')
    for a in sims:
        if a == 'static': continue
        lv = [r for r in rows if a in r['J'] and 'static' in r['J']]
        if lv: print(f'{a}: J below static in {np.mean([r["J"][a] < r["J"]["static"] for r in lv]):.0%} of windows, below persist in '
                     f'{np.mean([r["J"][a] < r["J"]["persist"] for r in lv]):.0%}; Jb below static {np.mean([r["Jb"][a] < r["Jb"]["static"] for r in lv]):.0%}, below persist {np.mean([r["Jb"][a] < r["Jb"]["persist"] for r in lv]):.0%}')
    print('\nmean J difference, 95 % interval over stock-eras:')
    for a, b in [(x, y) for x in sims for y in ('static', 'persist') if x != y] + [('persist_p', 'persist'), ('usual_p', 'usual')]:
        for key in ('J', 'Jb', 'Jn'):
            e, lo, hi = boot_mean_diff(rows, a, b, key)
            if np.isfinite(e): print(f'  {key:2s} {a:>9s} - {b:<9s} {e:+.2f} [{lo:+.2f}, {hi:+.2f}]')
    print(f'\n{"statistic":8s} ' + ' '.join(f'{a:>9s}' for a in A) + '   cover ' + ' / '.join(sims) + ' (n runs -> n/(n+1) if calibrated)')
    for i, name in enumerate(NAMES):
        rms = [np.sqrt(np.nanmean([r['z'][a][i] ** 2 for r in rows if a in r['z']])) if any(a in r['z'] for r in rows) else np.nan for a in A]
        cv = [np.nanmean([r['cover'][a][i] for r in rows if a in r['cover']]) for a in sims]
        print(f'{name:8s} ' + ' '.join(f'{x:9.2f}' for x in rms) + '   ' + ' / '.join(f'{c:.0%}' for c in cv))
    # onset subsets (known at the decision time) and, for scenario realism, windows that turned out stressed
    O = np.array([r['onset'] for r in rows]); RD = np.array([r['realdev'] for r in rows])
    ix = {n: i for i, n in enumerate(NAMES)}
    l1 = np.nanmean(O[:, [ix['L1b'], ix['L1a']]], 1); one = np.abs(O[:, ix['mktB']] - O[:, ix['mktS']])
    subs = {'onset: high volatility (top decile)': O[:, ix['rv']] >= np.nanpercentile(O[:, ix['rv']], 90),
            'onset: thin best levels (bottom decile)': l1 <= np.nanpercentile(l1, 10),
            'onset: wide spread (top decile)': O[:, ix['sprd']] >= np.nanpercentile(O[:, ix['sprd']], 90),
            'onset: one-sided trading (top decile)': one >= np.nanpercentile(one, 90),
            'outcome: volatile half hour (top decile, scenario realism)': RD[:, ix['rv']] >= np.nanpercentile(RD[:, ix['rv']], 90),
            'outcome: thin half hour (bottom decile, scenario realism)': np.nanmean(RD[:, [ix['L1b'], ix['L1a']]], 1) <= np.nanpercentile(np.nanmean(RD[:, [ix['L1b'], ix['L1a']]], 1), 10)}
    for title, m in subs.items():
        table([r for r, x in zip(rows, m) if x], A, title)
    if out: Path(out).write_text(json.dumps({'rows': rows, 'persist_beta': B.tolist(), 'arms': A}))


if __name__ == '__main__':
    main(*sys.argv[1:])
