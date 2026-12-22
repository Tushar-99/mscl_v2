"""Summary of flow_response.py: slope and R2 of the mid return on signed market-order volume, real and simulated.
  flow_an.py DIR OUT.json   -> one row per stock-era, horizon and model; medians over stock-eras are printed."""
import json, sys
from pathlib import Path
import numpy as np


def ols(P):
    x = np.concatenate([np.asarray(p['x']) for p in P]); y = np.concatenate([np.asarray(p['y']) for p in P]); k = np.isfinite(x) & np.isfinite(y); x, y = x[k], y[k]
    if len(x) < 10 or x.std() == 0 or y.std() == 0: return None
    xc, yc = x - x.mean(), y - y.mean(); b = (xc * yc).sum() / (xc * xc).sum(); r2 = (xc * yc).sum() ** 2 / (xc * xc).sum() / (yc * yc).sum()
    return {'n': len(x), 'slope': float(b), 'r2': float(r2), 'sd_x': float(x.std()), 'sd_y': float(y.std()), 'big': float(np.median(y[np.abs(x) >= np.quantile(np.abs(x), .95)] / x[np.abs(x) >= np.quantile(np.abs(x), .95)]))}


def main(d, out):
    R = []
    for f in sorted(Path(d).glob('*.json')):
        J = [r for r in json.loads(f.read_text()) if 'error' not in r['r']]
        for era in ('A', 'C'):
            E = [r for r in J if (r['day'] < '2023') == (era == 'A')]; days = {m: {r['day'] for r in E if r['model'] == m} for m in {r['model'] for r in E}}
            if len(days) < 2: continue
            common = set.intersection(*days.values())
            for m in days:
                for T in ('60', '300', '1800'):
                    q = ols([r['r'][T] for r in E if r['model'] == m and r['day'] in common])
                    if q: R.append({'sym': f.stem, 'era': era, 'model': m, 'T': int(T), 'days': len(common), **q})
    Path(out).write_text(json.dumps(R, indent=0)); ms = sorted({r['model'] for r in R} - {'real'})
    for T in (60, 300, 1800):
        ix = {(r['sym'], r['era'], r['model']): r for r in R if r['T'] == T}; ks = [k[:2] for k in ix if k[2] == 'real' and k[0] != 'BKNG']
        for m in ['real'] + ms:
            k = [k for k in ks if (*k, m) in ix]; q = np.array([ix[(*a, m)]['slope'] / ix[(*a, 'real')]['slope'] for a in k]); r2 = np.array([ix[(*a, m)]['r2'] for a in k]); sx = np.array([ix[(*a, m)]['sd_x'] / ix[(*a, 'real')]['sd_x'] for a in k]); sy = np.array([ix[(*a, m)]['sd_y'] / ix[(*a, 'real')]['sd_y'] for a in k])
            print(f"{T:5d}s {m:10s} n={len(k)} slope ratio med {np.median(q):.2f} IQR [{np.quantile(q, .25):.2f}, {np.quantile(q, .75):.2f}]  R2 med {np.median(r2):.2f}  flow sd ratio {np.median(sx):.2f}  return sd ratio {np.median(sy):.2f}")


if __name__ == '__main__': main(sys.argv[1], sys.argv[2])
