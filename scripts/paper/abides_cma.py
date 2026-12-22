"""CMA-ES calibration of ABIDES (abides_v3.py) on one fold's training days, then the chosen configuration on the other half.

    abides_cma.py SYM/ERA FOLD PROCS [search|test|both]

Objective = the selection rule of the earlier random search (paper_tables.abides): mean over training days and the 13 moments
of ((simulated - real) / real across-day sd)^2, one simulation at the stock-era's mean price per configuration. Start: the
configuration the random search chose for this fold. (mu/mu_w, lambda)-CMA-ES (Hansen 2016) on the unit cube of
abides_v3.SPACE, lambda = 12, 10 generations (121 simulations with the start). A simulation that fails, exceeds the memory limit
or the time limit ranks last. Resumable: every simulation and the state after each generation are on disk."""
import json, os, subprocess, sys, zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np
u, FOLD, PROCS = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]); MODE = sys.argv[4] if len(sys.argv) > 4 else 'both'
SET = os.environ.get('SET', 'dev'); sys.argv = ['paper_tables.py', SET, '/dev/null']; sys.path.insert(0, '.'); sys.path.insert(0, 'python')
from paper_tables import C, folds, days_with_tables, abides as v2_choice  # noqa: E402
sys.path.insert(0, 'python/mscl_v2/baselines'); import abides_v3 as V3  # noqa: E402  (numpy only at import)
LAM, GEN, SIG0 = int(os.environ.get('CMA_LAMBDA', 12)), int(os.environ.get('CMA_GEN', 10)), .2
TLIM, VLIM = int(os.environ.get('CMA_TLIM', 2400)), int(os.environ.get('CMA_VLIM', 12_000_000))
PY = '/wd/users/s24124/mscl/env_abides/bin/python'
s, e = u.split('/'); ROOT = Path('baselines/abides3'); D = ROOT / 'cma' / f'{s}_{e}_f{FOLD}'; D.mkdir(parents=True, exist_ok=True)
real = json.loads(Path('baselines/abides/real_moments.json').read_text())
ALL = days_with_tables(s, e); F = [[d for d in x if d in set(ALL)] for x in folds(e)]
X = np.array([C.real_mom(s, d) for d in F[FOLD]]); SD = np.array([C.real_mom(s, d) for d in ALL]).std(0, ddof=1)
PRICE = int(np.mean([v['price_cents'] for k, v in real.items() if k.startswith(u + '/')]))
ENV = {k: v for k, v in os.environ.items() if k != 'PYTHONPATH'}


def sim(out, price, seed, cfg):
    if not out.exists():
        r = subprocess.run(['bash', '-c', f'ulimit -v {VLIM}; exec timeout {TLIM} {PY} -W ignore python/mscl_v2/baselines/abides_v3.py eval {out} {price} {seed} \'{json.dumps(cfg)}\''],
                           env=ENV, capture_output=True, text=True)
        if r.returncode:
            out.with_suffix('.fail').write_text(json.dumps({'rc': r.returncode, 'err': r.stderr[-400:], 'cfg': cfg}))
            return None
    return json.loads(out.read_text())


def score(r):
    return float((((np.array(r['m']) - X) / SD) ** 2).mean()) if r is not None and np.all(np.isfinite(r['m'])) else np.inf


def evaluate(tag, U, seeds):
    with ThreadPoolExecutor(PROCS) as ex:
        R = list(ex.map(lambda a: sim(D / f'{a[0]}.json', PRICE, a[2], V3.decode(a[1])), [(f'{tag}_{k}', x, sd) for k, (x, sd) in enumerate(zip(U, seeds))]))
    return np.array([score(r) for r in R])


