"""Forecast of the next 30 minutes from the real book at T (live intraday twin, step 3; development stocks).

    forecast.py run HEADROOM.json OUTDIR PROCS UNIT[,UNIT...]     UNIT = SYM/ERA/DAY; all decision times and arms
    forecast.py run2 HEADROOM.json FCDIR OUTDIR PROCS UNITS      anchored to the persistence forecast (tgt, tgtc)
    forecast.py run3 HEADROOM.json FCDIR OUTDIR PROCS UNITS      the window's real rates given (flow; scenario realism)
    forecast.py run4 HEADROOM.json FCDIR OUTDIR PROCS UNITS      business-time twin (clk forecast, oclk true activity)
    forecast.py time HEADROOM.json SYM/ERA/DAY HH:MM              one run of each arm, with timings

Arms: static (the model fitted on the other days, as in the paper) and live (re-fitted to the session, twin/live.py).
Each arm: SEEDS runs of [T, T + 30 min) from the real book at T, statistics per run stored in OUTDIR/SYM_DAY_HHMM.json."""
import json, os, sys, time, zlib
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import numpy as np
sys.path.insert(0, 'python')
from mscl_v2.twin import live as T  # noqa: E402
from mscl_v2.twin.winstats import NS, hm  # noqa: E402

MODEL = os.environ.get('TWIN_MODEL', 'm3qdrktv'); FS = os.environ.get('FLOWSIM', 'bin/flow-sim-a')
L = 30 * 60 * NS; TIMES = [hm('10:15') + k * L for k in range(11)]  # decision times; window k ends at TIMES[k-1]...
SEEDS = [int(x) for x in os.environ.get('TWIN_SEEDS', '1,2,3,4,5,6').split(',')]
ARMS = os.environ.get('TWIN_ARMS', 'static,live').split(',')  # pass 1 arms
WORK = Path(os.environ.get('TWIN_WORK', 'data/flow/twin_work')); WORK.mkdir(parents=True, exist_ok=True)


def task(a):
    sym, era, day, t, arm, seed, H, beta = a
    k = (t - hm('09:45')) // L  # index of the window that starts at t; the window before it ends at t
    p = T.base_params(MODEL, sym, day)
    if arm == 'live':
        p = T.refit(p, T.deviation(H, f'{sym}/{era}', day, k - 1), beta, t, t + L)
    t1 = time.time()
    try:
        m = T.forward(FS, MODEL, sym, day, t, L, 9000 + 100 * k + seed, p, WORK).tolist()
    except Exception as e:  # noqa: BLE001 - recorded as missing
        m = repr(e)[:200]
    return (sym, day, t, arm, seed, m, round(time.time() - t1, 1))


