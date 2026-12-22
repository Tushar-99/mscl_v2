"""Scenario library of the live twin (rule fixed in reports/live_twin.md on 21 Dec ~20:05, before any oracle run of
the second design).

    scenarios.py library JACOBIAN HEADROOM ASM_DIR OUT.json
    scenarios.py devrun LIBRARY.json HEADROOM ASM_DIR OUT_DIR PROCS [ARMS]   ARMS scn (default), orc, gen, comma list
    scenarios.py score LIBRARY.json HEADROOM ASM_DIR SCN_DIR [OUT.json]

Classes of a half hour, from the real window against the same half hour of the stock-era's other days (z = (real -
usual) / across-day sd, as in score.py): volatile (volatility z >= the development 90th percentile), thin (mean of the
two best-size z's <= 10th percentile), wide (spread z >= 90th), busy / quiet (mean of the six rate z's >= 90th /
<= 10th). Thresholds are set on the development windows and frozen in the library.

Oracle knobs of a window (no run needed): one full damped least-squares step from the assimilated knobs theta_k toward
the window's own real targets (rates, best sizes, spread), theta_or = theta_k - (A'A + lam I)^-1 A'e_k, A the response
at theta_k (`assim.jac_at`) in z units, e_k the twin's error on the window, clipped to [-2.5, 2.5] (as `assim.oracle`).
Shift of class c: element-wise median over its development windows of theta_or - theta_k. Scenario c deployed live:
theta_k + shift_c, clipped to [-2, 2]. Development check (devrun): the class-c windows of the development stocks with
the shift estimated without the window's stock (leave-stock-out); arm orc (theta_or itself) is the ceiling."""
import json, os, sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parent))
import assim as A  # noqa: E402
from score import boot_mean_diff, nm  # noqa: E402

CLASSES = ('volatile', 'thin', 'wide', 'busy', 'quiet')
NAMES = A.NAMES; IX = {n: i for i, n in enumerate(NAMES)}
FREE = [9, 10, 11, 12]


def windows(jpath, hpath, asm_dir):
    """per assimilated window k >= 1: real z vs the usual, twin knobs, oracle knobs, twin runs"""
    JS = {k: np.array(v, float) for k, v in json.loads(Path(jpath).read_text()).items() if k in ('J', 'J_up', 'J_dn')}
    H = json.loads(Path(hpath).read_text()); out = []
    for f in sorted(Path(asm_dir).glob('*_*.json')):
        if f.name.startswith('jac'): continue
        R = json.loads(f.read_text()); s, e, d = R['unit'].split('/'); D = H[f'{s}/{e}']
        for k, w in R['windows'].items():
            k = int(k)
            if k == 0: continue
            runs = np.array([v for v in w['runs'].values() if isinstance(v, list)], float)
            if len(runs) < len(w['runs']) or len(runs) < 3: continue
            X = np.array([D[x][k] for x in D], float); sd = np.nanstd(X, 0, ddof=1)
            real = np.array(D[d][k], float); usual = np.nanmean(np.array([D[x][k] for x in D if x != d], float), 0)
            th = np.array(w['theta'], float); e_k = (np.nanmean(runs, 0) - real) / sd; Jz = A.jac_at(JS, th) / sd[:, None]
            ok = np.isfinite(e_k) & np.isfinite(Jz).all(1) & np.isin(np.arange(13), A.ORC_TARGETS); M = Jz[ok]
            th_or = np.clip(th - np.linalg.solve(M.T @ M + A.LAM * np.eye(4), M.T @ e_k[ok]), -2.5, 2.5)
            out.append({'sym': s, 'era': e, 'day': d, 'k': k, 'z': ((real - usual) / sd).tolist(), 'theta': th.tolist(),
                        'theta_or': th_or.tolist(), 'asm': np.nanmean(runs, 0).tolist(), 'real': real.tolist(), 'sd': sd.tolist()})
    return out


