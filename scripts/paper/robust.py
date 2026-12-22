"""Sensitivity of the comparisons to the choice of statistics (exploratory).  robust.py TABLES.json OUT.json
Leave one statistic out, drop groups, replace the mean of z^2 by its median over statistics."""
import json, sys
import numpy as np
from scipy import stats
T = json.load(open(sys.argv[1])); N = ['addB', 'addA', 'canB', 'canA', 'mktB', 'mktS', 'L1b', 'L1a', 'spread', 'C1', 'C10', 'midchg', 'rv']; R = {}
def test(a, b, f):
    U = {}
    for r in T['rows']:
        if r['sym'] == 'BKNG' or a not in r['z2'] or b not in r['z2']: continue
        U.setdefault({'META': 'FB'}.get(r['sym'], r['sym']), []).append(np.log(f(np.array(r['z2'][a])) / f(np.array(r['z2'][b]))))
    x = np.array([np.mean(v) for v in U.values()])
    return {'n': len(x), 'wins': int((x < 0).sum()), 'ratio': float(np.exp(np.median(x))), 'p': float(stats.wilcoxon(x, alternative='less').pvalue)} if len(x) > 4 else None
V = {'all': np.mean, 'median of the statistics': np.median, 'without sign memory': lambda z: np.delete(z, [9, 10]).mean(), 'only queues, spread, price changes, volatility': lambda z: z[[6, 7, 8, 11, 12]].mean(), 'only rates': lambda z: z[:6].mean()}
V |= {f'without {n}': (lambda z, i=i: np.delete(z, i).mean()) for i, n in enumerate(N)}
for a, b in (('m3qdrktv', 'm1'), ('m3qdrktv', 'm0'), ('m3qdrktv', 'm3abmkt'), ('m3qdrktv_hf', 'neural'), ('m3qdrktv_hf', 'abides')):
    R[f'{a}<{b}'] = {k: test(a, b, f) for k, f in V.items()}
    w = [v for k, v in R[f'{a}<{b}'].items() if k.startswith('without ') and v]
    for k in list(V)[:5]: print(a, b, k, R[f'{a}<{b}'][k])
    if w: print('   leave one out: wins', min(x['wins'] for x in w), 'to', max(x['wins'] for x in w), 'ratio', round(min(x['ratio'] for x in w), 2), 'to', round(max(x['ratio'] for x in w), 2), 'max p', max(x['p'] for x in w))
json.dump(R, open(sys.argv[2], 'w'), indent=1)
