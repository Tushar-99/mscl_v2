"""A market maker inside the live twin (step 5, strategy 1): what a desk would see before quoting the next half hour.

    mm.py anchors UNITS_FILE HEADROOM OUT.json PROCS [CHECK_UNIT]  GLFT constants per stock-day from the stock-era's other days
    mm.py run TASKS_FILE ANCHORS.json OUT_DIR PROCS   TASK = ARM SYM DAY K THETA0,THETA1,THETA2,THETA3
    mm.py summary OUT_DIR [OUT.json]

Strategy: the inventory-aware market maker of crates/mscl-agents (GLFT quotes [gueant2013dealing], adverse-selection
premium, withdrawal), one lot of 100 shares, inventory limit 10 lots, risk aversion 0.1 (the values of the paper's
agent layer); sigma, A, kappa, the premium and the withdrawal volatility estimated on the stock-era's other days
(`abm_calib.glft_anchors`), so nothing of the test day is used. Setting: the real book until the start of half hour k,
then the twin (paper model with the knobs theta) for 30 minutes with the market maker in it, 8 seeds; the seeds are
the assimilating twin's (9000 + 100 k + seed), so every arm of a window sees the same background random numbers.
P&L = cash + inventory (shares) x the last mid of the run, in dollars and in basis points of the traded notional.

The twin's passive fills were compared with the real days (fill test, reports/live_twin.md); the simulated adverse
selection after a fill is about 1.2 bp too small, so simulated market-making P&L is biased upward by about that much
per share traded. The P&L itself cannot be checked against the real day (no real market maker's book is observed)."""
import json, os, subprocess, sys, tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import numpy as np
sys.path.insert(0, 'python')
from mscl_v2.bench.tables import load_unit  # noqa: E402
from mscl_v2.bench.tables import MKT  # noqa: E402
from mscl_v2.exp.abm_calib import ADVERSE_S, DEPTH_MIN, glft_anchors  # noqa: E402
from mscl_v2.exp.common import DATA, real_stem  # noqa: E402
from mscl_v2.twin import live as T  # noqa: E402
from mscl_v2.twin.winstats import NS, hm, window_stats  # noqa: E402

MODEL = os.environ.get('TWIN_MODEL', 'm3qdrktv'); FS = os.environ.get('FLOWSIM', 'bin/flow-sim-a')
WORK = Path(os.environ.get('TWIN_WORK', 'data/flow/twin_work'))
L = 30 * 60 * NS; SEEDS = [int(x) for x in os.environ.get('MM_SEEDS', '1,2,3,4,5,6,7,8').split(',')]
TICK = 100  # price units (1e-4 dollars) per tick
MM = {'gamma': 0.1, 'lot': 100, 'q_max': 10, 'requote_ticks': 1.0, 'min_life_s': 0.05, 'max_life_s': 5.0,
      'withdraw_q': 15, 'vol_window_s': 10.0, 'recover_s': 30.0, 'tick': TICK}


GRID = np.arange(0.5, 50.0, 0.5)  # depth grid of glft_anchors


def _day(a):
    """Additive summary of one real day: exactly the pieces glft_anchors pools, so the leave-one-day-out anchors are
    combined from these without reloading every day once per test day (that ran 16 workers out of memory)."""
    sym, d = a
    try:
        u = load_unit(real_stem(sym, d), parts=('flow', 'grid'), flow_cols=['kind', 'side', 'bid', 'ask', 'price'])
        f, g = u.flow, u.grid
        w = (f['ts'] >= u.t0) & (f['ts'] < u.t1) & (f['kind'] == MKT) & (f['side'] != 0)
        mid = (f['bid'][w] + f['ask'][w]) / 2
        dep = np.where(f['side'][w] > 0, f['price'][w] - mid, mid - f['price'][w]) / TICK
        dep = dep[np.isfinite(dep)]
        gt, gm = g['ts'], np.where((g['bid'] > 0) & (g['ask'] > 0), (g['bid'] + g['ask']) / 2.0, np.nan)
        j = np.searchsorted(gt, f['ts'][w] + int(ADVERSE_S * 1e9)); ok = j < len(gt)
        mv = np.where(f['side'][w][ok] > 0, gm[j[ok]] - mid[ok], mid[ok] - gm[j[ok]]) / TICK; mv = mv[np.isfinite(mv)]
        gw = (g['ts'] >= u.t0) & (g['ts'] < u.t1)
        b, a_ = g['bid'][gw].astype(float), g['ask'][gw].astype(float)
        m = np.where((b > 0) & (a_ > 0), (b + a_) / 2, np.nan); m = m[np.isfinite(m)] / TICK
        dm2 = np.diff(m) ** 2; n = len(dm2) // 100
        return f'{sym}/{d}', {'cnt': [int((dep >= x - 1e-9).sum()) for x in GRID], 'secs': float(u.secs),
                              'inc2': float(np.sum(np.diff(m[::600]) ** 2)),
                              'wv': np.sqrt(dm2[: n * 100].reshape(n, 100).sum(axis=1) / 10.0).tolist(),
                              'adv_sum': float(mv.sum()), 'adv_n': int(len(mv))}
    except Exception as e:  # noqa: BLE001
        return f'{sym}/{d}', repr(e)[:200]


