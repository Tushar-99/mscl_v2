"""A large order inside the live twin (step 5, strategy 2): the cost a desk would forecast for a 30-minute TWAP that
starts now, and a check of that forecast against what the real half hour would have charged.

    execute.py run TASKS_FILE OUT_DIR PROCS      TASK = ARM SYM ERA DAY K THETA0,THETA1,THETA2,THETA3
    execute.py real UNITS_FILE OUT_DIR PROCS     the same quantities on the real days (this, previous and other days)
    execute.py summary OUT_DIR REAL_DIR [OUT.json]

Schedule: from the start t0 of half hour k, 360 children every 5 s (t0 + 1 s + 5 s i) at the opposite best, Q = phi x
V_hat shares (phi 0.1 % and 1 % of the day's volume, V_hat and sigma_hat estimated live from 09:45 to t0 and scaled by
the median full-day ratio of the stock-era's other days). Cost of a buy in basis points of the arrival mid m0:
  half-spread H = mean_i (ask_i - mid_i) / m0   (what crossing costs; predictable)
  drift       D = mean_i (mid_i - m0) / m0      (where the price goes while the order runs; risk)
  impact      I = mean_i shift_i / m0           (imposed square-root propagator, Y 0.75, tau0 1 s, the overlay of
                                                 crates/mscl-agents; deterministic given Q, V_hat, sigma_hat)
and the mirror image for a sell. The twin's runs carry no strategy: they are the counterfactual book, and the impact is
imposed on top of it (reports/live_twin.md: the simulator's own reaction to the strategy failed three pre-set rules).
Real reference: H and D of the real half hour, and as live forecasts of H the real previous half hour of the same day
(persist) and the same half hour of the stock-era's other days (usual)."""
import json, os, subprocess, sys, tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import numpy as np
from scipy.stats import t as stdt
sys.path.insert(0, 'python')
from mscl_v2.bench.tables import MKT, load_unit  # noqa: E402
from mscl_v2.exp.common import DATA, HALF_DAYS, real_stem  # noqa: E402
from mscl_v2.twin import live as T  # noqa: E402
from mscl_v2.twin.winstats import NS, hm  # noqa: E402

MODEL = os.environ.get('TWIN_MODEL', 'm3qdrktv'); FS = os.environ.get('FLOWSIM', 'bin/flow-sim-a')
WORK = Path(os.environ.get('TWIN_WORK', 'data/flow/twin_work'))
L = 30 * 60 * NS; SEEDS = [int(x) for x in os.environ.get('EX_SEEDS', '1,2,3,4,5,6,7,8').split(',')]
N_CH, DT_CH = 360, 5.0; PHIS = [1e-3, 1e-2]; Y, TAU0 = 0.75, 1.0
TICK = 100.0


def child_times(t0):
    return t0 + NS + (np.arange(N_CH) * DT_CH * NS).astype(np.int64)


def quotes(stem, t0, t1):
    """bid and ask (price units) at the child times, last grid values at or before each (None if a side is empty)"""
    g = load_unit(stem, t0 - 60 * NS, t1, parts=('grid',)).grid
    ok = (g['bid'] > 0) & (g['ask'] > 0); ts, b, a = g['ts'][ok], g['bid'][ok].astype(float), g['ask'][ok].astype(float)
    tc = child_times(t0); j = np.searchsorted(ts, tc, side='right') - 1
    j0 = np.searchsorted(ts, t0, side='right') - 1
    return b[j], a[j], (b[j0] + a[j0]) / 2  # bid, ask at children; arrival mid


def sim(a):
    arm, sym, day, k, theta, seed = a
    t0 = hm('09:45') + k * L
    p = T.knobs(T.base_params(MODEL, sym, day), theta, t0, t0 + L)
    for attempt in range(2):
        WORK.mkdir(parents=True, exist_ok=True)
        try:
            with tempfile.TemporaryDirectory(dir=WORK) as tmp:
                stem = Path(tmp) / 'run'; pp = Path(f'{stem}.params.json'); pp.write_text(json.dumps(p))
                cmd = [FS, str(DATA / 'nasdaq/itch' / day), sym, '--model', MODEL[:2], '--params', str(pp), '--from', str(t0),
                       '--to', str(t0 + L), '--seed', str(9000 + 100 * k + seed), '--out', str(stem)]
                r = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
                if r.returncode and 'No such file' in r.stderr and attempt == 0:
                    continue
                if r.returncode:
                    return arm, sym, day, k, seed, repr(r.stderr.strip().splitlines()[-1][:200] if r.stderr.strip() else r.returncode)
                b, a_, m0 = quotes(stem, t0, t0 + L)
                return arm, sym, day, k, seed, {'m0': m0, 'ask': ((a_ - m0) / TICK).round(2).tolist(), 'bid': ((m0 - b) / TICK).round(2).tolist()}
        except FileNotFoundError:
            if attempt:
                raise
    return arm, sym, day, k, seed, 'work directory removed twice'


