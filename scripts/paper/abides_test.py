"""abides_test.py UNIT JOBS : for a stock-era, test days simulated with the configuration chosen on the other half, and as published"""
import os, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
u, J = sys.argv[1], int(sys.argv[2]); s, e = u.split('/'); sys.argv = ['x', os.environ.get('SET', 'dev'), '/dev/null', 'noanalysis']
sys.path.insert(0, '.'); sys.path.insert(0, 'python')
from paper_tables import abides, folds, days_with_tables
F = [[d for d in x if d in set(days_with_tables(s, e))] for x in folds(e)]; T = set()
for f in (0, 1):
    c, n = abides(s, e, f); print(u, 'fold', f, 'chosen', c, 'of', n, 'usable configurations', flush=True)
    T |= {(g, d, k) for d in F[1 - f] for g in (c, 0) for k in (1, 2)}
env = {k: v for k, v in os.environ.items() if k != 'PYTHONPATH'}
def run(t):
    g, d, k = t
    r = subprocess.run(['bash', '-c', f'ulimit -v 11000000; exec timeout 7200 /wd/users/s24124/mscl/env_abides/bin/python -W ignore abides_v2.py test {u}/{d} {g} {k}'], env=env, capture_output=True, text=True)
    return t, r.returncode, r.stderr[-200:] if r.returncode else ''
with ThreadPoolExecutor(J) as ex:
    for r in ex.map(run, sorted(T)): print(*r, flush=True)
print('test done', u)