def _pool(S):
    """glft_anchors from the day summaries S (same formulas)."""
    cnt = np.sum([s['cnt'] for s in S], 0); secs = sum(s['secs'] for s in S); ok = cnt >= DEPTH_MIN
    lam = cnt[ok] / (2 * secs)
    slope, icpt = np.polyfit(GRID[ok], np.log(lam), 1, w=np.sqrt(cnt[ok]))
    return {'sigma': float(np.sqrt(sum(s['inc2'] for s in S) / secs)), 'a': float(np.exp(icpt)), 'kappa': float(max(-slope, 0.05)),
            'withdraw_vol': float(np.quantile(np.concatenate([s['wv'] for s in S]), 0.99)),
            'adverse': float(max(sum(s['adv_sum'] for s in S) / sum(s['adv_n'] for s in S), 0.0))}


def anchors(units_file, headroom, out, procs, check=None):
    H = json.loads(Path(headroom).read_text())  # the stock-era's days on hand
    U = [(s, d, sorted(H[f'{s}/{e}'])) for s, e, d in (u.split('/') for u in Path(units_file).read_text().strip().split(','))]
    need = sorted({(s, d) for s, _, days in U for d in days})
    with ProcessPoolExecutor(int(procs)) as ex:
        D = dict(ex.map(_day, need, chunksize=1))
    R = {}
    for s, day, days in U:
        S = [D[f'{s}/{d}'] for d in days if d != day]
        bad = [x for x in S if isinstance(x, str)]
        R[f'{s}/{day}'] = bad[0] if bad else _pool(S)
    Path(out).write_text(json.dumps(R, indent=0)); print('anchors', len(R), 'failed', sum(isinstance(v, str) for v in R.values()), flush=True)
    if check:  # one unit (SYM/DAY) recomputed with glft_anchors itself
        s, day, days = next(u for u in U if f'{u[0]}/{u[1]}' == check)
        g = glft_anchors(s, [d for d in days if d != day])
        print('check', check, {k: (round(R[check][k], 6), round(g[k], 6)) for k in R[check]})


