"""M1 estimator tests (`python/mscl_v2/calib/m1.py`).

* PM1-1: the truncated categorical MLE recovers p from draws truncated at random lower bounds.
* PM1-2: iterative proportional fitting recovers μ(cell) and the seasonality from Poisson counts with day effects.
* PM1-3: the C2 EM recovers planned and reactive hazards from counts generated with joint exposures it never sees.
* PM1-4: cell merging leaves every group with ≥ 60 s and ≥ 50 events and logs each merge.
* PM1-5: real day (INTC 30 Dec 2019, skipped if absent): occupation adds up to the window; the planned and reactive
  exposures describe the same population; M1 and M0 see the same cancellations.
* PM1-6: closed loop (skipped without the data and the `flow-sim` binary): a fit on the real day, simulated for one
  hour through the engine, generates ADD / MKT counts equal to the fitted rates integrated over the simulated states
  and cancellations equal to the C2 compensator, all from the simulated tables.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np
import pytest

from mscl_v2.bench.tables import NS, T_0945, load_unit
from mscl_v2.calib import m1

ROOT = Path(__file__).resolve().parents[2]
REAL = ROOT / "data/flow/real/2019-12-30/INTC"
ITCH = ROOT / "data/nasdaq/itch/2019-12-30"
SIM = ROOT / "target/release/flow-sim"


def test_pm1_1_truncated_categorical():
    rng = np.random.default_rng(1)
    p = np.array([0.05, 0.1, 0.3, 0.2, 0.15, 0.1, 0.06, 0.04])
    K = len(p)
    G = 6
    lo = np.array([0, 1, 2, 3, 4, 5])
    counts = np.zeros((G, K))
    for g in range(G):
        q = np.where(np.arange(K) >= lo[g], p, 0.0)
        counts[g] = rng.multinomial(40_000, q / q.sum())
    est = m1.truncated_categorical(counts, lo)
    assert np.max(np.abs(est - p)) < 0.01, (est, p)
    # the naive pooled frequencies are biased toward large categories
    naive = counts.sum(axis=0) / counts.sum()
    assert np.max(np.abs(naive - p)) > 0.03
    # upper truncation
    hi = (K - 1) - lo
    counts_u = np.zeros((G, K))
    for g in range(G):
        q = np.where(np.arange(K) <= hi[g], p, 0.0)
        counts_u[g] = rng.multinomial(40_000, q / q.sum())
    est_u = m1.truncated_categorical_upper(counts_u, hi)
    assert np.max(np.abs(est_u - p)) < 0.01


def test_pm1_2_ipf():
    rng = np.random.default_rng(2)
    nd, nc, nb = 8, 12, 10
    mu = rng.uniform(0.5, 5.0, nc)
    s = rng.uniform(0.5, 1.5, nb)
    s /= s.mean()
    u = rng.uniform(0.7, 1.3, nd)
    u /= u.mean()
    T = rng.uniform(0, 300, (nd, nc, nb)) * (rng.random((nd, nc, nb)) < 0.8)
    N = rng.poisson(mu[None, :, None] * s[None, None, :] * u[:, None, None] * T).astype(float)
    r = m1.ipf(N, T, np.arange(nc), day_effects=True)
    assert np.max(np.abs(r["mu"] / mu - 1)) < 0.03
    assert np.max(np.abs(r["season"] / s - 1)) < 0.03
    assert np.max(np.abs(r["day"] / u - 1)) < 0.03
    assert abs(r["season"].mean() - 1) < 1e-9 and abs(r["day"].mean() - 1) < 1e-9
    # the pooled fit (the M1 default, no day effects) recovers μ and s when days do not differ
    N1 = rng.poisson(mu[None, :, None] * s[None, None, :] * T).astype(float)
    r1 = m1.ipf(N1, T, np.arange(nc))
    assert np.all(r1["day"] == 1.0)
    n_c = (mu[:, None] * s[None, :] * T.sum(axis=0)).sum(axis=1)  # expected events per cell
    n_b = (mu[:, None] * s[None, :] * T.sum(axis=0)).sum(axis=0)  # per bin
    assert np.all(np.abs(r1["mu"] / mu - 1) < 4.5 / np.sqrt(n_c)), r1["mu"] / mu - 1
    assert np.all(np.abs(r1["season"] / s - 1) < 4.5 / np.sqrt(n_b))


def test_pm1_3_c2_em():
    rng = np.random.default_rng(3)
    nc, na = m1.N_CLASS, m1.N_AGE
    hP = rng.uniform(0.001, 0.5, (nc, na)) * np.exp(-np.arange(na) / 15.0)[None, :] * 50
    hR = np.array([0.02, 0.05, 0.0, 0.08, 0.04, 0.01])
    # joint exposure (class, age, drift), unknown to the estimator; old orders are drifted more often
    E = rng.uniform(50, 500, (nc, na, m1.N_DRIFT))
    E *= np.linspace(1.5, 0.5, na)[None, :, None]
    E[:, :, m1.ANCHOR] *= np.linspace(4.0, 0.2, na)[None, :]
    lam = (hP[:, :, None] + hR[None, None, :]) * E
    # the reactive part is a small addition to large planned hazards: check unbiasedness over replications
    reps = []
    for _ in range(12):
        r = m1.em_c2(rng.poisson(lam).astype(float), E.sum(axis=2), E.sum(axis=(0, 1)))
        assert r["reactive"][m1.ANCHOR] == 0.0
        reps.append(r)
    est = np.array([r["reactive"] for r in reps])
    big = hR > 0
    se = est.std(axis=0, ddof=1) / np.sqrt(len(est))
    assert np.all(np.abs(est.mean(axis=0) - hR)[big] < 4 * se[big]), (est.mean(axis=0), hR, se)
    assert np.all(est.std(axis=0)[big] < 0.5 * hR[big] + 0.004)
    w = lam.sum(axis=2) > 2000
    assert np.median(np.abs(reps[0]["planned"][w] / hP[w] - 1)) < 0.05


def test_pm1_4_merge_cells():
    rng = np.random.default_rng(4)
    nc = 7 * m1.Q_BINS * m1.Q_BINS
    T = rng.uniform(0, 2000, nc) * (rng.random(nc) < 0.6)
    N = rng.poisson(T * 0.3).astype(float)
    lab, log = m1.merge_cells(T, N, [2, 1, 0])
    for g in np.unique(lab):
        assert T[lab == g].sum() >= m1.MIN_EXPOSURE and N[lab == g].sum() >= m1.MIN_EVENTS
    assert len(np.unique(lab)) == nc - len(log)
    assert all(e["exposure_s"] < m1.MIN_EXPOSURE or e["events"] < m1.MIN_EVENTS for e in log)


def _real_day():
    if not Path(f"{REAL}.flow.arrow").exists():
        pytest.skip("local INTC flow tables absent")
    u = load_unit(REAL, parts=("flow", "orders"), orders_alive=True)
    bins = m1.bins_from([m1.queue_occupation(u)], [m1.spread_occupation(u)])
    return u, bins, m1.day_stats(u, bins, "INTC")


def test_pm1_5_real_day_consistency():
    u, bins, d = _real_day()
    assert abs(d.T.sum() - (u.t1 - u.t0) / NS) < 1e-6
    assert abs(d.EP.sum() - d.ER.sum()) < 1e-6 * d.ER.sum()
    assert d.Nc.sum() == d.m0c["cancel_n"].sum() > 100_000
    assert d.dropped["cancels_unknown_drift"] == 0
    qe = bins["queue"]
    assert len(qe) == m1.Q_BINS - 1 and all(a < b for a, b in zip(qe, qe[1:]))
    assert bins["spread"] == [2]  # INTC 2019: one-tick spreads 99.8 % of the time → bins 1 and ≥ 2


def test_pm1_6_closed_loop_exactness(tmp_path):
    if not SIM.exists() or not (ITCH / "INTC.arrow").exists():
        pytest.skip("flow-sim or ITCH data absent")
    _, bins, d = _real_day()
    p = m1.fit([d], bins)
    pf = tmp_path / "p.json"
    m1.save(p, pf)
    stem = tmp_path / "sim"
    subprocess.run(
        [str(SIM), str(ITCH), "INTC", "--model", "m1", "--params", str(pf), "--from", "09:45", "--to", "10:45",
         "--seed", "3", "--out", str(stem)],
        check=True, capture_output=True,
    )
    us = load_unit(stem, t0=T_0945, t1=T_0945 + 3600 * NS, parts=("flow", "orders"), orders_alive=True)
    s = m1.day_stats(us, bins, "sim")
    z = lambda n, m: (n - m) / max(np.sqrt(m), 1.0)  # noqa: E731
    for k in range(2):
        for key, rk, sk in (("N_add", "add_rate", "add"), ("N_mkt", "mkt_rate", "mkt")):
            exp = float((np.array(p[rk][k])[:, None] * np.array(p["season"][sk][k])[None, :] * s.T).sum())
            n = getattr(s, key)[k].sum()
            assert abs(z(n, exp)) < 5, (key, k, n, exp)
        hp, hr = np.array(p["cancel"]["planned"][k]), np.array(p["cancel"]["reactive"][k])
        exp = float((hp * s.EP[k]).sum() + (hr * s.ER[k]).sum())
        # cancels of adopted real orders follow the same hazards (residual lives), so they count as well
        assert abs(z(s.Nc[k].sum(), exp)) < 5, ("cancels", k, s.Nc[k].sum(), exp)
