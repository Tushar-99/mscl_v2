"""Assimilating live twin: after every half hour the four knobs of `live.knobs` move to cancel part of the twin's own
error on the half hour that just ended (data assimilation; live intraday twin, step 3 second design).

    assim.py jac UNITS_FILE OUT_DIR PROCS [N_WINDOWS]       perturbation runs for the response matrix (development;
                                                             env ASM_JAC_KNOBS=mkt re-measures listed knobs only)
    assim.py fitjac OUT_DIR [BASE_DIR]                       -> OUT_DIR/jacobian.json (one-sided slopes with BASE_DIR)
    assim.py run JACOBIAN HEADROOM OUT_DIR PROCS UNIT[,UNIT...]
    assim.py windows OUT_DIR WINDOWS_DIR                    per-window files for scripts/twin/score.py
    assim.py oracle JACOBIAN HEADROOM ASM_DIR OUT_DIR PROCS  scenario realism (arm orc, see `oracle`)
    assim.py bias HEADROOM ASM_DIR FC_DIR OUT.json            time-of-day profile of the static twin's error (third design)

Why: the paper model's error on a half hour persists into the next one on the same day (correlation of the errors
0.75-0.87 for rates, best sizes, price changes, volatility; 0.65 for the spread; development, 1 680 pairs), and scaling
event classes separately breaks the book while business time does not (reports/live_twin.md).

Response matrix: on N development windows (stratified sample of the pass-1 windows) each knob is set to +-delta alone,
3 seeds each; J[:, i] = (mean stats at +delta - mean at -delta) / (2 delta), pooled over windows (13 x 4).

Run (per stock-day, in time order, as a desk would): theta_0 = 0. For k = 0 .. 11 the twin runs window k from the real
book at its start with theta_k (6 seeds); its error e_k = mean of the runs - real window k (known at the end of k) in
units of the across-day sd of the window; theta_{k+1} = theta_k - gain (J'WJ + lam I)^-1 J'W e_k, J and e in the same
units, W the targets: the six rates, the two best sizes and the spread (first design; the second adds price changes
and volatility and takes J at theta_k from one-sided slopes, `jac_at`). Window k + 1 is the forecast made at its start."""
import json, os, sys, time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import numpy as np
sys.path.insert(0, 'python')
from mscl_v2.twin import live as T  # noqa: E402
from mscl_v2.twin.winstats import NAMES, NS, hm  # noqa: E402

MODEL = os.environ.get('TWIN_MODEL', 'm3qdrktv'); FS = os.environ.get('FLOWSIM', 'bin/flow-sim-a')
WORK = Path(os.environ.get('TWIN_WORK', 'data/flow/twin_work'))
L = 30 * 60 * NS; DELTA = np.array([0.4, 0.4, 1.0, 0.5])
ORC_TARGETS = list(range(9))  # the oracle's targets: rates, L1b, L1a, sprd (sign memory, price changes, volatility free)
# the assimilation's targets (env ASM_TARGETS; second design: + price changes and volatility, which the knobs move and
# the strategies need; the forecast is scored on the next half hour, so targets are not fitted to the scored window)
TARGETS = [int(x) for x in os.environ.get('ASM_TARGETS', ','.join(map(str, range(9)))).split(',')]
GAIN, LAM, STEP_CAP = float(os.environ.get('ASM_GAIN', '0.8')), float(os.environ.get('ASM_LAM', '0.1')), 1.0
# per-knob gain multipliers (env ASM_KGAIN; second design: the spread knob overshot in the first run, lag-1 correlation of
# its steps -0.52 against +0.02 to +0.14 for the others, so its gain is halved; reports/live_twin.md)
KGAIN = np.array([float(x) for x in os.environ.get('ASM_KGAIN', '1,1,1,1').split(',')])
SEEDS = [int(x) for x in os.environ.get('TWIN_SEEDS', '1,2,3,4,5,6').split(',')]
# third design: time-of-day profile of the static twin's error (`bias`), env ASM_BIAS = its file; the innovation is
# e_k - b_k + b_{k+1} (the model's usual error now is not the day's, and its usual error next half hour is expected)
BIAS = json.loads(Path(os.environ['ASM_BIAS']).read_text()) if os.environ.get('ASM_BIAS') else None


def sim(a):
    sym, day, k, theta, seed, tag = a
    t = hm('09:45') + k * L
    p = T.knobs(T.base_params(MODEL, sym, day), theta, t, t + L)
    try:
        m = T.forward(FS, MODEL, sym, day, t, L, 9000 + 100 * k + seed, p, WORK).tolist()
    except Exception as e:  # noqa: BLE001
        m = repr(e)[:200]
    return sym, day, k, tag, seed, m