def run(tasks_file, out, procs):
    out = Path(out); out.mkdir(parents=True, exist_ok=True); jobs = []
    for line in Path(tasks_file).read_text().strip().splitlines():
        arm, sym, era, day, k, th = line.split(); k = int(k)
        if not (out / f'{arm}_{sym}_{day}_{k}.json').exists():
            jobs += [(arm, sym, day, k, [float(x) for x in th.split(',')], s) for s in SEEDS]
    print('runs', len(jobs), flush=True); R = {}
    with ProcessPoolExecutor(int(procs)) as ex:
        for arm, sym, day, k, seed, m in ex.map(sim, jobs, chunksize=1):
            key = (arm, sym, day, k); R.setdefault(key, {})[seed] = m
            if len(R[key]) == len(SEEDS):
                (out / f'{arm}_{sym}_{day}_{k}.json').write_text(json.dumps({'runs': R.pop(key)}))


def early(sym, day, t1):
    """market-order volume and 1-min realised variance of the mid from 09:45 to t1 and over the whole session"""
    u = load_unit(real_stem(sym, day), parts=('flow', 'grid'), flow_cols=['kind', 'vis_qty', 'hid_qty'])
    f, g = u.flow, u.grid; out = []
    for te in (t1, u.t1):
        w = (f['ts'] >= u.t0) & (f['ts'] < te) & (f['kind'] == MKT); out.append(float(np.sum(f['vis_qty'][w]) + np.sum(f['hid_qty'][w])))
        gw = (g['ts'] >= u.t0) & (g['ts'] < te); b, a = g['bid'][gw].astype(float), g['ask'][gw].astype(float)
        two = (b > 0) & (a > 0); m = ((b + a) / 2)[two][::600]; lr = np.diff(np.log(m)); out.append(float(np.sum(lr * lr)))
    return out  # v_early, rv_early, v_full, rv_full


def _real(a):
    sym, era, day, days, ks = a
    try:
        res = {}
        E = {d: {k: early(sym, d, hm('09:45') + k * L) for k in ks} for d in days}
        for k in ks:
            t0 = hm('09:45') + k * L; o = [d for d in days if d != day]
            v_ratio = np.median([E[d][k][2] / E[d][k][0] for d in o]); rv_ratio = np.median([E[d][k][3] / E[d][k][1] for d in o])
            ve, re = E[day][k][0], E[day][k][1]
            win = {}
            for name, dd, tt in [('real', day, t0), ('prev', day, t0 - L)] + [(f'other:{d}', d, t0) for d in o]:
                b, a_, m0 = quotes(real_stem(sym, dd), tt, tt + L)
                win[name] = {'m0': m0, 'ask': ((a_ - m0) / TICK).round(2).tolist(), 'bid': ((m0 - b) / TICK).round(2).tolist()}
            res[k] = {'vday_hat': ve * v_ratio, 'sigma_rel_hat': float(np.sqrt(re * rv_ratio)), 'windows': win}
        return sym, day, res
    except Exception as e:  # noqa: BLE001
        return sym, day, repr(e)[:300]


def real(units_file, out, procs, ks='2,5,8,11'):
    H = json.loads(Path('twin/headroom_dev.json').read_text()) if Path('twin/headroom_dev.json').exists() else {}
    H.update(json.loads(Path(os.environ['EX_HEADROOM']).read_text()) if os.environ.get('EX_HEADROOM') else {})
    out = Path(out); out.mkdir(parents=True, exist_ok=True); ks = [int(x) for x in str(ks).split(',')]
    U = [(s, e, d, [x for x in sorted(H[f'{s}/{e}']) if x not in HALF_DAYS], ks)
         for s, e, d in (u.split('/') for u in Path(units_file).read_text().strip().split(','))
         if not (out / f'{s}_{d}.json').exists()]
    with ProcessPoolExecutor(int(procs)) as ex:
        for sym, day, res in ex.map(_real, U, chunksize=1):
            (out / f'{sym}_{day}.json').write_text(json.dumps(res)); print(sym, day, 'ok' if isinstance(res, dict) else res, flush=True)


