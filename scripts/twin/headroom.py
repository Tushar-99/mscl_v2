"""How much does the rest of a trading day depend on what the session has shown so far? (live twin, step 1; real data only)

    headroom.py extract OUT.json [PROCS]     window statistics of every development stock-day (30-min windows 09:45-15:45)
    headroom.py report OUT.json              persistence of the day's deviation from the usual, and the skill of using it

For each stock-era the usual value of window k is the mean of window k over the other days of the stock-era (leave one
day out). The deviation of day d in window k is its value minus the usual. If deviations persist from one window to the
next, a simulator re-fitted to the session so far can forecast the next window better than one fitted to other days."""
import json, os, sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import numpy as np
sys.path.insert(0, 'python')
from mscl_v2.exp.common import DEV, OOI, real_stem  # noqa: E402
from mscl_v2.exp.m1_screen import days_with_tables  # noqa: E402
from mscl_v2.twin.winstats import NAMES, NS, day_windows, hm  # noqa: E402

L = 30 * 60 * NS
STARTS = [hm('09:45') + k * L for k in range(12)]
STOCKS = os.environ['TWIN_STOCKS'].split(',') if os.environ.get('TWIN_STOCKS') else DEV + OOI  # sealed test: the 24 stocks
UNITS = [(s, e) for s in STOCKS for e in ('A', 'C') if len(days_with_tables(s, e)) >= 3]


def one(u):
    s, e = u
    out = {}
    for d in days_with_tables(s, e):
        if d == '2025-11-28':
            continue  # half day
        out[d] = day_windows(real_stem(s, d), STARTS, L).tolist()
    return f'{s}/{e}', out


def extract(path, procs):
    with ProcessPoolExecutor(procs) as ex:
        R = dict(ex.map(one, UNITS))
    Path(path).write_text(json.dumps(R))
    print('stock-eras', len(R), 'stock-days', sum(len(v) for v in R.values()))


def report(path):
    R = json.loads(Path(path).read_text())
    E, S, P = [], [], []  # deviations (z units), day-to-day sd, pairs (window k, window k+1)
    for u, D in R.items():
        X = np.array(list(D.values()))  # days x windows x 13
        if len(X) < 4:
            continue
        n = len(X)
        base = (X.sum(0)[None] - X) / (n - 1)  # leave-one-day-out usual value per window
        sd = np.nanstd(X, 0, ddof=1)  # across days, per window and statistic
        z = (X - base) / np.where(sd > 0, sd, np.nan)
        E.append(z.reshape(-1, 13))
        P.append(np.stack([z[:, :-1], z[:, 1:]], -1).reshape(-1, 13, 2))
        # morning deviation (mean over windows so far) against the next window
        S.append(np.stack([np.stack([np.nanmean(z[:, :k], 1), z[:, k]], -1) for k in range(1, 12)], 1).reshape(-1, 13, 2))
    P, S = np.concatenate(P), np.concatenate(S)
    print(f'{"statistic":8s} {"lag-1 corr":>10s} {"skill last":>10s} {"corr so-far":>11s} {"skill so-far":>12s}')
    for i, nm in enumerate(NAMES):
        for lab, A in (('last', P), ('sofar', S)):
            a, b = A[:, i, 0], A[:, i, 1]; ok = np.isfinite(a) & np.isfinite(b); a, b = a[ok], b[ok]
            beta = (a @ b) / (a @ a); res = b - beta * a
            if lab == 'last': c1, s1 = np.corrcoef(a, b)[0, 1], 1 - (res @ res) / (b @ b)
            else: c2, s2 = np.corrcoef(a, b)[0, 1], 1 - (res @ res) / (b @ b)
        print(f'{nm:8s} {c1:10.2f} {s1:10.1%} {c2:11.2f} {s2:12.1%}')
    print('skill = share of the next window\'s squared deviation removed by beta x (deviation so far), beta pooled; 0 = the usual value is as good')


if __name__ == '__main__':
    if sys.argv[1] == 'extract': extract(sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 8)
    else: report(sys.argv[2])
