"""How much does the price move with ordinary signed market-order flow?  Same regression on real and simulated days.
  flow_response.py SYM JOBS MODEL,MODEL   -> logs/flowresp/SYM.json : per day and horizon T the sums of x, y, xx, xy, yy with
  x = signed executed market-order volume in T / the REAL day's volume, y = mid return over T / the REAL day's sigma."""
import json, sys, tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
sys.path.insert(0, 'python')
import numpy as np
from mscl_v2.bench.tables import MKT, load_unit
from mscl_v2.exp import abm_calib as A, confirm as C
from mscl_v2.exp.common import DATA, real_stem
from mscl_v2.exp.m1_screen import days_with_tables
NS = 1_000_000_000


def sums(stem, vday, sig):
    u = load_unit(stem, parts=('flow', 'grid')); f, g = u.flow, u.grid
    k = (f['kind'] == MKT) & (f['side'] != 0) & (f['ts'] >= u.t0) & (f['ts'] < u.t1); ts, q = f['ts'][k], ((f['vis_qty'][k].astype(float) + f['hid_qty'][k]) * np.sign(f['side'][k].astype(float)))
    mid = (g['bid'].astype(float) + g['ask'].astype(float)) / 2; gt = g['ts']; ok = np.isfinite(mid); mid, gt = mid[ok], gt[ok]; R = {}
    for T in (60, 300, 1800):
        n = int((u.t1 - u.t0) // (T * NS)); e = u.t0 + np.arange(n + 1) * T * NS
        x = np.histogram(ts, bins=e, weights=q)[0] / vday; m = mid[np.clip(np.searchsorted(gt, e, side='right') - 1, 0, len(mid) - 1)]; y = np.diff(m) / m[0] / sig
        R[T] = {'x': x.tolist(), 'y': y.tolist()}
    return R


def one(a):
    s, d, m, vday, sig = a
    if m == 'real': return a, sums(real_stem(s, d), vday, sig)
    A.MODEL = m; w = DATA / 'flow' / 'sim_conf'
    try:
        with tempfile.TemporaryDirectory(dir=w) as t:
            A.run_day(s, d, A.X0, 1.5, 1, 'm3qdr', Path(t) / 'run'); return a, sums(Path(t) / 'run', vday, sig)
    except Exception as x: return a, {'error': repr(x)[:200]}


if __name__ == '__main__':
    s0, J, MS = sys.argv[1], int(sys.argv[2]), sys.argv[3].split(','); T = []
    for s, e in C.stock_eras([s0]):
        for d in days_with_tables(s, e):
            if d == '2025-11-28': continue
            v, sg = A.real_day_vol(s, d); T += [(s, d, m, v, sg) for m in ['real'] + MS]
    with ProcessPoolExecutor(J) as ex: R = [(a, r) for a, r in ex.map(one, T)]
    Path('logs/flowresp').mkdir(exist_ok=True)
    Path(f'logs/flowresp/{s0}.json').write_text(json.dumps([{'sym': a[0], 'day': a[1], 'model': a[2], 'vday': a[3], 'sigma': a[4], 'r': r} for a, r in R])); print('task done', len(R), sum('error' in r for _, r in R))
