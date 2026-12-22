"""Every number of the paper's comparison tables from the stored moments.  paper_tables.py dev|seal OUT.json
J of a set of test days = mean over days and 13 moments of ((mean over seeds - real) / real across-day sd)^2.
Unit of every test = the stock (mean of log J over its eras), so the two eras of a stock are never counted as two."""
import json, sys, glob
from pathlib import Path
import numpy as np
from scipy import stats
sys.path.insert(0, 'python')
from mscl_v2.exp import confirm as C
from mscl_v2.exp.abm_calib import folds
from mscl_v2.exp.common import OOI, OOT_DAYS, real_stem
from mscl_v2.exp.m1_screen import days_with_tables
MODE, OUT = sys.argv[1], sys.argv[2]
B8 = {'dev': ['AMD', 'MSFT', 'INTC', 'NVDA', 'AAPL', 'CSCO', 'PEP', 'TSLA'], 'seal': ['CSX', 'EBAY', 'MDLZ', 'GILD', 'AMAT', 'TXN', 'REGN', 'INTU']}[MODE]
STOCKS = (['AMD', 'MSFT', 'INTC', 'NVDA'] if MODE == 'dev' else []) + OOI + (['BKNG'] if MODE == 'seal' else [])  # BKNG: stress stock, never in a test


def mom(arm, s, d, seeds=(1, 2)):
    x = [C.mom_path(arm, s, d, k) for k in seeds]
    return np.mean([json.loads(p.read_text())['moments'] for p in x], axis=0) if all(p.exists() for p in x) else None


def jz(get, s, days, sd):
    z = []
    for d in days:
        m = get(d)
        if m is None: return None, None
        z.append((m - C.real_mom(s, d)) / sd)
    z = np.array(z); return float(np.mean(z ** 2)), z


def abides(s, e, f, published=False):
    """configuration with the lowest J on the training half, its moments on the test half"""
    F = [[d for d in x if d in set(days_with_tables(s, e))] for x in folds(e)]
    X = np.array([C.real_mom(s, d) for d in F[f]]); sd = np.array([C.real_mom(s, d) for d in days_with_tables(s, e)]).std(0, ddof=1)
    L = [(float((((np.array(json.loads(Path(p).read_text())['m']) - X) / sd) ** 2).mean()), int(Path(p).stem)) for p in glob.glob(f'baselines/abides/search2/{s}_{e}/*.json')]
    L = [x for x in L if np.isfinite(x[0])]
    return (0 if published else min(L)[1]) if L else None, len(L)


def abget(cfg, s, e):
    def g(d):
        p = [Path(f'baselines/abides/test/c{cfg}/{s}_{e}_{d}_s{k}.json') for k in (1, 2)]
        return np.mean([json.loads(q.read_text())['m'] for q in p], axis=0) if all(q.exists() for q in p) else None
    return g


def neural(s, e):
    R = {}
    for f in (0, 1):
        p = Path(f'baselines/neural/sim/{s}_{e}_{f}.json')
        if p.exists():
            for r in json.loads(p.read_text())['runs']: R.setdefault(r['day'], []).append(r['m'] if r['complete'] else None)
    return lambda d: np.mean(R[d], axis=0) if d in R and len(R[d]) == 2 and None not in R[d] else None


def test(rows, a, b):
    """H1: a below b; one-sided Wilcoxon over stocks on log J, bootstrap interval of the median ratio"""
    U = {}
    for r in rows:
        if r['sym'] == 'BKNG': continue
        if r['J'].get(a) is not None and r['J'].get(b) is not None: U.setdefault({'META': 'FB'}.get(r['sym'], r['sym']), []).append(np.log(r['J'][a] / r['J'][b]))
    x = np.array([np.mean(v) for v in U.values()])
    if len(x) < 2: return {'n': len(x)}
    rng = np.random.default_rng(7); bs = np.exp(np.median(x[rng.integers(0, len(x), (5000, len(x)))], axis=1))
    return {'n': len(x), 'wins': int((x < -1e-9).sum()), 'ties': int((abs(x) <= 1e-9).sum()), 'ratio': float(np.exp(np.median(x))), 'ci': np.percentile(bs, [2.5, 97.5]).tolist(),
            'p': float(stats.wilcoxon(x, alternative='less').pvalue) if (abs(x) > 1e-9).any() else 1.0}



