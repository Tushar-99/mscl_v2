"""Live re-fit and forward run of the order-flow model from the real book at time T (live intraday twin, step 2).

At a decision time T the twin knows the session until T and, from other days of the stock-era, the usual value of each
30-minute window. The day's log deviation d of the window that ends at T (rates of limit orders, cancellations and
market orders, by side) is carried into the next half hour with a pooled shrinkage beta estimated on the development
stocks (`scripts/twin/headroom.py`):

    limit orders (displayed and hidden) of side s:  season.add[s], season.hadd[s] times exp(beta_add d_add[s])
    market orders of side s:                       season.mkt[s] times exp(beta_mkt d_mkt[s])
    cancellation hazards of side s:                times exp(beta_exc (d_can[s] - d_add[s]))

The last line scales only the excess of cancellations over limit orders: more resting orders already bring more
cancellations. Only the season bins of [T, T + H) change; the book until T is the real one (flow-sim warm start)."""
from __future__ import annotations

import copy
import json
import os
import subprocess
import tempfile
from pathlib import Path

import numpy as np

from ..exp.common import DATA
from ..exp.m1_screen import params_path
from .winstats import NS, day_windows

ADD, CAN, MKT = (0, 1), (2, 3), (4, 5)  # indices of the 13 statistics: buy/bid side first, as season[0]


def deviation(H: dict, unit: str, day: str, k: int) -> np.ndarray:
    """log deviation of window k of `day` from the mean of window k over the other days (first 6 statistics)"""
    D = H[unit]
    other = np.array([v[k][:6] for d, v in D.items() if d != day], float)
    return np.array(D[day][k][:6], float) - np.nanmean(other, 0)


def betas(H: dict) -> dict:
    """pooled regression of the next window's log deviation on the last one (through the origin), development stocks"""
    pairs = {'add': [], 'mkt': [], 'exc': []}
    for unit, D in H.items():
        if len(D) < 4:
            continue
        for day in D:
            for k in range(11):
                a, b = deviation(H, unit, day, k), deviation(H, unit, day, k + 1)
                for s in (0, 1):
                    pairs['add'].append((a[ADD[s]], b[ADD[s]])); pairs['mkt'].append((a[MKT[s]], b[MKT[s]]))
                    pairs['exc'].append((a[CAN[s]] - a[ADD[s]], b[CAN[s]] - b[ADD[s]]))
    out = {}
    for k, P in pairs.items():
        P = np.array(P); P = P[np.isfinite(P).all(1)]
        out[k] = float(P[:, 0] @ P[:, 1] / (P[:, 0] @ P[:, 0]))
    return out