def sim(a):
    arm, sym, day, k, theta, seed, anc = a
    t0 = hm('09:45') + k * L
    p = T.knobs(T.base_params(MODEL, sym, day), theta, t0, t0 + L)
    cfg = {'market_makers': [{'count': 1, 'latency': 'colo_fast', 'params': {**MM, **anc}}]}
    for attempt in range(2):
        WORK.mkdir(parents=True, exist_ok=True)
        try:
            with tempfile.TemporaryDirectory(dir=WORK) as tmp:
                stem = Path(tmp) / 'run'; pp, ap = Path(f'{stem}.params.json'), Path(f'{stem}.agents.json')
                pp.write_text(json.dumps(p)); ap.write_text(json.dumps(cfg))
                cmd = [FS, str(DATA / 'nasdaq/itch' / day), sym, '--model', MODEL[:2], '--params', str(pp), '--from', str(t0),
                       '--to', str(t0 + L), '--seed', str(9000 + 100 * k + seed), '--agents', str(ap), '--out', str(stem)]
                r = subprocess.run(cmd, capture_output=True, text=True)
                if r.returncode and 'No such file' in r.stderr and attempt == 0:
                    continue
                if r.returncode:
                    return arm, sym, day, k, seed, repr(r.stderr.strip().splitlines()[-1][:200] if r.stderr.strip() else r.returncode)
                st = json.loads(r.stdout.strip().splitlines()[-1])['agents']['market_makers'][0]
                u = load_unit(stem, t0, t0 + L, parts=('flow', 'grid'), flow_cols=['kind', 'side'])
                g = u.grid; ok = (g['bid'] > 0) & (g['ask'] > 0); mid = float((g['bid'][ok][-1] + g['ask'][ok][-1]) / 2)
                ws = window_stats(u.flow, u.grid, t0, t0 + L).tolist()
                traded = st['bought'] + st['sold']
                inv = st['bought'] - st['sold']  # shares: the agent's inventory in lots is truncated (partial fills)
                pnl = (st['cash'] + inv * mid) / 1e4
                return arm, sym, day, k, seed, {'pnl': pnl, 'traded': traded, 'pnl_bp': (1e4 * pnl / (traded * mid / 1e4)) if traded else None,
                                                'fills': st['fills'], 'max_inv': st['max_abs_inventory_lots'], 'withdrawn_s': st['withdrawn_s'],
                                                'withdrawals': st['withdrawals'], 'end_inv': inv, 'mid': mid, 'stats': ws}
        except FileNotFoundError:
            if attempt:
                raise
    return arm, sym, day, k, seed, 'work directory removed twice'


def run(tasks_file, anc_file, out, procs):
    A = json.loads(Path(anc_file).read_text()); out = Path(out); out.mkdir(parents=True, exist_ok=True); jobs = []
    for line in Path(tasks_file).read_text().strip().splitlines():
        arm, sym, day, k, th = line.split(); k = int(k)
        if isinstance(A.get(f'{sym}/{day}'), dict) and not (out / f'{arm}_{sym}_{day}_{k}.json').exists():
            jobs += [(arm, sym, day, k, [float(x) for x in th.split(',')], s, A[f'{sym}/{day}']) for s in SEEDS]
    print('runs', len(jobs), flush=True); R = {}
    with ProcessPoolExecutor(int(procs)) as ex:
        for arm, sym, day, k, seed, m in ex.map(sim, jobs, chunksize=1):
            key = (arm, sym, day, k); R.setdefault(key, {})[seed] = m
            if len(R[key]) == len(SEEDS):
                (out / f'{arm}_{sym}_{day}_{k}.json').write_text(json.dumps({'runs': R.pop(key)}))


def summary(out_dirs, out_json=None):
    rows = []
    for od in out_dirs.split(','):
        for f in Path(od).glob('*.json'):
            arm, sym, day, k = f.stem.split('_'); k = int(k)  # arm names carry no underscore
            for seed, m in json.loads(f.read_text())['runs'].items():
                if isinstance(m, dict):
                    rows.append({'arm': arm, 'sym': sym, 'day': day, 'k': k, 'seed': int(seed), **{x: m[x] for x in m if x != 'stats'}})
    arms = sorted({r['arm'] for r in rows})
    for a in arms:
        R = [r for r in rows if r['arm'] == a]; pnl = np.array([r['pnl'] for r in R]); bp = np.array([r['pnl_bp'] for r in R if r['pnl_bp'] is not None])
        print(f"{a:10s} runs {len(R):5d}  P&L/run median {np.median(pnl):+8.2f} $ mean {pnl.mean():+8.2f}  bp of traded median {np.median(bp):+6.2f}"
              f"  traded/run {np.median([r['traded'] for r in R]):7.0f}  max|inv| {np.median([r['max_inv'] for r in R]):.0f}"
              f"  withdrawn {np.mean([r['withdrawn_s'] for r in R]):6.1f} s")
    if out_json:
        Path(out_json).write_text(json.dumps(rows))


if __name__ == '__main__':
    c = sys.argv[1]
    if c == 'anchors':
        anchors(*sys.argv[2:])
    elif c == 'run':
        run(*sys.argv[2:])
    elif c == 'summary':
        summary(*sys.argv[2:])