def jac(units_file, out, procs, n=60):
    out = Path(out); out.mkdir(parents=True, exist_ok=True); U = Path(units_file).read_text().strip().split(',')
    rng = np.random.default_rng(20261221); pick = rng.choice(len(U), int(n), replace=False)
    W = [(U[i].split('/')[0], U[i].split('/')[2], int(rng.integers(1, 12))) for i in sorted(pick)]
    only = [T.KNOBS.index(x) for x in os.environ['ASM_JAC_KNOBS'].split(',')] if os.environ.get('ASM_JAC_KNOBS') else range(4)
    jobs = [(s, d, k, (DELTA * sg * np.eye(4)[i]).tolist(), seed, f'{T.KNOBS[i]}{"+" if sg > 0 else "-"}')
            for s, d, k in W for i in only for sg in (1, -1) for seed in (1, 2, 3)]
    print('windows', len(W), 'runs', len(jobs), flush=True); R = []
    with ProcessPoolExecutor(int(procs)) as ex:
        for r in ex.map(sim, jobs, chunksize=1):
            R.append(r)
    f = out / 'jac_runs.json'
    if f.exists():  # re-measure some knobs only (ASM_JAC_KNOBS): keep the other knobs' runs, same windows
        old = json.loads(f.read_text()); assert [tuple(w) for w in old['windows']] == [tuple(w) for w in W]
        R = [r for r in old['runs'] if T.KNOBS.index(r[3][:-1]) not in only] + R
    f.write_text(json.dumps({'windows': W, 'delta': DELTA.tolist(), 'runs': R}))


def fitjac(out, base_dir=None):
    """J: median over windows of central differences; with BASE_DIR (the static twin's runs of the same windows and
    seeds, forecast.py pass 1) also the one-sided slopes J_up = (+delta - 0) / delta and J_dn = (0 - -delta) / delta:
    the market-order knob (excitation near its stability bound upward) and the spread knob are strongly asymmetric."""
    out = Path(out); D = json.loads((out / 'jac_runs.json').read_text()); runs = {}
    for s, d, k, tag, seed, m in D['runs']:
        if isinstance(m, list): runs.setdefault((s, d, k, tag), {})[seed] = m
    J = np.zeros((13, 4)); Ju = np.full((13, 4), np.nan); Jd = np.full((13, 4), np.nan)
    base = {}
    if base_dir:
        for s, d, k in map(tuple, D['windows']):
            f = Path(base_dir) / f'{s}_{d}_{(hm("09:45") + k * L) // NS}.json'
            if f.exists():
                b = json.loads(f.read_text())['arms'].get('static', {}); base[(s, d, k)] = {int(x): v for x, v in b.items() if isinstance(v, list)}
    for i, kn in enumerate(T.KNOBS):
        c, u, dn = [], [], []
        for s, d, k in map(tuple, D['windows']):
            p, m = runs.get((s, d, k, kn + '+'), {}), runs.get((s, d, k, kn + '-'), {})
            if p and m:
                c.append((np.nanmean(list(p.values()), 0) - np.nanmean(list(m.values()), 0)) / (2 * DELTA[i]))
            b = base.get((s, d, k), {}); sd = [x for x in b if x in p and x in m]
            if len(sd) >= 2:
                B = np.nanmean([b[x] for x in sd], 0)
                u.append((np.nanmean([p[x] for x in sd], 0) - B) / DELTA[i]); dn.append((B - np.nanmean([m[x] for x in sd], 0)) / DELTA[i])
        J[:, i] = np.nanmedian(c, 0)
        if u:
            Ju[:, i], Jd[:, i] = np.nanmedian(u, 0), np.nanmedian(dn, 0)
        print(f'{kn:7s} windows {len(c)} ({len(u)} with base)  ' + ' '.join(f'{n} {v:+.2f}' for n, v in zip(NAMES, J[:, i])))
    (out / 'jacobian.json').write_text(json.dumps({'J': J.tolist(), 'J_up': Ju.tolist(), 'J_dn': Jd.tolist(), 'knobs': list(T.KNOBS),
                                                   'stats': NAMES, 'delta': DELTA.tolist(), 'base': str(base_dir),
                                                   'note': 'median over windows of central (J) and one-sided (J_up, J_dn) differences, raw statistic units per log knob'}))


def jac_at(JS, th):
    """response matrix at the knobs th: each knob's column is its one-sided slope on the side th is on (central at 0)"""
    J = JS['J'].copy()
    if 'J_up' in JS:
        for i in range(4):
            if th[i] > 0 and np.isfinite(JS['J_up'][:, i]).all(): J[:, i] = JS['J_up'][:, i]
            if th[i] < 0 and np.isfinite(JS['J_dn'][:, i]).all(): J[:, i] = JS['J_dn'][:, i]
    return J