def search():
    n = len(V3.SPACE); mu = LAM // 2; w = np.log(mu + .5) - np.log(np.arange(1, mu + 1)); w /= w.sum(); me = 1 / (w ** 2).sum()
    cc = (4 + me / n) / (n + 4 + 2 * me / n); cs = (me + 2) / (n + me + 5); c1 = 2 / ((n + 1.3) ** 2 + me)
    cm = min(1 - c1, 2 * (me - 2 + 1 / me) / ((n + 2) ** 2 + me)); ds = 1 + 2 * max(0, np.sqrt((me - 1) / (n + 1)) - 1) + cs; chi = np.sqrt(n) * (1 - 1 / (4 * n) + 1 / (21 * n * n))
    st = D / 'state.json'
    if st.exists():
        S = json.loads(st.read_text()); m, sig, Cv, pc, ps, g0 = np.array(S['m']), S['sigma'], np.array(S['C']), np.array(S['pc']), np.array(S['ps']), S['gen']
    else:
        c0, _ = v2_choice(s, e, FOLD); start = V3.from_v2(V3_draw(c0)); m = V3.encode(start)
        evaluate('g00_start', [m], [50_000 + 1000 * FOLD]); sig, Cv, pc, ps, g0 = SIG0, np.eye(n), np.zeros(n), np.zeros(n), 0
        (D / 'start.json').write_text(json.dumps({'v2_choice': c0, 'cfg': start}))
    for g in range(g0, GEN):
        rng = np.random.default_rng([zlib.crc32(u.encode()), FOLD, g]); ev, B = np.linalg.eigh(Cv); Dg = np.sqrt(np.maximum(ev, 1e-20))
        Z = rng.standard_normal((LAM, n)); Y = Z * Dg @ B.T; U = m + sig * Y
        f = evaluate(f'g{g + 1:02d}', U, [50_000 + 1000 * FOLD + 100 * (g + 1) + k for k in range(LAM)]) + 1e3 * ((U - np.clip(U, 0, 1)) ** 2).sum(1)
        o = np.argsort(f, kind='stable')[:mu]; yw = w @ Y[o]; m = m + sig * yw
        Ci = B @ np.diag(1 / Dg) @ B.T; ps = (1 - cs) * ps + np.sqrt(cs * (2 - cs) * me) * Ci @ yw
        hs = np.linalg.norm(ps) / np.sqrt(1 - (1 - cs) ** (2 * (g + 1))) / chi < 1.4 + 2 / (n + 1)
        pc = (1 - cc) * pc + hs * np.sqrt(cc * (2 - cc) * me) * yw
        Cv = (1 - c1 - cm) * Cv + c1 * (np.outer(pc, pc) + (1 - hs) * cc * (2 - cc) * Cv) + cm * (Y[o].T * w) @ Y[o]; Cv = (Cv + Cv.T) / 2
        sig = float(sig * np.exp(cs / ds * (np.linalg.norm(ps) / chi - 1)))
        st.write_text(json.dumps({'m': m.tolist(), 'sigma': sig, 'C': Cv.tolist(), 'pc': pc.tolist(), 'ps': ps.tolist(), 'gen': g + 1}))
        print(u, FOLD, 'generation', g + 1, 'best', np.round(np.sort(f)[:3], 3).tolist(), 'finite', int(np.isfinite(f).sum()), 'sigma', round(sig, 3), flush=True)
    L = [(score(json.loads(p.read_text())), p.stem) for p in sorted(D.glob('g*.json'))]
    J, k = min(L); c = json.loads((D / f'{k}.json').read_text())['cfg']
    (D / 'chosen.json').write_text(json.dumps({'J_train': J, 'id': k, 'cfg': c, 'evaluated': len(L), 'failed': len(list(D.glob('g*.fail')))}))
    print(u, FOLD, 'chosen', k, 'J_train', round(J, 3), 'of', len(L), flush=True)


def V3_draw(c0):
    sys.path.insert(0, 'python/mscl_v2/baselines'); import abides_v2 as V2
    return V2.draw(c0) if c0 else {}


def test():
    c = json.loads((D / 'chosen.json').read_text())['cfg']; T = ROOT / 'test' / f'{s}_{e}_f{FOLD}'
    jobs = [(T / f'{d}_s{k}.json', real[f'{u}/{d}']['price_cents'], 7000 + k, c) for d in F[1 - FOLD] for k in (1, 2)]
    with ThreadPoolExecutor(PROCS) as ex: R = list(ex.map(lambda a: sim(*a), jobs))
    print(u, FOLD, 'test', sum(r is not None for r in R), 'of', len(R), flush=True)


if __name__ == '__main__':
    if MODE in ('search', 'both'): search()
    if MODE in ('test', 'both'): test()