def impact_bp(q, vday, sigma_rel):
    """mean imposed shift over the children (bp of m0) for Q = q shares: I(t) = k sum_j sqrt(q_j dt) (1 + (t - t_j)/tau0)^-1/2,
    k = Y sigma / (2 sqrt(tau0 V)), each child's flow entering at the check after it (as in the probe)"""
    tc = np.arange(N_CH) * DT_CH; qc = q / N_CH; k = Y * sigma_rel / (2 * np.sqrt(TAU0 * vday))
    s = [np.sum(np.sqrt(qc * DT_CH) / np.sqrt(1 + (t - (tc[:i] + DT_CH)) / TAU0)) if i else 0.0 for i, t in enumerate(tc)]
    return 1e4 * k * float(np.mean(s))


def parts(w, buy=True):
    a, b = np.array(w['ask'], float), np.array(w['bid'], float); m0 = w['m0']
    mid = (a - b) / 2; hs = (a + b) / 2  # mid - m0 and half-spread, ticks
    sg = 1.0 if buy else -1.0
    return 1e4 * TICK * np.nanmean(hs) / m0, 1e4 * TICK * sg * np.nanmean(mid) / m0


def summary(out_dirs, real_dir, out_json=None):
    R = {}
    for f in Path(real_dir).glob('*.json'):
        r = json.loads(f.read_text())
        if isinstance(r, dict):
            s, d = f.stem.split('_'); R.update({(s, d, int(k)): v for k, v in r.items()})
    rows = []
    for od in out_dirs.split(','):
        for f in Path(od).glob('*.json'):
            arm, s, d, k = f.stem.split('_'); k = int(k)
            if (s, d, k) not in R: continue
            ref = R[(s, d, k)]; W = ref['windows']
            runs = [m for m in json.loads(f.read_text())['runs'].values() if isinstance(m, dict)]
            if len(runs) < 4: continue
            for buy in (True, False):
                sim = np.array([parts(m, buy) for m in runs]); h_r, d_r = parts(W['real'], buy)
                h_p = parts(W['prev'], buy)[0]; h_u = float(np.mean([parts(v, buy)[0] for n, v in W.items() if n.startswith('other:')]))
                imp = {ph: impact_bp(ph * ref['vday_hat'], ref['vday_hat'], ref['sigma_rel_hat']) for ph in PHIS}
                rows.append({'arm': arm, 'sym': s, 'day': d, 'k': k, 'buy': buy, 'H_sim': float(sim[:, 0].mean()), 'H_real': h_r,
                             'H_persist': h_p, 'H_usual': h_u, 'D_mean': float(sim[:, 1].mean()), 'D_sd': float(sim[:, 1].std(ddof=1)),
                             'D_real': d_r, 'n': len(runs), 'impact': imp})
    for arm in sorted({r['arm'] for r in rows}):
        X = [r for r in rows if r['arm'] == arm]
        eH = {n: np.median([abs(r[c] - r['H_real']) for r in X]) for n, c in [('twin', 'H_sim'), ('persist', 'H_persist'), ('usual', 'H_usual')]}
        # predictive t of the real drift given the n runs: calibrated if 50 % / 90 % of the real half hours fall inside
        z = np.array([(r['D_real'] - r['D_mean']) / (r['D_sd'] * np.sqrt(1 + 1 / r['n'])) for r in X if r['D_sd'] > 0])
        df = [r['n'] - 1 for r in X if r['D_sd'] > 0]
        c50, c90 = (np.mean(np.abs(z) <= stdt.ppf(q, df)) for q in (0.75, 0.95))
        print(f"{arm:8s} windows {len(X) // 2:4d}  half-spread cost |error| median bp: twin {eH['twin']:.2f}  persist {eH['persist']:.2f}  usual {eH['usual']:.2f}"
              f"   drift: real half hours inside the twin's 50 % / 90 % bands {100 * c50:.0f} / {100 * c90:.0f} %"
              f"   imposed impact at 0.1 % / 1 %: {np.median([r['impact'][PHIS[0]] for r in X]):.2f} / {np.median([r['impact'][PHIS[1]] for r in X]):.2f} bp")
    if out_json:
        Path(out_json).write_text(json.dumps(rows))


if __name__ == '__main__':
    c = sys.argv[1]
    if c == 'run':
        run(*sys.argv[2:])
    elif c == 'real':
        real(*sys.argv[2:])
    elif c == 'summary':
        summary(*sys.argv[2:])
