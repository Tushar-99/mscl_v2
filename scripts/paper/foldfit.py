"""Our order flow and the queue-reactive model estimated on ONE HALF of the days (the folds of the neural and agent-based
baselines) and simulated on the other half: the same training information for every model of the baseline comparison.
  foldfit.py SYM[,SYM] THREADS        -> params *_hf, moments of arms m1_hf and m3qdrktv_hf (seeds 1, 2)
  foldfit.py SYM[,SYM] THREADS later  -> params *_ot: fitted on all full 2025-26 days, simulated on 16-18 Dec 2025"""
import json, os, sys, time
sys.path.insert(0, 'python'); sys.path.insert(0, '.'); sys.path.insert(0, 'scripts/paper')
from concurrent.futures import ProcessPoolExecutor
import numpy as np
from mscl_v2.bench.tables import load_unit
from mscl_v2.calib import hawkes, m1
from mscl_v2.exp import confirm as C
from mscl_v2.exp.abm_calib import folds
from pathlib import Path
from mscl_v2.exp.common import OOT_DAYS, load_pickle, real_stem
from mscl_v2.exp.m1_screen import bins_path, daystats_path, days_with_tables, params_path
import wide_law as W
LATER = sys.argv[3:] == ['later']; X = '_ot' if LATER else '_hf'
hf = lambda m, s, d: params_path(m + X, s, d)
C.params_path = hf  # build_bg reads and writes the half-data parameters


def put(p, m, s, d):
    o = hf(m, s, d); o.parent.mkdir(parents=True, exist_ok=True)
    p = json.loads(json.dumps(p)); p['provenance']['left_out'] = d; o.write_text(json.dumps(p))


if __name__ == '__main__':
    threads = int(sys.argv[2]); T = []
    for s in sys.argv[1].split(','):
        for _, e in C.stock_eras([s]):
            have = set(days_with_tables(s, e)); bins = json.loads(bins_path(s, e).read_text())['bins']
            if LATER and e != 'C': continue
            for f in ((0,) if LATER else (0, 1)):
                F = [[d for d in x if d in have] for x in folds(e)]; tr, te = F[f], F[1 - f]; t = time.time()
                if LATER: tr, te = sorted(have - {'2025-11-28'}), [d for d in OOT_DAYS if Path(f'{real_stem(s, d)}.flow.json').exists()]
                if not te: continue
                assert not set(tr) & set(te)
                T += [(m, m, 'm3qdr', s, d, k, None, 1.5, None) for m in ('m1' + X, 'm3qdrktv' + X) for d in te for k in (1, 2)]
                if all(hf('m3qdrktv', s, d).exists() for d in te): continue
                ds = [load_pickle(daystats_path(s, x)) for x in tr]; ev = []
                for x in tr:
                    u = load_unit(real_stem(s, x), parts=('flow', 'orders'), orders_alive=True); ev.append(hawkes.events(u, bins)); del u
                prov = lambda: {'left_out': te[0], 'era': e, 'symbol': s, 'purpose': 'later days' if LATER else f'half fit, fold {f}'}
                p1 = m1.fit(ds, bins, provenance=prov()); p2 = m1.fit(ds, bins, model='m2', provenance=prov())
                h = hawkes.em(ev, np.stack([x.T for x in ds]), p2, iters=800, threads=threads, accel='squarem')
                put(hawkes.add_to_params(m1.fit(ds, bins, model='m2qdr', provenance=prov()), h), 'm3qdr', s, te[0])
                C.build_bg(s, te[0], tr)
                P = json.loads(hf('m3qdrkt', s, te[0]).read_text()); d1 = len(P['off_probs'][0]) + W.LO - 1
                with ProcessPoolExecutor(4) as ex: D = [r[1:] for r in ex.map(W.day, [(s, d) for d in tr])]
                L = [W.fit(sum(x[0][k] for x in D), W.cat([x[1][k] for x in D]), d1) for k in (0, 1)]
                P['off_probs'] = [(x[0] / x[0].sum()).tolist() for x in L]; P['pop_slide'] = True
                P['wide'] = {'stretch': [x[1] for x in L], 'beta': [x[2] for x in L]}
                for d in te: put(p1, 'm1', s, d); put(P, 'm3qdrktv', s, d)
                print(s, e, f, 'train', tr, 'fitted', round(time.time() - t), 's', 'stretch', P['wide'], flush=True)
    C.run_tasks(T, threads)
