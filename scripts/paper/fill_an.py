"""Fill realism: hypothetical orders placed in the simulated book against the same orders replayed in the real book.
  fill_an.py RAW MODEL,MODEL OUT.json
Error of a predictor = mean over cells (placement x size x queue-ahead tercile) of |predicted - replayed| fill share, per
stock-day, then averaged over the days of a stock-era. Reference: the replayed share of another day of the same stock-era."""
import json, sys
from pathlib import Path
sys.path.insert(0, 'python')
import numpy as np
from mscl_v2.exp import exp5_analysis as X
raw, MS, out = Path(sys.argv[1]), sys.argv[2].split(','), sys.argv[3]
H = (1.0, 10.0, 60.0); R = {}; CAL = {}
for m in MS:
    D, miss = X.load_arm(raw, m); print(m, len(D), 'stock-days; incomplete', miss[:5])
    days = {k: X.entry_frame(*v[:4]) for k, v in D.items()}; X.assign_cells(days)
    for (s, d), f in days.items():
        k0 = f['keep']; key = (f['place'] * 100 + f['q_idx'] * 10 + f['ahead_t']).astype(int)
        for h in H:
            r = R.setdefault((s, X.era_of(d), f'{h:g}'), {}).setdefault(d, {})
            for c in np.unique(key[k0]):
                w = k0 & (key == c)
                if w.sum() < 20: continue
                x = r.setdefault(str(int(c)), {}); x['n'] = int(w.sum()); x['exact'] = float(f[f'exact_any_{h:g}'][w].mean()); x[m] = float(f[f'sim_any_{h:g}'][w].mean())
                x['touch'] = float(f[f'touch_any_{h:g}'][w].mean()); x['through'] = float(f[f'through_any_{h:g}'][w].mean())
res = []
for (s, e, h), D in R.items():
    row = {'sym': s, 'era': e, 'h': h, 'err': {}, 'bias': {}}
    for p in MS + ['touch', 'through']:
        v = [np.mean([abs(c[p] - c['exact']) for c in x.values() if p in c]) for x in D.values()]; row['err'][p] = float(np.mean(v))
        row['bias'][p] = float(np.mean([np.mean([c[p] - c['exact'] for c in x.values() if p in c]) for x in D.values()]))
    v = [np.mean([abs(D[a][c]['exact'] - D[b][c]['exact']) for c in D[a] if c in D[b]]) for a in D for b in D if a != b]; row['err']['other_day'] = float(np.mean(v)); row['exact'] = float(np.mean([c['exact'] for x in D.values() for c in x.values()]))
    res.append(row)
Path(out).write_text(json.dumps(res, indent=1))
for h in ('1', '10', '60'):
    r = [x for x in res if x['h'] == h]; print('within', h, 's: mean fill', round(np.mean([x['exact'] for x in r]), 3), {p: (round(float(np.mean([x['err'][p] for x in r])), 3), round(float(np.mean([x['bias'].get(p, np.nan) for x in r])), 3)) for p in r[0]['err']})
