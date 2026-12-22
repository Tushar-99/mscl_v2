"""Reaction to a large order inside the live twin, with and without the square-root impact overlay (step 5).

    impact.py run OUT_DIR PROCS UNIT[,UNIT...]       UNIT = SYM/ERA/DAY
    impact.py summary OUT_DIR[,OUT_DIR...] [OUT.json]

Setting of a desk at 10:30: the book until 10:30 is the real one (flow-sim warm start), then the paper model (fitted
without the day) runs to 12:05. A TWAP probe buys or sells Q = phi x V_hat over 30 minutes from 10:30:01, children
every 5 s at the opposite best; V_hat and sigma_hat (the day's volume and volatility) are estimated live: the session
from 09:45 to 10:30 scaled by the median ratio full day / first 45 minutes of the other days of the stock-era.
Arms: own (the simulator's own reaction, as in the paper); sqrt (the overlay of crates/mscl-agents ImpactOverlay with
Y = 0.75, the centre of the band 0.5-1 pre-registered in the earlier simulator, tau0 = 1 s; volume a child takes without
clearing the level is refilled); sqrtall (the same, every child refilled: the overlay alone carries the impact).
Second round (after both overlay arms failed the rule, about 5-10 times too much impact): the strategy's market orders
draw no background market orders (model option agent_mkt_no_mkt_kids): nox0 (with every child refilled, no overlay:
what is left of the simulator's own reaction), nox (the same with the overlay), noxp (overlay, partial refill).
Third round (round 2 failed its rule: nox0 at 1 % was -0.065 +- 0.023): no event of an agent or of the latent
liquidity behind it is an excitation parent (model option agent_no_parents): noxa0 (every child refilled, no overlay),
noxa (with the overlay). Rule fixed before the runs: noxa0 within two standard errors of zero at every size, and noxa's
pooled delta in [0.4, 0.6] and Y in [0.5, 1].
Selection rule, fixed before the runs: an arm passes if its pooled delta is in [0.4, 0.6] and Y in [0.5, 1]; if both
overlay arms pass, sqrt (it keeps more of the simulator's own mechanics); if neither, the failure is reported. Each live run is
paired with a dry run of the same arm and seed; I(t) = eps (m_live - m_dry) / m0 normalised by the real day's sigma
(paper's convention), phi = executed / real day volume. The overlay is calibrated, not validated."""
import json, os, subprocess, sys, tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import numpy as np
sys.path.insert(0, 'python')
from mscl_v2.bench.tables import MKT, load_unit  # noqa: E402
from mscl_v2.exp.abm_calib import real_day_vol, sqrt_law_fit  # noqa: E402
from mscl_v2.exp.common import DATA, ERAS, HALF_DAYS, real_stem  # noqa: E402
from mscl_v2.exp.m1_screen import params_path  # noqa: E402
from mscl_v2.twin.winstats import NS, hm  # noqa: E402

MODEL = 'm3qdrktv'; FS = os.environ.get('FLOWSIM', 'bin/flow-sim-t')
WORK = Path(os.environ.get('TWIN_WORK', 'data/flow/twin_work'))
PHIS = [1e-4, 1e-3, 1e-2]; SEEDS = [int(x) for x in os.environ.get('IMP_SEEDS', '1,2,3,4').split(',')]
Y_OVERLAY, TAU0 = 0.75, 1.0; ARMS = tuple(os.environ.get('IMP_ARMS', 'own,sqrt,sqrtall').split(','))
# arm: (overlay Y or None, refill_all, the strategy's market orders draw no background market orders, no agent event
# is an excitation parent at all)
ARM = {'own': (None, False, False, False), 'sqrt': (Y_OVERLAY, False, False, False), 'sqrtall': (Y_OVERLAY, True, False, False),
       'nox0': (0.0, True, True, False), 'nox': (Y_OVERLAY, True, True, False), 'noxp': (Y_OVERLAY, False, True, False),
       'noxa0': (0.0, True, False, True), 'noxa': (Y_OVERLAY, True, False, True)}
T0, REC_S, REC_N, HOR = hm('10:30'), 30.0, 181, 1800.0
K_END = int(HOR / REC_S)


