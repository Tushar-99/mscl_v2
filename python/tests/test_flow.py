"""Stage 7 increment 1, Python side: metric helpers, the R2R pass test and the M0 estimator.

PF-1 Kaplan–Meier against a hand computation; PF-2 every metric distance is 0 between a unit and itself and
symmetric between two units; PF-3 the exact binomial test reproduces the rejection sizes of
`statistical_fidelity.md` §4; PF-4 the M0 estimator recovers known Poisson rates from synthetic day statistics and
its bootstrap intervals cover them; PF-5 (real data, skipped if absent) unit statistics of a real day.
"""

from pathlib import Path

import numpy as np
import pytest

from mscl_v2.bench import metrics as M
from mscl_v2.bench import r2r
from mscl_v2.calib import m0

ROOT = Path(__file__).resolve().parents[2]


def test_pf1_kaplan_meier():
    t = np.array([1.0, 2.0, 2.0, 3.0, 4.0])
    e = np.array([1, 1, 0, 1, 0])
    s = M._km(t, e, np.array([0.5, 1.0, 2.0, 3.5, 5.0]))
    # S(1) = 4/5; S(2) = 4/5 · (1 − 1/4) = 0.6; S(3) = 0.6 · (1 − 1/2) = 0.3
    assert np.allclose(s, [1.0, 0.8, 0.6, 0.3, 0.3])


def _fake_stats(rng, n_grid=5000, n_flow=20000):
    """Unit statistics built from random samples with the shapes `unit_stats` produces."""
    F = {"secs": 21600.0}
    F["bs10"] = rng.uniform(0, 0.01)
    F["bs01"] = rng.integers(0, 50, (3, M.SPREAD_MAX + 1)).astype(float)
    F["bs02"] = (M._qs(rng.normal(5, 1, n_grid)), M._qs(rng.normal(5, 1, n_grid)))
    F["bs03"] = rng.uniform(100, 1000, 2 * M.SHAPE)
    F["bs04"] = M._qs(rng.uniform(-1, 1, n_grid))
    F["of05"] = rng.integers(0, 400, (5, M.OFF_HI - M.OFF_LO + 1)).astype(float)
    F["of07"] = rng.integers(0, 400, (3, M.U_BINS)).astype(float)
    F["of11"] = rng.integers(0, 400, (3, 5)).astype(float)
    F["of01"] = rng.uniform(0, 3, (6, 72))
    F["of01s"] = rng.normal(0, 0.5, (6, 72))
    F["of03"] = M._qs(rng.normal(-3, 1, n_flow))
    F["of04"] = rng.integers(0, 400, (2, len(M.SIZE_ATOMS) + 5)).astype(float)
    F["of06"] = np.sort(rng.uniform(0, 1, len(M.AGE_GRID)))[::-1]
    F["tm02"] = 0.5 * M.SIGN_LAGS ** -rng.uniform(0.3, 0.8) + rng.normal(0, 0.01, len(M.SIGN_LAGS))
    return F


def test_pf2_distances_zero_and_symmetric():
    rng = np.random.default_rng(1)
    a, b = _fake_stats(rng), _fake_stats(rng)
    for mid, _, _ in M.METRICS:
        assert M.distance(mid, a, a) == pytest.approx(0.0, abs=1e-12), mid
        assert M.distance(mid, a, b) == pytest.approx(M.distance(mid, b, a), rel=1e-12), mid
        assert M.distance(mid, a, b) > 0, mid
    # TV distances lie in [0, 1]
    for mid in ("M-BS-01", "M-OF-05", "M-OF-07", "M-OF-11", "M-OF-04"):
        assert 0 <= M.distance(mid, a, b) <= 1
    # one-sided empty-side rule
    a["bs10"], b["bs10"] = 0.01, 0.02
    assert M.sim_distance("M-BS-10", a, b) == 0.0 and M.sim_distance("M-BS-10", b, a) == pytest.approx(0.01)


def test_pf3_binomial_sizes():
    # statistical_fidelity.md §4: reject if passes ≤ k; actual sizes 0.013, 0.043, 0.042, 0.034
    for n, k, size in [(10, 6, 0.013), (20, 15, 0.043), (40, 32, 0.042), (60, 49, 0.034)]:
        assert r2r.binom_cdf(k, n, 0.9) == pytest.approx(size, abs=6e-4)
        assert r2r.binom_cdf(k + 1, n, 0.9) > 0.05


def test_pf4_m0_estimator_recovers_rates():
    rng = np.random.default_rng(7)
    d = 12
    lam = np.zeros((2, m0.D_MAX + 1))
    lam[:, 1 : d + 1] = 5.0 / np.arange(1, d + 1)
    theta = np.zeros((2, m0.D_MAX + 1))
    theta[:, 1 : d + 1] = 0.2 / np.arange(1, d + 1)
    mkt = np.array([0.3, 0.4])
    days = []
    for k in range(40):
        secs = 21600.0
        expo = rng.uniform(1e4, 5e4, (2, m0.D_MAX + 1))
        days.append(
            m0.DayStats(
                name=f"d{k}",
                secs=secs,
                add=rng.poisson(lam * secs).astype(float),
                cancel=rng.poisson(theta * expo).astype(float),
                exposure=expo,
                mkt=rng.poisson(mkt * secs).astype(float),
                add_sizes=rng.choice([100, 200, 300], 1000),
                mkt_sizes=rng.choice([50, 100], 300),
                dropped={"partial_cancels": 0},
            )
        )
    p = m0.fit(days, d=d)
    a, c = np.array(p["add_rate"]), np.array(p["cancel_rate"])
    assert np.allclose(a, lam[:, : d + 1], rtol=0.02)
    assert np.allclose(c[:, 1:], theta[:, 1 : d + 1], rtol=0.05)
    assert np.allclose(p["mkt_rate"], mkt, rtol=0.03)
    boots = m0.bootstrap(days, 200, seed=3, d=d)
    bs = np.array([np.array(b["add_rate"])[:, 1:6] for b in boots])
    lo, hi = np.quantile(bs, 0.05, axis=0), np.quantile(bs, 0.95, axis=0)
    assert ((lo <= lam[:, 1:6]) & (lam[:, 1:6] <= hi)).mean() >= 0.6
    assert p["add_size"]["values"] == [100, 200, 300] and abs(sum(p["add_size"]["probs"]) - 1) < 1e-12


@pytest.mark.skipif(not (ROOT / "data/flow/real/2019-12-30/PEP.flow.arrow").exists(), reason="real flow tables absent")
def test_pf5_real_unit_stats():
    from mscl_v2.bench.tables import load_unit

    u = load_unit(ROOT / "data/flow/real/2019-12-30/PEP")
    e = M.stock_edges([u])
    F = M.unit_stats(u, e)
    assert F["bs10"] == 0.0  # PEP has both sides all day
    assert F["bs01"].sum() > 200_000  # 6 h of 100-ms samples
    for mid, _, _ in M.METRICS:
        assert M.distance(mid, F, F) == pytest.approx(0.0, abs=1e-12)
    # fleeting cancellations exist in real data (EV-08)
    assert F["fleeting"][0] > 0.01
