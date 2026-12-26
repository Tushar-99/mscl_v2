"""Two-fold fits of every stochastic arm of the second ranking study (reports/ranking2_protocol.md): each model is
estimated on ONE HALF of the days of an era (the folds of the transformer, `abm_calib.folds`) and used on the other
half, so all arms of the tactic-ranking test see the same training days.
  foldfit2.py SYM THREADS [SIMS]
  foldfit2.py SYM THREADS moments TAG[,TAG]   closed-loop moments (seeds 1, 2) of further two-fold params
writes params m0_hf (Poisson), m1_hf (queue-reactive), m3qr_hf (Hawkes queue-reactive), m3qdrktv_hf (ours) for every
held-out day; with SIMS=1 also the closed-loop moments of the four arms (seeds 1, 2) for the realism score J.
Same estimators as the paper pipeline (m0_screen.prep, m1_screen.prep23, confirm.build_bg, scripts/paper/foldfit.py);
the only difference is the training set."""
import json, sys, time
sys.path.insert(0, 'python'); sys.path.insert(0, '.'); sys.path.insert(0, 'scripts/paper')
from concurrent.futures import ProcessPoolExecutor
import numpy as np
from mscl_v2.bench.tables import load_unit
from mscl_v2.calib import hawkes, m0, m1
from mscl_v2.exp import confirm as C
from mscl_v2.exp.abm_calib import folds
from mscl_v2.exp.common import load_pickle, real_stem
from mscl_v2.exp.m0_screen import M0_COLS
from mscl_v2.exp.m1_screen import bins_path, daystats_path, days_with_tables, params_path
import wide_law as W

X = '_hf'
hf = lambda m, s, d: params_path(m + X, s, d)
C.params_path = hf  # build_bg reads and writes the half-data parameters
ARMS = ('m0', 'm1', 'm3qr', 'm3qdrktv')


def put(p, m, s, d):
    o = hf(m, s, d); o.parent.mkdir(parents=True, exist_ok=True)
    p = json.loads(json.dumps(p)); p['provenance']['left_out'] = d; o.write_text(json.dumps(p))


if __name__ == '__main__':
    s, threads = sys.argv[1], int(sys.argv[2]); sims = sys.argv[3:] == ['1']; T = []
    if sys.argv[3:4] == ['moments']:
        T = [(t, t, 'm3qdr', s, d, k, None, 1.5, None) for t in sys.argv[4].split(',') for _, e in C.stock_eras([s])
             for d in days_with_tables(s, e) if params_path(t, s, d).exists() for k in (1, 2)]
        C.run_tasks(T, threads); sys.exit(0)
    for _, e in C.stock_eras([s]):
        have = set(days_with_tables(s, e))
        if len(have) < 3:
            print(s, e, 'fewer than 3 days with tables, skipped', flush=True); continue
        bins = json.loads(bins_path(s, e).read_text())['bins']
        for f in (0, 1):
            F = [[d for d in x if d in have] for x in folds(e)]; tr, te = F[f], F[1 - f]; t = time.time()
            if not te or len(tr) < 2: continue
            assert not set(tr) & set(te)
            T += [(m + X, m + X, 'm3qdr', s, d, k, None, 1.5, None) for m in ARMS for d in te for k in (1, 2)]
            if all(hf(m, s, d).exists() for m in ARMS for d in te): continue
            prov = lambda: {'left_out': te[0], 'era': e, 'symbol': s, 'purpose': f'half fit, fold {f}'}
            ds0 = [m0.day_stats(load_unit(real_stem(s, x), parts=('flow',), flow_cols=M0_COLS), f'{s} {x}') for x in tr]
            p0 = m0.fit(ds0, d=m0.choose_d(ds0), provenance=prov())
            ds = [load_pickle(daystats_path(s, x)) for x in tr]; ev = []
            for x in tr:
                u = load_unit(real_stem(s, x), parts=('flow', 'orders'), orders_alive=True); ev.append(hawkes.events(u, bins)); del u
            p1 = m1.fit(ds, bins, provenance=prov()); p2 = m1.fit(ds, bins, model='m2', provenance=prov())
            h = hawkes.em(ev, np.stack([x.T for x in ds]), p2, iters=800, threads=threads, accel='squarem')
            p3qr = hawkes.add_to_params(m1.fit(ds, bins, model='m2qr', provenance=prov()), h)
            put(hawkes.add_to_params(m1.fit(ds, bins, model='m2qdr', provenance=prov()), h), 'm3qdr', s, te[0])
            C.build_bg(s, te[0], tr)
            P = json.loads(hf('m3qdrkt', s, te[0]).read_text()); d1 = len(P['off_probs'][0]) + W.LO - 1
            with ProcessPoolExecutor(4) as ex: D = [r[1:] for r in ex.map(W.day, [(s, d) for d in tr])]
            L = [W.fit(sum(x[0][k] for x in D), W.cat([x[1][k] for x in D]), d1) for k in (0, 1)]
            P['off_probs'] = [(x[0] / x[0].sum()).tolist() for x in L]; P['pop_slide'] = True
            P['wide'] = {'stretch': [x[1] for x in L], 'beta': [x[2] for x in L]}
            for d in te:
                put(p0, 'm0', s, d); put(p1, 'm1', s, d); put(p3qr, 'm3qr', s, d); put(P, 'm3qdrktv', s, d)
            print(s, e, f, 'train', tr, 'test', te, 'fitted', round(time.time() - t), 's', flush=True)
    if sims:
        C.run_tasks(T, threads)  # confirm._sim: params of arm a, engine model a[:2]