def early_full(sym, day):
    """market-order volume and 1-min realised variance (log returns of the mid) of 09:45-10:30 and of 09:45-15:45"""
    u = load_unit(real_stem(sym, day), parts=('flow', 'grid'), flow_cols=['kind', 'vis_qty', 'hid_qty'])
    f, g = u.flow, u.grid; out = []
    for t1 in (T0, u.t1):
        w = (f['ts'] >= u.t0) & (f['ts'] < t1) & (f['kind'] == MKT); v = float(np.sum(f['vis_qty'][w]) + np.sum(f['hid_qty'][w]))
        gw = (g['ts'] >= u.t0) & (g['ts'] < t1); b, a = g['bid'][gw].astype(float), g['ask'][gw].astype(float)
        two = np.isfinite(b) & np.isfinite(a); m = ((b + a) / 2)[two][::600]; lr = np.diff(np.log(m))
        out += [v, float(np.sum(lr * lr))]
    gw = (g['ts'] >= T0 - NS) & (g['ts'] < T0); mid0 = float(np.nanmean((g['bid'][gw] + g['ask'][gw]) / 2))
    return out + [mid0]  # v_early, rv_early, v_full, rv_full, mid at 10:30


def live_estimates(sym, era, day):
    days = [d for d in ERAS[era] if d not in HALF_DAYS]; E = {d: early_full(sym, d) for d in days}
    o = [d for d in days if d != day]
    rv_ratio = np.median([E[d][3] / E[d][1] for d in o]); v_ratio = np.median([E[d][2] / E[d][0] for d in o])
    ve, re, _, _, mid0 = E[day]
    return {'vday_hat': ve * v_ratio, 'sigma_rel_hat': float(np.sqrt(re * rv_ratio)), 'mid0': mid0}


def one(a):
    sym, day, arm, seed, phi, buy, est = a
    WORK.mkdir(parents=True, exist_ok=True)
    pr = {'start_s': 1.0, 'buy': buy, 'size': int(max(100, round((phi or 0) * est['vday_hat'] / 100) * 100)),
          'horizon_s': HOR, 'check_s': 5.0, 'child_min': 100, 'record_s': REC_S, 'record_n': REC_N, 'dry': phi is None}
    y, rall, nox, noa = ARM[arm]
    if y is not None:
        pr['impact'] = {'y': y, 'sigma': est['sigma_rel_hat'] * est['mid0'], 'vday': est['vday_hat'], 'tau0_s': TAU0,
                        'refill': True, 'refill_all': rall}
    with tempfile.TemporaryDirectory(dir=WORK) as tmp:
        stem = Path(tmp) / 'run'; (Path(f'{stem}.agents.json')).write_text(json.dumps({'probes': [pr]}))
        pp = json.loads(params_path(MODEL, sym, day).read_text())
        if nox:
            pp['agent_mkt_no_mkt_kids'] = True
        if noa:
            pp['agent_no_parents'] = True
        Path(f'{stem}.params.json').write_text(json.dumps(pp))
        cmd = [FS, str(DATA / 'nasdaq/itch' / day), sym, '--model', MODEL[:2], '--params', f'{stem}.params.json',
               '--from', str(T0), '--to', str(hm('12:05')), '--seed', str(9500 + seed), '--agents', f'{stem}.agents.json', '--out', str(stem)]
        r = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        if r.returncode:
            return {'sym': sym, 'day': day, 'arm': arm, 'seed': seed, 'phi': phi, 'buy': buy, 'error': r.stderr[-300:]}
        p = json.loads(Path(f'{stem}.flow.json').read_text())['agents']['probes'][0]
    return {'sym': sym, 'day': day, 'arm': arm, 'seed': seed, 'phi': phi, 'buy': buy, **p}


def run(out, procs, units):
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    for u in units:
        sym, era, day = u.split('/'); f = out / f'{sym}_{day}.json'
        if f.exists():
            continue
        est = live_estimates(sym, era, day); vday, sig = real_day_vol(sym, day)
        jobs = [(sym, day, arm, s, ph, b, est) for arm in ARMS for s in SEEDS for ph, b in [(None, True)] + [(p, b) for p in PHIS for b in (True, False)]]
        with ProcessPoolExecutor(procs) as ex:
            R = list(ex.map(one, jobs, chunksize=1))
        f.write_text(json.dumps({'sym': sym, 'era': era, 'day': day, 'est': est, 'vday_real': vday, 'sigma_real': sig, 'runs': R}))
        print(u, 'runs', len(R), 'errors', sum('error' in r for r in R), flush=True)


