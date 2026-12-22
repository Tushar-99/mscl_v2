"""Distributional checks: 14 distributions per simulated day against the real day, with the day-to-day band of real days.
  dist_sims.py SYM JOBS [models]        simulate (seeds 1, 2) and store the statistics
  dist_sims.py report OUT.json SYM,...  share of checks inside the band, per model"""
import json, sys, tempfile, os
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
sys.path.insert(0, 'python')
import numpy as np
from mscl_v2.bench import metrics as M, r2r
from mscl_v2.bench.tables import load_unit
from mscl_v2.exp import abm_calib as A, confirm as C
from mscl_v2.exp.common import DATA, load_pickle, save_pickle
from mscl_v2.exp.m0_screen import edges_path
from mscl_v2.exp.m1_screen import days_with_tables, real_stats_path
OUT = DATA / 'flow' / 'stats' / 'dist'


def one(a):
    m, s, e, d, k = a; o = OUT / m / s / f'{d}_s{k}.pkl'
    if o.exists(): return a, 'exists'
    A.MODEL = m; w = DATA / 'flow' / 'sim_conf'; w.mkdir(parents=True, exist_ok=True)
    try:
        with tempfile.TemporaryDirectory(dir=w) as t:
            A.run_day(s, d, A.X0, 1.5, k, 'm3qdr', Path(t) / 'run')
            save_pickle(M.unit_stats(load_unit(Path(t) / 'run'), json.loads(edges_path(s, e).read_text())), o)
    except Exception as x: return a, f'FAILED {x!r}'
    return a, 'ok'


if sys.argv[1] != 'report':
    MS = sys.argv[3].split(',') if len(sys.argv) > 3 else ['m3qdrktv', 'm1', 'm0']
    T = [(m, s, e, d, k) for s, e in C.stock_eras([sys.argv[1]]) for d in days_with_tables(s, e) if d != '2025-11-28' for m in MS for k in (1, 2)]
    with ProcessPoolExecutor(int(sys.argv[2])) as ex:
        for r in ex.map(one, T): print(*r, flush=True)
else:
    R = []
    for s, e in C.stock_eras(sys.argv[3].split(',')):
        ds = [d for d in days_with_tables(s, e) if d != '2025-11-28' and real_stats_path(s, d).exists()]
        real = {d: load_pickle(real_stats_path(s, d)) for d in ds}; b = r2r.bands(real); row = {'sym': s, 'era': e, 'models': {}}
        # real days against the band of the other days (what an independent real day scores)
        row['models']['real_day'] = {}
        for mid, _, name in M.METRICS:
            v = [M.sim_distance(mid, real[x], real[y]) for x in ds for y in ds if x != y]; v = [x for x in v if np.isfinite(x)]
            row['models']['real_day'][mid] = {'in_band': float(np.mean(np.array(v) <= b[mid]['band'])), 'rho': 1.0, 'pass': True}
        for m in ('m3qdrktv', 'm1', 'm0'):
            S = {d: [OUT / m / s / f'{d}_s{k}.pkl' for k in (1, 2)] for d in ds}
            if not all(p.exists() for v in S.values() for p in v): continue
            ev = r2r.evaluate(real, {d: M.merge([load_pickle(p) for p in v]) for d, v in S.items()}, b)
            row['models'][m] = {k: {'in_band': v['pass_rate'], 'rho': v['rho_median'], 'pass': v['status'] == 'pass'} for k, v in ev.items() if 'pass_rate' in v}
        R.append(row)
    Path(sys.argv[2]).write_text(json.dumps({'names': {k: n for k, _, n in M.METRICS}, 'rows': R}, indent=1))
    for m in ('real_day', 'm3qdrktv', 'm1', 'm0'):
        X = [r['models'][m] for r in R if m in r['models']]
        if X: print(m, len(X), 'tests not rejected', round(np.mean([v['pass'] for x in X for v in x.values()]), 3), 'days in band', round(np.mean([v['in_band'] for x in X for v in x.values()]), 3),
                    {k: round(float(np.mean([x[k]['in_band'] for x in X if k in x])), 2) for k, _, _ in M.METRICS})