def run(jpath, hpath, out, procs, units):
    JS = {k: np.array(v, float) for k, v in json.loads(Path(jpath).read_text()).items() if k in ('J', 'J_up', 'J_dn')}
    H = json.loads(Path(hpath).read_text())
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    days = [u.split('/') for u in units if not (out / f'{u.split("/")[0]}_{u.split("/")[2]}.json').exists()]
    theta = {(s, d): np.zeros(4) for s, e, d in days}; res = {(s, d): {} for s, e, d in days}
    with ProcessPoolExecutor(int(procs)) as ex:
        for k in range(12):  # all stock-days advance together, window by window (each day in its own time order)
            jobs = [(s, d, k, theta[(s, d)].tolist(), seed, 'asm') for s, e, d in days for seed in SEEDS]
            t1 = time.time(); R = {}
            for s, d, kk, tag, seed, m in ex.map(sim, jobs, chunksize=1):
                R.setdefault((s, d), {})[seed] = m
            for s, e, d in days:
                D = H[f'{s}/{e}']; X = np.array([D[x][k] for x in D], float); sd = np.nanstd(X, 0, ddof=1)
                runs = np.array([v for v in R[(s, d)].values() if isinstance(v, list)], float)
                res[(s, d)][k] = {'theta': theta[(s, d)].tolist(), 'runs': R[(s, d)]}
                if len(runs) < 3:
                    continue  # theta unchanged after a failed window
                e_k = (np.nanmean(runs, 0) - np.array(D[d][k], float)) / sd
                if BIAS is not None and k + 1 < 12:  # leave-stock-out profile on development stocks, else all of them
                    b = np.array(BIAS.get(s, BIAS['all']), float); e_k = e_k - b[k] + b[k + 1]
                Jz = jac_at(JS, theta[(s, d)]) / sd[:, None]; w = np.zeros(13); w[TARGETS] = 1.0; ok = np.isfinite(e_k) & np.isfinite(Jz).all(1) & (w > 0)
                A = Jz[ok]; step = -GAIN * KGAIN * np.linalg.solve(A.T @ A + LAM * np.eye(4), A.T @ e_k[ok])
                theta[(s, d)] = np.clip(theta[(s, d)] + np.clip(step, -STEP_CAP, STEP_CAP), -2.0, 2.0)
            print(f'window {k}: {len(jobs)} runs, {time.time() - t1:.0f} s; mean |theta| {np.mean([np.abs(v) for v in theta.values()], 0).round(2).tolist()}', flush=True)
    for s, e, d in days:
        (out / f'{s}_{d}.json').write_text(json.dumps({'unit': f'{s}/{e}/{d}', 'windows': res[(s, d)], 'gain': GAIN, 'kgain': KGAIN.tolist(), 'lam': LAM, 'model': MODEL, 'targets': TARGETS,
                                                       'jacobian': str(jpath), 'bias': os.environ.get('ASM_BIAS'),
                                                       'bias_key': (s if s in BIAS else 'all') if BIAS else None}))


if __name__ == '__main__':
    c = sys.argv[1]
    if c == 'jac':
        jac(*sys.argv[2:])
    elif c == 'fitjac':
        fitjac(*sys.argv[2:])
    elif c == 'run':
        run(sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5], sys.argv[6].split(','))


def oracle(jpath, hpath, asm_dir, out_dir, procs):
    """scenario realism: for every window k >= 1 of the assimilation run, one full step (gain 1) from the knobs theta_k
    toward the window's own real targets (six rates, best sizes, spread; known only afterwards), using the mean of the
    twin's runs on the window: theta_or = theta_k - (J'WJ + lam I)^-1 J'W e_k. The book statistics that are not targets
    (sign memory, price changes, volatility) are then compared with the real window: given the flow, sizes and spread
    of a half hour (e.g. a stressed one), does the rest of the market follow? Writes OUT/SYM_DAY_TSEC.json, arm orc."""
    JS = {k: np.array(v, float) for k, v in json.loads(Path(jpath).read_text()).items() if k in ('J', 'J_up', 'J_dn')}
    H = json.loads(Path(hpath).read_text())
    out = Path(out_dir); out.mkdir(parents=True, exist_ok=True); jobs = []; TH = {}
    for f in sorted(Path(asm_dir).glob('*_*.json')):
        if f.name.startswith('jac'): continue
        R = json.loads(f.read_text()); s, e, d = R['unit'].split('/'); D = H[f'{s}/{e}']
        for k, w in R['windows'].items():
            k = int(k); t = hm('09:45') + k * L
            if k == 0 or (out / f'{s}_{d}_{t // NS}.json').exists(): continue
            runs = np.array([v for v in w['runs'].values() if isinstance(v, list)], float)
            if len(runs) < 3: continue
            X = np.array([D[x][k] for x in D], float); sd = np.nanstd(X, 0, ddof=1)
            e_k = (np.nanmean(runs, 0) - np.array(D[d][k], float)) / sd; Jz = jac_at(JS, np.array(w['theta'])) / sd[:, None]
            ok = np.isfinite(e_k) & np.isfinite(Jz).all(1) & np.isin(np.arange(13), ORC_TARGETS); A = Jz[ok]
            th = np.clip(np.array(w['theta']) - np.linalg.solve(A.T @ A + LAM * np.eye(4), A.T @ e_k[ok]), -2.5, 2.5)
            jobs += [(s, d, k, th.tolist(), seed, 'orc') for seed in SEEDS]; TH[(s, d, k)] = (th.tolist(), w['theta'])
    print('oracle runs', len(jobs), flush=True); R = {}
    with ProcessPoolExecutor(int(procs)) as ex:
        for s, d, k, tag, seed, m in ex.map(sim, jobs, chunksize=1):
            key = (s, d, k); R.setdefault(key, {})[seed] = m
            if len(R[key]) == len(SEEDS):
                t = hm('09:45') + k * L
                (out / f'{s}_{d}_{t // NS}.json').write_text(json.dumps({'arms': {'orc': R.pop(key)}, 'theta': TH[key][0],
                                                                         'theta_asm': TH[key][1]}))