def summary(dirs, out=None):
    rows = []
    for d in dirs.split(','):
        for f in sorted(Path(d).glob('*.json')):
            R = json.loads(f.read_text()); dry = {(r['arm'], r['seed']): r for r in R['runs'] if r['phi'] is None and 'error' not in r}
            for r in R['runs']:
                if r['phi'] is None or 'error' in r or (r['arm'], r['seed']) not in dry:
                    continue
                dr = dry[(r['arm'], r['seed'])]; m0 = dr['mids'][0]; e = 1.0 if r['buy'] else -1.0
                I = np.array([e * (a - b) / m0 / R['sigma_real'] if a is not None and b is not None else np.nan for a, b in zip(r['mids'], dr['mids'])])
                cost = e * (r['notional'] / max(r['executed'], 1) - m0) / m0 / R['sigma_real'] if r['executed'] else np.nan
                rows.append({'sym': R['sym'], 'era': R['era'], 'arm': r['arm'], 'phi_nom': r['phi'], 'phi': r['executed'] / R['vday_real'],
                             'filled': r['executed'] / max(r['size'], 1), 'I': I, 'cost': cost,
                             'v_err': R['est']['vday_hat'] / R['vday_real'], 's_err': R['est']['sigma_rel_hat'] / R['sigma_real']})
    res = {}
    for arm in ARMS:
        A = [r for r in rows if r['arm'] == arm]
        if not A:
            continue
        ph = np.array([r['phi'] for r in A]); C = np.array([r['I'] for r in A])
        i_end = np.nanmean(C[:, K_END - 1:K_END + 2], 1); i_60 = np.nanmean(C[:, -3:], 1)
        fit = sqrt_law_fit(ph, i_end, i_60, nbins=3); res[arm] = {'fit': fit, 'by_phi': {}}
        print(f'\n{arm}: pairs {len(A)}  delta {fit["delta"]:.2f}  Y {fit["Y"]:.2f}')
        for p in PHIS:
            w = np.array([r['phi_nom'] == p for r in A]); c = C[w]; m = np.nanmean(c, 0); n = int(w.sum())
            cs = np.array([r['cost'] for r, x in zip(A, w) if x]); fl = np.mean([r['filled'] for r, x in zip(A, w) if x])
            b = {'n': n, 'I_end': float(m[K_END]), 'se': float(np.nanstd(c[:, K_END]) / np.sqrt(n)), 'I_30': float(m[K_END + 60]),
                 'I_60': float(m[-1]), 'remain_60': float(m[-1] / m[K_END]), 'cost': float(np.nanmean(cs)), 'filled': float(fl), 'curve': m.tolist()}
            res[arm]['by_phi'][f'{p:g}'] = b
            print(f'  phi {p:g}: n {n}  I_end/sigma {b["I_end"]:+.3f} +- {b["se"]:.3f} (sqrt law with Y 0.75: {0.75 * p ** .5:.3f})  '
                  f'60 min later {b["remain_60"]:.2f} of it  cost {b["cost"]:+.3f} sigma  filled {fl:.0%}')
    ve = np.array([r['v_err'] for r in rows]); se = np.array([r['s_err'] for r in rows])
    print(f'\nlive estimates / real day: volume median {np.median(ve):.2f} (IQR {np.percentile(ve, 25):.2f}-{np.percentile(ve, 75):.2f}), '
          f'volatility median {np.median(se):.2f} (IQR {np.percentile(se, 25):.2f}-{np.percentile(se, 75):.2f})')
    if out:
        Path(out).write_text(json.dumps(res))


if __name__ == '__main__':
    if sys.argv[1] == 'run':
        run(sys.argv[2], int(sys.argv[3]), sys.argv[4].split(','))
    else:
        summary(*sys.argv[2:])