def refit(p: dict, d: np.ndarray, beta: dict, t0: int, t1: int) -> dict:
    """copy of the parameters with the season bins of [t0, t1) and the cancellation hazards scaled to the session"""
    q = copy.deepcopy(p); s = q['season']
    j0 = max(0, (t0 - s['from']) // s['step']); j1 = min(len(s['add'][0]), -(-(t1 - s['from']) // s['step']))
    for side in (0, 1):
        ma, mm = np.exp(beta['add'] * d[ADD[side]]), np.exp(beta['mkt'] * d[MKT[side]])
        mc = np.exp(beta['exc'] * (d[CAN[side]] - d[ADD[side]]))
        for j in range(j0, j1):
            s['add'][side][j] *= ma; s['hadd'][side][j] *= ma; s['mkt'][side][j] *= mm
        c = q['cancel']
        c['planned'][side] = (np.array(c['planned'][side]) * mc).tolist()
        c['reactive'][side] = (np.array(c['reactive'][side]) * mc).tolist()
        c['best']['planned'][side] = (np.array(c['best']['planned'][side]) * mc).tolist()
        c['away'][side] = (np.array(c['away'][side]) * mc).tolist()
    q.setdefault('provenance', {})['twin'] = {'t0': t0, 't1': t1, 'd': d.tolist(), 'beta': beta}
    return q


def forward(flow_sim: str, model: str, sym: str, day: str, t0: int, length: int, seed: int, params: dict, work: Path) -> np.ndarray:
    """real book until t0, the model from t0 to t0 + length; the 13 statistics of the simulated window"""
    for attempt in range(2):  # the work directory is recreated, and the run repeated once, if something removes it
        work.mkdir(parents=True, exist_ok=True)
        try:
            with tempfile.TemporaryDirectory(dir=work) as tmp:
                stem = Path(tmp) / 'run'; pp = Path(f'{stem}.params.json'); pp.write_text(json.dumps(params))
                cmd = [flow_sim, str(DATA / 'nasdaq/itch' / day), sym, '--model', model[:2], '--params', str(pp),
                       '--from', str(t0), '--to', str(t0 + length), '--seed', str(seed), '--out', str(stem)]
                r = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
                if r.returncode and 'No such file' in r.stderr and attempt == 0:
                    continue
                if r.returncode:
                    raise RuntimeError(r.stderr.strip().splitlines()[-1][:200] if r.stderr.strip() else f'exit {r.returncode}')
                return day_windows(stem, [t0], length)[0]
        except FileNotFoundError:
            if attempt:
                raise
    raise RuntimeError('work directory removed twice')


def base_params(model: str, sym: str, day: str) -> dict:
    return json.loads(params_path(model, sym, day).read_text())


# ------------------------------------------------------------------------------------------------- forecast-anchored twin
def persist_fit(H: dict) -> tuple[np.ndarray, np.ndarray]:
    """per statistic: pooled shrinkage beta of the day's deviation from window k-1 to window k, and the residual sd of
    that forecast (log units for the rates), development stocks"""
    P = []
    for u, D in H.items():
        X = np.array(list(D.values()), float)
        if len(X) < 4:
            continue
        base = (np.nansum(X, 0)[None] - X) / (len(X) - 1); dev = X - base
        P.append(np.stack([dev[:, :-1], dev[:, 1:]], -1).reshape(-1, 13, 2))
    P = np.concatenate(P); b, s = [], []
    for i in range(13):
        a, c = P[:, i, 0], P[:, i, 1]; ok = np.isfinite(a) & np.isfinite(c); bi = float(a[ok] @ c[ok] / (a[ok] @ a[ok]))
        b.append(bi); s.append(float(np.std(c[ok] - bi * a[ok])))
    return np.array(b), np.array(s)


def persist_cov(H: dict, beta: np.ndarray) -> np.ndarray:
    """joint 6 x 6 covariance of the persistence forecast's residuals for the rates (adds, cancels, market orders by
    side), development stocks: the rates of a busy half hour move together, so the scenario draws must too"""
    E = []
    for u, D in H.items():
        X = np.array(list(D.values()), float)
        if len(X) < 4:
            continue
        base = (np.nansum(X, 0)[None] - X) / (len(X) - 1); dev = X - base
        E.append((dev[:, 1:, :6] - beta[:6] * dev[:, :-1, :6]).reshape(-1, 6))
    E = np.concatenate(E); E = E[np.isfinite(E).all(1)]
    return np.cov(E.T)


def persist_forecast(H: dict, unit: str, day: str, k: int, beta: np.ndarray) -> np.ndarray:
    D = H[unit]; usual = np.nanmean(np.array([D[x][k] for x in D if x != day], float), 0)
    return usual + beta * np.nan_to_num(deviation_all(H, unit, day, k - 1))


def deviation_all(H: dict, unit: str, day: str, k: int) -> np.ndarray:
    D = H[unit]; return np.array(D[day][k], float) - np.nanmean(np.array([D[x][k] for x in D if x != day], float), 0)


def anchor(p: dict, logm: np.ndarray, t0: int, t1: int, cancel_cap: float | None) -> dict:
    """scale the season bins of [t0, t1) by exp(logm) (6 entries: add b/a, can b/a, mkt b/a in log units); cancellation
    hazards by the clipped excess of cancellations over limit orders when cancel_cap is set (else unchanged)"""
    q = copy.deepcopy(p); s = q['season']
    j0 = max(0, (t0 - s['from']) // s['step']); j1 = min(len(s['add'][0]), -(-(t1 - s['from']) // s['step']))
    for side in (0, 1):
        ma, mm = np.exp(logm[ADD[side]]), np.exp(logm[MKT[side]])
        for j in range(j0, j1):
            s['add'][side][j] *= ma; s['hadd'][side][j] *= ma; s['mkt'][side][j] *= mm
        if cancel_cap:
            mc = float(np.exp(np.clip(logm[CAN[side]] - logm[ADD[side]], -np.log(cancel_cap), np.log(cancel_cap))))
            c = q['cancel']
            for key in ('planned', 'reactive', 'away'):
                c[key][side] = (np.array(c[key][side]) * mc).tolist()
            c['best']['planned'][side] = (np.array(c['best']['planned'][side]) * mc).tolist()
    q.setdefault('provenance', {})['twin_anchor'] = {'t0': t0, 't1': t1, 'logm': logm.tolist(), 'cancel_cap': cancel_cap}
    return q


# ------------------------------------------------------------------------------------------------- business-time twin
def clock(p: dict, logm: float, t0: int, t1: int) -> dict:
    """Business-time change of the model by the factor m = exp(logm) for a forward run of [t0, t1): every time-based
    parameter runs m times faster (baseline rates and cancellation hazards x m, cancellation age bins / m, excitation
    delays / m, refill delays / m and refill hazards x m), while the counts and laws in event time are unchanged
    (children per parent, placement, sizes, the relative multipliers of cancellation at and away from the best).
    A busy half hour in real data raises limit orders, cancellations and market orders together (correlations of the
    deviations 0.63-0.99); scaling some of them alone upsets the balance that keeps the model's book stable
    (anchored arms, reports/live_twin.md). The changes outside the season bins are global: use only for a run that
    starts at t0 and ends at t1."""
    m = float(np.exp(logm)); q = copy.deepcopy(p); s = q['season']
    j0 = max(0, (t0 - s['from']) // s['step']); j1 = min(len(s['add'][0]), -(-(t1 - s['from']) // s['step']))
    for side in (0, 1):
        for key in ('add', 'hadd', 'mkt'):
            for j in range(j0, j1):
                s[key][side][j] *= m
    c = q['cancel']; c['age_edges'] = [e / m for e in c['age_edges']]
    for side in (0, 1):
        c['planned'][side] = (np.array(c['planned'][side]) * m).tolist()
        c['reactive'][side] = (np.array(c['reactive'][side]) * m).tolist()
        if c.get('best'):
            c['best']['planned'][side] = (np.array(c['best']['planned'][side]) * m).tolist()
    if q.get('hawkes'):
        q['hawkes']['decays'] = [d * m for d in q['hawkes']['decays']]
    for key in ('refill', 'refill_cancel'):
        r = q.get(key)
        if r:
            r['window_s'] /= m; r['delay_q'] = [[x / m for x in v] for v in r['delay_q']]
            r['hazard'] = [[h * m for h in v] for v in r['hazard']]
    if q.get('ref_rate'):
        q['ref_rate'] = [x * m if j0 <= j < j1 else x for j, x in enumerate(q['ref_rate'])]
    q.setdefault('provenance', {})['twin_clock'] = {'t0': t0, 't1': t1, 'logm': logm}
    return q


# ------------------------------------------------------------------------------------------------- assimilating twin
KNOBS = ('clock', 'mkt', 'inside', 'size')


# Which market-order children the mkt knob scales (env TWIN_MKT_KIDS; recorded in the run's provenance):
#   all    children of every parent (second and third designs);
#   nonmkt children of limit orders and cancels only, not of market orders (fourth design): the knob then scales the
#          immigrants of the market-order cascades (baseline + children of adds/cancels, about half of the model's
#          market orders) and every cascade with them, while the market-order-to-market-order excitation, which carries
#          the sign memory and much of the volatility, is unchanged;
#   none   baseline only (first design).
MKT_KIDS = os.environ.get('TWIN_MKT_KIDS', 'all')
_KID_PARENTS = {'all': [0, 1, 2, 3, 4, 5], 'nonmkt': [0, 1, 2, 3], 'none': []}


def branching(h: dict, f: float = 1.0, mode: str | None = None) -> float:
    """Spectral radius of the excitation's branching matrix (children 0-3 = adds B/A, market orders B/S; their own
    parent types 0, 1, 4, 5), the market-order children of the parents of `mode` times f. Cancels are parents but
    never children (so they do not enter the matrix)."""
    A = np.array(h['alpha'], float).sum(2)[:, [0, 1, 4, 5]]
    cols = {'all': [0, 1, 2, 3], 'nonmkt': [0, 1], 'none': []}[mode or MKT_KIDS]
    A[2:, cols] *= f
    return float(max(abs(np.linalg.eigvals(A))))


def mkt_kid_cap(h: dict, rho: float = 0.9) -> float:
    """Largest factor on the market-order children that keeps the branching radius at most rho (at least 1): the
    adds that market orders trigger and the market orders that adds trigger form a loop that turns explosive at a
    factor of about e (development parameters: radius 0.55 at 1, 1.32 at e, 3.5 at e^2)."""
    if branching(h) >= rho:
        return 1.0
    lo, hi = 1.0, 64.0
    for _ in range(40):
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if branching(h, mid) < rho else (lo, mid)
    return lo


def knobs(p: dict, theta, t0: int, t1: int) -> dict:
    """The model with four live knobs for a forward run of [t0, t1) (log units, 0 = the fitted model):
    clock   business time (`clock`): every time-based parameter m = exp(theta[0]) times faster;
    mkt     market orders relative to limit orders: season.mkt bins of the window and the expected market-order
            children of the parents of MKT_KIDS times exp(theta[1]) (the baseline alone saturates: most market orders
            of the model are excitation children; first assimilation run, reports/live_twin.md); upward the children
            factor is capped by `mkt_kid_cap` (branching radius 0.9) so the excitation stays stable;
    inside  odds of placing a limit order inside the spread (offsets below 0 from the same-side best) times
            exp(theta[2]), renormalised (the spread);
    size    limit-order sizes times exp(theta[3]) (rounded, at least 1 share; the size at the best).
    The clock is global (see `clock`); the others act on [t0, t1) or are global laws of the run."""
    th = np.asarray(theta, float); q = clock(p, float(th[0]), t0, t1) if th[0] else copy.deepcopy(p)
    s = q['season']; j0 = max(0, (t0 - s['from']) // s['step']); j1 = min(len(s['add'][0]), -(-(t1 - s['from']) // s['step']))
    if th[1]:  # the whole market-order intensity: baseline and the market-order children of every parent
        for side in (0, 1):
            for j in range(j0, j1):
                s['mkt'][side][j] *= float(np.exp(th[1]))
        if q.get('hawkes') and _KID_PARENTS[MKT_KIDS]:
            f = float(np.exp(th[1])) if th[1] < 0 else min(float(np.exp(th[1])), mkt_kid_cap(q['hawkes']))
            for c in (2, 3):
                q['hawkes']['alpha'][c] = [[a * f for a in row] if pi in _KID_PARENTS[MKT_KIDS] else row
                                           for pi, row in enumerate(q['hawkes']['alpha'][c])]
    if th[2]:
        n_in = -q['off_lo']  # entries of off_probs with offset < 0
        for side in (0, 1):
            v = np.array(q['off_probs'][side], float); v[:n_in] *= np.exp(th[2]); q['off_probs'][side] = (v / v.sum()).tolist()
    if th[3]:
        vals = np.maximum(1, np.round(np.array(q['add_size']['values'], float) * np.exp(th[3]))).astype(int)
        pr = np.array(q['add_size']['probs'], float); u, inv = np.unique(vals, return_inverse=True)
        q['add_size'] = {'values': u.tolist(), 'probs': (np.bincount(inv, weights=pr) / pr.sum()).tolist()}
    q.setdefault('provenance', {})['twin_knobs'] = {'t0': t0, 't1': t1, 'theta': th.tolist(), 'names': list(KNOBS), 'mkt_kids': MKT_KIDS}
    return q
