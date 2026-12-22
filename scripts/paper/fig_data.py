"""Data behind two figures: spread paths before/after the wide-spread law, and where real inside orders are placed."""
import json, sys, tempfile
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
sys.path.insert(0, 'python')
import numpy as np
from mscl_v2.bench.tables import load_unit
from mscl_v2.exp import abm_calib as A, confirm as C
from mscl_v2.exp.common import real_stem, DATA
from mscl_v2.exp.m1_screen import days_with_tables


def path(stem):
    g = load_unit(stem, parts=('grid',)).grid; s = (g['ask'].astype(float) - g['bid'].astype(float)) / 100
    n = len(s) // 600; return [float(np.nanmedian(s[i * 600:(i + 1) * 600])) for i in range(n)]


def sim(a):
    m, s, d, k = a
    A.MODEL = m
    with tempfile.TemporaryDirectory(dir=DATA / 'flow' / 'sim_conf') as t:
        A.run_day(s, d, A.X0, 1.5, k, 'm3qdr', Path(t) / 'run'); return a, path(Path(t) / 'run')


def place(a):
    s, e = a; H = {}
    for d in days_with_tables(s, e):
        f = load_unit(real_stem(s, d), parts=('flow',), flow_cols=['off', 'bid', 'ask', 'repl', 'kind', 'pop']).flow
        sp = (f['ask'] - f['bid']) / 100.; k = (f['kind'] == 1) & ~f['repl'].astype(bool) & np.isfinite(f['off']) & np.isfinite(sp)
        o, sp = f['off'][k], sp[k]
        for lo, hi in ((5, 10), (10, 20), (20, 35), (35, 50), (50, 75), (75, 100), (100, 150), (150, 250)):
            w = (sp >= lo) & (sp < hi); i = w & (o < 0); h = H.setdefault(f'{lo}-{hi}', [0, 0, 0, np.zeros(20)])
            h[0] += int(w.sum()); h[1] += int(i.sum()); h[2] += int((o[i] == -1).sum()); h[3] += np.histogram(-o[i] / sp[i], bins=np.linspace(0, 1, 21))[0]
    return f'{s}/{e}', {k: [v[0], v[1], v[2], v[3].tolist()] for k, v in H.items()}


if __name__ == '__main__':
    T = [(m, s, d, k) for s, d in (('AMZN', '2019-08-30'), ('GOOG', '2019-10-18'), ('COST', '2026-05-15')) for m in ('m3qdrkt', 'm3qdrktv') for k in (1, 2, 3)]
    R = {}
    with ProcessPoolExecutor(8) as ex:
        for a, p in ex.map(sim, T): R['/'.join(map(str, a))] = p
        for s, d in {(t[1], t[2]) for t in T}: R[f'real/{s}/{d}'] = path(real_stem(s, d))
        P = dict(ex.map(place, [('AMZN', 'A'), ('GOOG', 'A'), ('COST', 'C'), ('TSLA', 'A'), ('AVGO', 'A'), ('MU', 'C'), ('META', 'C')]))
    Path('logs/fig_data.json').write_text(json.dumps({'spread': R, 'place': P})); print('done')