def scores(W):
    Z = np.array([w['z'] for w in W])
    return {'volatile': Z[:, IX['rv']], 'thin': np.nanmean(Z[:, [IX['L1b'], IX['L1a']]], 1), 'wide': Z[:, IX['sprd']],
            'busy': np.nanmean(Z[:, :6], 1), 'quiet': np.nanmean(Z[:, :6], 1)}


def members(W, thr):
    S = scores(W)
    return {c: (S[c] >= thr[c]) if c in ('volatile', 'wide', 'busy') else (S[c] <= thr[c]) for c in CLASSES}


def library(jpath, hpath, asm_dir, out):
    W = windows(jpath, hpath, asm_dir); S = scores(W)
    thr = {c: float(np.nanpercentile(S[c], 90 if c in ('volatile', 'wide', 'busy') else 10)) for c in CLASSES}
    M = members(W, thr); dth = np.array([np.array(w['theta_or']) - np.array(w['theta']) for w in W])
    syms = sorted({w['sym'] for w in W}); shift, loso, n = {}, {}, {}
    # control added 22 Dec before any scenario run (secondary, does not change the fixed rule): the generic shift, median
    # over all development windows; a class shift that only repeats it carries no stress-specific content
    gen = np.median(dth, 0).tolist(); gen_loso = {s: np.median(dth[np.array([w['sym'] != s for w in W])], 0).tolist() for s in syms}
    print(f'{"generic":9s} windows {len(W):4d}  ' + ' '.join(f'{kn} {v:+.2f}' for kn, v in zip(A.T.KNOBS, gen)))
    for c in CLASSES:
        m = M[c]; shift[c] = np.median(dth[m], 0).tolist(); n[c] = int(m.sum())
        loso[c] = {s: np.median(dth[m & np.array([w['sym'] != s for w in W])], 0).tolist() for s in syms}
        print(f'{c:9s} windows {n[c]:4d}  threshold {thr[c]:+.2f}  shift ' + ' '.join(f'{kn} {v:+.2f}' for kn, v in zip(A.T.KNOBS, shift[c])))
    Path(out).write_text(json.dumps({'classes': list(CLASSES), 'threshold': thr, 'shift': shift, 'shift_leave_stock_out': loso,
                                     'shift_generic': gen, 'shift_generic_leave_stock_out': gen_loso,
                                     'n_windows': n, 'knobs': list(A.T.KNOBS), 'jacobian': str(jpath), 'asm_dir': str(asm_dir),
                                     'rule': 'reports/live_twin.md, scenario library fixed 21 Dec ~20:05'}, indent=1))


def devrun(lpath, hpath, asm_dir, out_dir, procs, arms='scn'):
    Lb = json.loads(Path(lpath).read_text()); W = windows(Lb['jacobian'], hpath, asm_dir); M = members(W, Lb['threshold'])
    out = Path(out_dir); jobs = []; dest = {}
    for c in CLASSES:
        for w, m in zip(W, M[c]):
            if not m: continue
            todo = []
            if 'scn' in arms.split(','):
                # development stocks: shift estimated without the window's stock; other (sealed) stocks: the frozen shift
                todo.append((f'scn{c}', np.clip(np.array(w['theta']) + np.array(Lb['shift_leave_stock_out'][c].get(w['sym'], Lb['shift'][c])), -2, 2)))
            if 'orc' in arms.split(','):
                todo.append(('orc', np.array(w['theta_or'])))
            if 'gen' in arms.split(','):
                todo.append(('gen', np.clip(np.array(w['theta']) + np.array(Lb['shift_generic_leave_stock_out'].get(w['sym'], Lb['shift_generic'])), -2, 2)))
            for arm, th in todo:
                t = A.hm('09:45') + w['k'] * A.L; f = out / arm / f'{w["sym"]}_{w["day"]}_{t // A.NS}.json'
                if f.exists() or (arm, w['sym'], w['day'], w['k']) in dest: continue
                dest[(arm, w['sym'], w['day'], w['k'])] = (f, th.tolist())
    keys = sorted(dest)  # env SCN_SHARD=i/n: this process runs every n-th window from the i-th
    if os.environ.get('SCN_SHARD'):
        i, n = map(int, os.environ['SCN_SHARD'].split('/')); keys = keys[i::n]
    for key in keys:
        jobs += [(key[1], key[2], key[3], dest[key][1], seed, key[0]) for seed in A.SEEDS]
    print('scenario runs', len(jobs), flush=True); R = {}
    with ProcessPoolExecutor(int(procs)) as ex:
        for s, d, k, tag, seed, m in ex.map(A.sim, jobs, chunksize=1):
            key = (tag, s, d, k); R.setdefault(key, {})[seed] = m
            if len(R[key]) == len(A.SEEDS):
                f, th = dest[key]; f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text(json.dumps({'arms': {tag: R.pop(key)}, 'theta': th}))