def run(hpath, out, procs, units):
    H = json.loads(Path(hpath).read_text()); beta = T.betas(H); out = Path(out); out.mkdir(parents=True, exist_ok=True)
    print('beta', beta, flush=True)
    jobs = []
    for u in units:
        sym, era, day = u.split('/')
        for t in TIMES:
            f = out / f'{sym}_{day}_{t // NS}.json'
            if not f.exists():
                jobs += [(sym, era, day, t, arm, s, H, beta) for arm in ARMS for s in SEEDS]
    R = {}
    with ProcessPoolExecutor(procs) as ex:
        for sym, day, t, arm, seed, m, sec in ex.map(task, jobs, chunksize=1):
            key = f'{sym}_{day}_{t // NS}'; R.setdefault(key, {}).setdefault(arm, {})[seed] = m
            if all(len(R[key].get(a, {})) == len(SEEDS) for a in ARMS):
                (out / f'{key}.json').write_text(json.dumps({'arms': R.pop(key), 'beta': beta, 'model': MODEL}))
            print(sym, day, t // NS, arm, seed, sec, flush=True)


def task2(a):
    sym, era, day, t, arm, seed, logm = a
    k = (t - hm('09:45')) // L
    p = T.anchor(T.base_params(MODEL, sym, day), np.array(logm), t, t + L, 1.25 if arm in ('tgtc', 'flow') else None)
    t1 = time.time()
    try:
        m = T.forward(FS, MODEL, sym, day, t, L, 9000 + 100 * k + seed, p, WORK).tolist()
    except Exception as e:  # noqa: BLE001
        m = repr(e)[:200]
    return (sym, day, t, arm, seed, m, round(time.time() - t1, 1))


def run2(hpath, fcdir, out, procs, units):
    """second pass: rates anchored to the persistence forecast of the same window, using the static runs of pass 1;
    every run draws its own log multipliers around the anchor from the joint residual covariance of the forecast
    (parameter uncertainty; correlated across the six rates)"""
    H = json.loads(Path(hpath).read_text()); B, S = T.persist_fit(H); C = T.persist_cov(H, B)
    out = Path(out); out.mkdir(parents=True, exist_ok=True); jobs = []
    for u in units:
        sym, era, day = u.split('/')
        for t in TIMES:
            f, g = Path(fcdir) / f'{sym}_{day}_{t // NS}.json', out / f'{sym}_{day}_{t // NS}.json'
            if g.exists() or not f.exists(): continue
            k = (t - hm('09:45')) // L
            st = np.array([v for v in json.loads(f.read_text())['arms']['static'].values() if isinstance(v, list)], float)
            if not len(st): continue
            gap = T.persist_forecast(H, f'{sym}/{era}', day, k, B)[:6] - np.nanmean(st, 0)[:6]
            if not np.all(np.isfinite(gap)): continue
            rng = np.random.default_rng([k, zlib.crc32(f'{sym}{day}'.encode())])
            for s in SEEDS:
                logm = (gap + rng.multivariate_normal(np.zeros(6), C)).tolist()
                jobs += [(sym, era, day, t, arm, s, logm) for arm in ('tgt', 'tgtc')]
    print('runs', len(jobs), 'beta', B.round(2).tolist(), 'sd', np.sqrt(np.diag(C)).round(2).tolist(), flush=True)
    R = {}
    with ProcessPoolExecutor(procs) as ex:
        for sym, day, t, arm, seed, m, sec in ex.map(task2, jobs, chunksize=1):
            key = f'{sym}_{day}_{t // NS}'; R.setdefault(key, {}).setdefault(arm, {})[seed] = m
            if all(len(R[key].get(a, {})) == len(SEEDS) for a in ('tgt', 'tgtc')):
                (out / f'{key}.json').write_text(json.dumps({'arms': R.pop(key), 'model': MODEL}))
            print(sym, day, t // NS, arm, seed, sec, flush=True)


def run3(hpath, fcdir, out, procs, units):
    """third pass (scenario realism): the rates of the window are given, the real ones of that window (known only after
    it; arm 'flow', cancellation excess clipped to +-25 % as in tgtc, no parameter draws). The question is whether the
    book the twin builds from the given flow (spread, best sizes, price changes, volatility, sign memory) is the real one"""
    H = json.loads(Path(hpath).read_text()); out = Path(out); out.mkdir(parents=True, exist_ok=True); jobs = []
    for u in units:
        sym, era, day = u.split('/')
        for t in TIMES:
            f, g = Path(fcdir) / f'{sym}_{day}_{t // NS}.json', out / f'{sym}_{day}_{t // NS}.json'
            if g.exists() or not f.exists(): continue
            k = (t - hm('09:45')) // L
            st = np.array([v for v in json.loads(f.read_text())['arms']['static'].values() if isinstance(v, list)], float)
            if not len(st): continue
            gap = np.array(H[f'{sym}/{era}'][day][k][:6], float) - np.nanmean(st, 0)[:6]
            if not np.all(np.isfinite(gap)): continue
            jobs += [(sym, era, day, t, 'flow', s, gap.tolist()) for s in SEEDS]
    print('runs', len(jobs), flush=True)
    R = {}
    with ProcessPoolExecutor(procs) as ex:
        for sym, day, t, arm, seed, m, sec in ex.map(task2, jobs, chunksize=1):
            key = f'{sym}_{day}_{t // NS}'; R.setdefault(key, {}).setdefault(arm, {})[seed] = m
            if len(R[key]['flow']) == len(SEEDS):
                (out / f'{key}.json').write_text(json.dumps({'arms': R.pop(key), 'model': MODEL}))
            print(sym, day, t // NS, arm, seed, sec, flush=True)


def task4(a):
    sym, era, day, t, arm, seed, logm = a
    k = (t - hm('09:45')) // L
    p = T.clock(T.base_params(MODEL, sym, day), float(logm), t, t + L)
    t1 = time.time()
    try:
        m = T.forward(FS, MODEL, sym, day, t, L, 9000 + 100 * k + seed, p, WORK).tolist()
    except Exception as e:  # noqa: BLE001
        m = repr(e)[:200]
    return (sym, day, t, arm, seed, m, round(time.time() - t1, 1))


def run4(hpath, fcdir, out, procs, units):
    """business-time twin (live.clock): arm clk, the forecast: log m = mean over the six rates of (persistence forecast -
    mean of the static runs), each run drawing log m around it with the sd of the mean residual of the persistence
    forecast (development covariance); arm oclk, scenario realism: log m = mean over the six rates of (the window's real
    rates, known only afterwards - static mean), no draws: given the half hour's true activity, is the book right?"""
    H = json.loads(Path(hpath).read_text()); B, _ = T.persist_fit(H); C = T.persist_cov(H, B); sd = float(np.sqrt(C.sum()) / 6)
    out = Path(out); out.mkdir(parents=True, exist_ok=True); jobs = []
    for u in units:
        sym, era, day = u.split('/')
        for t in TIMES:
            f, g = Path(fcdir) / f'{sym}_{day}_{t // NS}.json', out / f'{sym}_{day}_{t // NS}.json'
            if g.exists() or not f.exists(): continue
            k = (t - hm('09:45')) // L
            st = np.array([v for v in json.loads(f.read_text())['arms']['static'].values() if isinstance(v, list)], float)
            if not len(st): continue
            sm = np.nanmean(st, 0)[:6]
            lm = float(np.mean(T.persist_forecast(H, f'{sym}/{era}', day, k, B)[:6] - sm))
            lo = float(np.mean(np.array(H[f'{sym}/{era}'][day][k][:6], float) - sm))
            if not (np.isfinite(lm) and np.isfinite(lo)): continue
            rng = np.random.default_rng([k, zlib.crc32(f'{sym}{day}clk'.encode())])
            jobs += [(sym, era, day, t, 'clk', s, lm + rng.normal(0, sd)) for s in SEEDS]
            jobs += [(sym, era, day, t, 'oclk', s, lo) for s in SEEDS]
    print('runs', len(jobs), 'sd of log m', round(sd, 3), flush=True)
    R = {}
    with ProcessPoolExecutor(procs) as ex:
        for sym, day, t, arm, seed, m, sec in ex.map(task4, jobs, chunksize=1):
            key = f'{sym}_{day}_{t // NS}'; R.setdefault(key, {}).setdefault(arm, {})[seed] = m
            if all(len(R[key].get(a, {})) == len(SEEDS) for a in ('clk', 'oclk')):
                (out / f'{key}.json').write_text(json.dumps({'arms': R.pop(key), 'model': MODEL}))
            print(sym, day, t // NS, arm, seed, sec, flush=True)


if __name__ == '__main__':
    if sys.argv[1] == 'run4':
        run4(sys.argv[2], sys.argv[3], sys.argv[4], int(sys.argv[5]), sys.argv[6].split(','))
    elif sys.argv[1] in ('run2', 'run3'):
        (run2 if sys.argv[1] == 'run2' else run3)(sys.argv[2], sys.argv[3], sys.argv[4], int(sys.argv[5]), sys.argv[6].split(','))
    elif sys.argv[1] == 'run':
        run(sys.argv[2], sys.argv[3], int(sys.argv[4]), sys.argv[5].split(','))
    else:
        H = json.loads(Path(sys.argv[2]).read_text()); beta = T.betas(H); sym, era, day = sys.argv[3].split('/'); t = hm(sys.argv[4])
        print('beta', beta)
        for arm in ('static', 'live'):
            print(task((sym, era, day, t, arm, 1, H, beta)))
