"""Stronger baselines added after the sealed run (runs/paper/ADDENDUM_BASELINES.md).  addendum.py dev|seal OUT.json

Reuses the frozen analysis (paper_tables.py: same J, same stock-level one-sided Wilcoxon, same bootstrap) without changing or
rerunning it. Comparisons: A1 ours < Hawkes queue-reactive (all stocks, leave-one-day-out fits for both), A2 ours (half fits) <
pretrained transformer, A3 ours (half fits) < ABIDES tuned by an evolution strategy (both on the eight half-fit stocks).
Holm over A1-A3; every p-value here is post hoc with respect to the sealed protocol."""
import json, sys
from pathlib import Path
import numpy as np
MODE, OUT = sys.argv[1], sys.argv[2]
sys.argv = ['paper_tables.py', MODE, '/dev/null']
sys.path.insert(0, str(Path(__file__).parent)); sys.path.insert(0, '.')
import paper_tables as P  # noqa: E402  (module-level code only reads argv and defines functions)
from paper_tables import C, mom, jz, test, folds, days_with_tables  # noqa: E402

TESTS = {'A1': ('m3qdrktv', 'm3'), 'A2': ('m3qdrktv_hf', 'tf'), 'A3': ('m3qdrktv_hf', 'abides3')}


def tf(s, e):
    """pretrained transformer: fold f's model simulates the other half of the days, two seeds per day"""
    R = {}
    for f in (0, 1):
        p = Path(f'baselines/neural/tf/sim/{s}_{e}_{f}.json')
        if p.exists():
            for r in json.loads(p.read_text())['runs']: R.setdefault(r['day'], []).append(r['m'] if r['complete'] else None)
    return lambda d: np.mean(R[d], axis=0) if d in R and len(R[d]) == 2 and None not in R[d] else None


def abides3(s, e, ds):
    """ABIDES with the configuration the evolution strategy chose on fold f's training half, run on the other half"""
    F = [[d for d in x if d in ds] for x in folds(e)]; g = {}
    for f in (0, 1):
        for d in F[1 - f]:
            q = [Path(f'baselines/abides3/test/{s}_{e}_f{f}/{d}_s{k}.json') for k in (1, 2)]
            if all(x.exists() for x in q): g[d] = np.mean([json.loads(x.read_text())['m'] for x in q], axis=0)
    return lambda d: g.get(d)


def holm(p):
    k = sorted(p, key=p.get); m = len(k); out, run = {}, 0.0
    for i, t in enumerate(k):
        run = max(run, min(1.0, (m - i) * p[t])); out[t] = run
    return out


def main():
    rows = []
    for s, e in C.stock_eras(P.STOCKS):
        ds = [d for d in days_with_tables(s, e) if d != '2025-11-28']; sd = np.array([C.real_mom(s, d) for d in ds]).std(0, ddof=1)
        r = {'sym': s, 'era': e, 'J': {}, 'z': {}, 'z2': {}}
        G = {a: (lambda d, a=a: mom(a, s, d)) for a in ('m3qdrktv', 'm3')}
        if s in P.B8:
            G['m3qdrktv_hf'] = lambda d: mom('m3qdrktv_hf', s, d); G['tf'] = tf(s, e); G['abides3'] = abides3(s, e, ds)
        for a, g in G.items():
            J, z = jz(g, s, ds, sd)
            if J is not None: r['J'][a] = J; r['z'][a] = z.mean(0).tolist(); r['z2'][a] = (z ** 2).mean(0).tolist()
        rows.append(r)
    T = {f'{a}<{b}': dict(test(rows, a, b), id=k) for k, (a, b) in TESTS.items()}
    ok = {k: v['p'] for k, v in T.items() if 'p' in v}; H = holm(ok)
    for k in T:
        if k in H: T[k]['p_holm'] = H[k]
    Path(OUT).write_text(json.dumps({'rows': rows, 'tests': T, 'note': 'post hoc, after the sealed run; Holm over the comparisons present'}, indent=1))
    for a in ('m3qdrktv', 'm3', 'm3qdrktv_hf', 'tf', 'abides3'):
        J = [r['J'][a] for r in rows if a in r['J'] and r['sym'] != 'BKNG']
        if J: print(f"{a:12s} n {len(J):3d} median J {np.median(J):9.2f}  max {max(J):10.3g}  J>100 {sum(x > 100 for x in J)}")
    for k, v in T.items(): print(k, {x: (round(y, 5) if isinstance(y, float) else y) for x, y in v.items()})


if __name__ == '__main__':
    main()