def score(lpath, hpath, asm_dir, scn_dir, out=None):
    Lb = json.loads(Path(lpath).read_text()); W = windows(Lb['jacobian'], hpath, asm_dir); M = members(W, Lb['threshold'])
    res = {}
    for c in CLASSES:
        rows = []
        for w, m in zip(W, M[c]):
            if not m: continue
            t = A.hm('09:45') + w['k'] * A.L; real, sd = np.array(w['real']), np.array(w['sd'])
            row = {'sym': w['sym'], 'era': w['era'], 'day': w['day'], 'k': w['k'], 'J': {}, 'Jn': {}}
            F = {'asm': np.array(w['asm'])}
            for arm in (f'scn{c}', 'orc', 'gen'):
                f = Path(scn_dir) / arm / f'{w["sym"]}_{w["day"]}_{t // A.NS}.json'
                if f.exists():
                    r = json.loads(f.read_text())['arms'][arm]; runs = np.array([v for v in r.values() if isinstance(v, list)], float)
                    if len(runs) == len(r): F['scn' if arm.startswith('scn') else arm] = np.nanmean(runs, 0)
            for a, x in F.items():
                z = (x - real) / sd; row['J'][a] = nm(z ** 2); row['Jn'][a] = nm(z[FREE] ** 2)
            rows.append(row)
        res[c] = {}
        print(f'\n== {c}: windows {len(rows)} (with the scenario run {sum("scn" in r["J"] for r in rows)})')
        for a in ('asm', 'scn', 'gen', 'orc'):
            v = [r['J'][a] for r in rows if a in r['J']]; vn = [r['Jn'][a] for r in rows if a in r['Jn']]
            if v: print(f'  {a:4s} J median {np.median(v):.2f} mean {np.mean(v):.2f}   Jn median {np.median(vn):.2f} mean {np.mean(vn):.2f}')
        for a, b in (('scn', 'asm'), ('orc', 'asm'), ('gen', 'asm'), ('scn', 'gen')):
            for key in ('J', 'Jn'):
                e, lo, hi = boot_mean_diff(rows, a, b, key)
                res[c][f'{key}_{a}-{b}'] = [e, lo, hi]
                if np.isfinite(e): print(f'  {key:2s} {a} - {b} {e:+.2f} [{lo:+.2f}, {hi:+.2f}]')
        d = res[c].get('J_scn-asm'); dn = res[c].get('Jn_scn-asm')  # the fixed rule
        if d and np.isfinite(d[0]):
            res[c]['realistic'] = bool(d[2] < 0 and dn[2] < 0.25)
            print(f'  realistic by the fixed rule (J CI below 0 and Jn CI upper end below +0.25): {res[c]["realistic"]}')
        g = res[c].get('J_scn-gen')
        if g and np.isfinite(g[0]):
            res[c]['stress_specific'] = bool(g[2] < 0)
            print(f'  stress-specific (secondary control: J below the generic shift, CI below 0): {res[c]["stress_specific"]}')
    if out: Path(out).write_text(json.dumps(res, indent=1))


if __name__ == '__main__':
    c = sys.argv[1]
    if c == 'library': library(*sys.argv[2:])
    elif c == 'devrun': devrun(*sys.argv[2:])
    elif c == 'score': score(*sys.argv[2:])