def main():
    rows = []
    ARMS = ['m0', 'm1', 'm3qdrkt', 'm3qdrktv', 'm3abmkt', 'm3abrefill', 'm3abprior', 'm3abqueue', 'm3abexc', 'm3qdrktm']
    for s, e in C.stock_eras(STOCKS):
        ds = days_with_tables(s, e); ds = [d for d in ds if d != '2025-11-28']; sd = np.array([C.real_mom(s, d) for d in ds]).std(0, ddof=1)
        r = {'sym': s, 'era': e, 'spread': float(np.mean([C.real_mom(s, d)[8] for d in ds])), 'J': {}, 'z': {}, 'z2': {}}
        G = {a: (lambda d, a=a: mom(a, s, d)) for a in ARMS}
        if s in B8:
            G |= {a: (lambda d, a=a: mom(a, s, d)) for a in ('m1_hf', 'm3qdrktv_hf')}
            G['neural'] = neural(s, e)
            F = [[d for d in x if d in ds] for x in folds(e)]; cf = [abides(s, e, f) for f in (0, 1)]
            if all(c[0] is not None for c in cf):
                gg = {d: abget(cf[f][0], s, e) for f in (0, 1) for d in F[1 - f]}
                G['abides'] = lambda d: gg[d](d); G['abides_pub'] = abget(0, s, e); r['abides_cfg'] = cf
        for a, g in G.items():
            J, z = jz(g, s, ds, sd)
            if J is not None: r['J'][a] = J; r['z'][a] = z.mean(0).tolist(); r['z2'][a] = (z ** 2).mean(0).tolist()
        # real days against each other: the error an independent real day of the same stock would have
        X = np.array([C.real_mom(s, d) for d in ds]) / sd
        r['J']['real_day'] = float(np.mean([(X[i] - X[j]) ** 2 for i in range(len(ds)) for j in range(len(ds)) if i != j]))
        for tag in ('full', 'bg'):
            t = {'full': 'abm_labc_m3qdrktv_wide', 'bg': 'abm_m3qdr_m3qdrktv_wide'}[tag]
            J, z = jz(lambda d: C._load_stat_mom(t, s, d), s, ds, sd)
            if J is not None: r['J']['agents' if tag == 'full' else 'agents_ref'] = J; r['z']['agents' if tag == 'full' else 'agents_ref'] = z.mean(0).tolist()
        rows.append(r)
    res = {'rows': rows, 'tests': {f'{a}<{b}': test(rows, a, b) for a, b in [('m3qdrktv', 'm1'), ('m3qdrktv', 'm0'), ('m3qdrktv', 'm3qdrkt'), ('m3qdrktv_hf', 'neural'),
           ('m3qdrktv_hf', 'abides'), ('m3qdrktv_hf', 'abides_pub'), ('m3qdrktv_hf', 'm1_hf'), ('agents', 'agents_ref')] + [('m3qdrktv', a) for a in ARMS[4:]]}}
    later = []
    for s in STOCKS:
        ds = [d for d in OOT_DAYS if Path(f'{real_stem(s, d)}.flow.json').exists()]; tr = [d for d in days_with_tables(s, 'C') if d != '2025-11-28']
        if not ds or len(tr) < 3: continue
        sd = np.array([C.real_mom(s, d) for d in tr]).std(0, ddof=1); r = {'sym': s, 'era': 'later', 'J': {}}
        for a in ('m1_ot', 'm3qdrktv_ot'):
            J, _ = jz(lambda d: mom(a, s, d), s, ds, sd)
            if J is not None: r['J'][a] = J
        later.append(r)
    res['later'] = later; res['tests']['later m3qdrktv_ot<m1_ot'] = test(later, 'm3qdrktv_ot', 'm1_ot')
    Path(OUT).write_text(json.dumps(res, indent=1))
    A = sorted({a for r in rows for a in r['J']}); J = {a: [r['J'][a] for r in rows if a in r['J']] for a in A}
    for a in A: print(f"{a:14s} n {len(J[a]):3d} median J {np.median(J[a]):9.2f}  max {max(J[a]):10.1f}  J>100 {sum(x > 100 for x in J[a])}")
    for k, v in res['tests'].items(): print(k, {x: (round(y, 4) if isinstance(y, float) else y) for x, y in v.items()})


if __name__ == '__main__':
    main()