def to_windows(asm_dir, out_dir, arm='asm'):
    """per-window files in the scorer's layout (OUT/SYM_DAY_TSEC.json, arms {arm: {seed: stats}}) for windows 1-11"""
    out = Path(out_dir); out.mkdir(parents=True, exist_ok=True); n = 0
    for f in Path(asm_dir).glob('*_*.json'):
        if f.name.startswith('jac'): continue
        R = json.loads(f.read_text()); sym, e, day = R['unit'].split('/')
        for k, w in R['windows'].items():
            k = int(k)
            if k == 0: continue
            t = hm('09:45') + k * L
            (out / f'{sym}_{day}_{t // NS}.json').write_text(json.dumps({'arms': {arm: w['runs']}, 'theta': w['theta']})); n += 1
    print('windows written', n)


def bias(hpath, asm_dir, fc_dir, out):
    """time-of-day profile of the static twin's error, z per window k and statistic, median over development windows
    (window 0 from the assimilation runs, whose knobs are 0 there; windows 1-11 from the static arm of the forecast
    runs); overall ('all', for the sealed stocks) and leaving out each development stock (for the development run)."""
    H = json.loads(Path(hpath).read_text()); unit_of = {(u.split('/')[0], d): u for u, D in H.items() for d in D}; Z = {}

    def add(sym, day, k, runs):
        D = H[unit_of[(sym, day)]]; sd = np.nanstd(np.array([D[x][k] for x in D], float), 0, ddof=1)
        with np.errstate(divide='ignore', invalid='ignore'):
            z = (np.nanmean(runs, 0) - np.array(D[day][k], float)) / sd
        z[~np.isfinite(z)] = np.nan; Z.setdefault((sym, k), []).append(z)
    for f in Path(asm_dir).glob('*_*.json'):
        if f.name.startswith('jac'): continue
        R = json.loads(f.read_text()); s, e, d = R['unit'].split('/'); w = R['windows'].get('0')
        if w and not any(w['theta']):
            runs = np.array([v for v in w['runs'].values() if isinstance(v, list)], float)
            if len(runs) == len(w['runs']): add(s, d, 0, runs)
    for f in Path(fc_dir).glob('*.json'):
        sym, day, t = f.stem.split('_'); k = (int(t) * NS - hm('09:45')) // L
        st = json.loads(f.read_text())['arms'].get('static')
        if st:
            runs = np.array([v for v in st.values() if isinstance(v, list)], float)
            if len(runs) == len(st): add(sym, day, int(k), runs)
    syms = sorted({s for s, _ in Z}); res = {}
    for leave in ['all'] + syms:
        B = np.zeros((12, 13))
        for k in range(12):
            zz = [z for (s, kk), lst in Z.items() if kk == k and s != leave for z in lst]
            if zz: B[k] = np.nan_to_num(np.nanmedian(np.array(zz), 0))
        res[leave] = B.round(4).tolist()
    Path(out).write_text(json.dumps(res))
    print('windows per k', [sum(len(v) for (s, kk), v in Z.items() if kk == k) for k in range(12)])
    print('profile (all), spread', np.array(res['all'])[:, 8].round(2).tolist())
    print('profile (all), best sizes', np.array(res['all'])[:, 6].round(2).tolist(), 'market orders', np.array(res['all'])[:, 4].round(2).tolist())


if __name__ == '__main__' and sys.argv[1] == 'windows':
    to_windows(*sys.argv[2:])
if __name__ == '__main__' and sys.argv[1] == 'bias':
    bias(*sys.argv[2:])
if __name__ == '__main__' and sys.argv[1] == 'oracle':
    oracle(*sys.argv[2:])
