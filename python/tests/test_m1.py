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
* PM1-7: the stratified covariates (at-best factors, distance) recovered by the ECM.
* PM1-8: the follow covariate (EV-18) through the engine: its rate ratios recovered from the simulated tables within
  10 % (the estimate is stratified by cell × 5-minute bin; within cells only, the time of day confounds it).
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


def _sim_hawkes(rng, mu, alpha, T_ns, t0):
    """Branching simulation: immigrants Poisson(μ_c) on [t0, t0 + T]; an event of child type c is a parent of type
    PARENT_OF[c] and draws Poisson(α[c', p, m]) children c' after Exp(ω_m) delays (children beyond the window dropped)."""
    from mscl_v2.calib import hawkes

    parent_of = [0, 1, 4, 5]
    ev = []
    queue = []
    for c in range(4):
        n = rng.poisson(mu[c] * T_ns / 1e9)
        queue += [(int(t0 + x), c) for x in rng.uniform(0, T_ns, n)]
    while queue:
        t, c = queue.pop()
        ev.append((t, c))
        p = parent_of[c]
        for c2 in range(4):
            for m, w in enumerate(hawkes.DECAYS):
                for _ in range(rng.poisson(alpha[c2, p, m])):
                    tc = t + max(1, int(np.ceil(rng.exponential(1 / w) * 1e9)))
                    if tc < t0 + T_ns:
                        queue.append((tc, c2))
    ev.sort()
    return ev


def test_ph1_hawkes_em_recovers_excitation():
    """PH-1: the excitation EM recovers α and the baseline from a simulated multivariate Hawkes process."""
    from mscl_v2.calib import hawkes

    rng = np.random.default_rng(11)
    mu = np.array([3.0, 2.5, 0.6, 0.5])
    alpha = np.zeros((4, 6, len(hawkes.DECAYS)))
    alpha[0, 0, 1] = 0.25  # ADD bid → ADD bid, 100 µs
    alpha[1, 1, 1] = 0.20
    alpha[0, 4, 2] = 0.40  # MKT buy → ADD bid, 1 ms
    alpha[2, 4, 3] = 0.30  # MKT buy → MKT buy, 10 ms
    alpha[3, 5, 4] = 0.25  # MKT sell → MKT sell, 0.1 s
    alpha[1, 0, 2] = 0.10
    t0, T_ns = m1.SEASON_FROM, 3 * 3600 * NS
    ev = _sim_hawkes(rng, mu, alpha, T_ns, t0)
    ts = np.array([e[0] for e in ev], dtype=np.int64)
    ct = np.array([e[1] for e in ev], dtype=np.int8)
    pt = np.array([0, 1, 4, 5], dtype=np.int8)[ct]
    days = [{"ts": ts, "ptype": pt, "ctype": ct, "cell": np.zeros(len(ts), np.int32), "sbin": m1.season_bin(ts).astype(np.int16),
             "t1": int(t0 + T_ns)}]
    nb = m1.N_SEASON
    T = np.zeros((1, 2, nb))
    edges = m1.SEASON_FROM + np.arange(nb + 1) * m1.SEASON_STEP
    T[0, 0] = np.clip(np.minimum(edges[1:], t0 + T_ns) - np.maximum(edges[:-1], t0), 0, None) / NS
    lab = {"labels": [0, 1]}
    params = {"queue_edges": [], "spread_edges": [], "add_rate": [[1.0, 0.0], [1.0, 0.0]], "mkt_rate": [[1.0, 0.0], [1.0, 0.0]],
              "season": {"add": [list(np.ones(nb))] * 2, "mkt": [list(np.ones(nb))] * 2},
              "provenance": {"diagnostics": {"merges": {k: lab for k in ("add_0", "add_1", "mkt_0", "mkt_1")}}}}
    fit = hawkes.em(days, T, params, iters=400)
    a = fit["alpha"]
    for idx in [(0, 0, 1), (1, 1, 1), (0, 4, 2), (2, 4, 3), (3, 5, 4), (1, 0, 2)]:
        assert abs(a[idx] - alpha[idx]) < 0.25 * alpha[idx] + 0.02, (idx, a[idx], alpha[idx])
    assert a[alpha == 0].max() < 0.05  # no spurious excitation
    used = T[0, 0] > 0
    rate = (fit["mu"][:, 0][:, None] * fit["season"][:, used]).mean(axis=1)
    assert np.all(np.abs(rate / mu - 1) < 0.1), (rate, mu)


def test_pm1_7_stratified_covariates_recovered():
    """The ECM of M2qd (`em_c2(size=True, NcD, ED)`) recovers known factors from Poisson counts on given exposures:
    h_B · r_p · r_s at the best and h_P · g behind it, compared on the identified products (no reactive part)."""
    rng = np.random.default_rng(11)
    nc, na = m1.N_CLASS, m1.N_AGE
    ages = np.arange(na)
    hB = np.outer(rng.uniform(0.5, 2.0, nc), np.exp(-0.08 * ages)) + 0.05
    hP = np.outer(rng.uniform(0.5, 2.0, nc), np.exp(-0.12 * ages)) + 0.01
    rp, rs, g = rng.uniform(0.3, 3.0, m1.N_ZP), rng.uniform(0.5, 2.0, m1.N_SIZE), rng.uniform(0.3, 8.0, m1.N_DIST)
    EB = rng.gamma(2.0, 2_000.0, (nc, na, m1.N_Z))
    ED = rng.gamma(2.0, 5_000.0, (nc, na, m1.N_DIST))
    lamB = hB[:, :, None] * np.outer(rp, rs).ravel()[None, None, :] * EB
    lamD = hP[:, :, None] * g[None, None, :] * ED
    Nc = np.zeros((nc, na, m1.N_DRIFT, m1.N_ZC))
    NcD = np.zeros((nc, na, m1.N_DRIFT, m1.N_DIST))
    Nc[:, :, m1.ANCHOR, 1:] = rng.poisson(lamB)
    NcD[:, :, m1.ANCHOR, :] = rng.poisson(lamD)
    Nc[:, :, :, 0] = NcD.sum(axis=3)
    EP = EB.sum(axis=2) + ED.sum(axis=2)
    ER = np.zeros(m1.N_DRIFT)
    c = m1.em_c2(Nc, EP, np.where(np.arange(m1.N_DRIFT) == m1.ANCHOR, EP.sum(), 0.0) + ER, EB, size=True, NcD=NcD, ED=ED)
    # identified products, on a fixed normalisation
    est_b = c["planned_best"][:, :, None] * c["mult"][None, None, :]
    tru_b = hB[:, :, None] * np.outer(rp, rs).ravel()[None, None, :]
    est_d = c["planned"][:, :, None] * c["dist_mult"][None, None, :]
    tru_d = hP[:, :, None] * g[None, None, :]
    wB, wD = lamB > 50, lamD > 50  # cells with enough expected counts for a 3σ check at the cell level
    rel_b = np.abs(est_b[wB] / tru_b[wB] - 1)
    rel_d = np.abs(est_d[wD] / tru_d[wD] - 1)
    assert np.median(rel_b) < 0.03 and np.median(rel_d) < 0.03, (np.median(rel_b), np.median(rel_d))
    # factor shapes (renormalised to their plain means)
    for est, tru in ((c["mult_pos"], rp), (c["mult_size"], rs), (c["dist_mult"], g)):
        np.testing.assert_allclose(est / est.mean(), tru / tru.mean(), rtol=0.02)


def test_pm1_8_follow_covariate_recovered(tmp_path):
    """PM1-8: the follow covariate (EV-18) through the engine: a fit on the real day with known follow multipliers,
    simulated for one hour; `follow_stats` / `follow_factors` on the simulated tables recover each rate ratio ψ
    (following / against within the baseline's cells) within 10 %."""
    if not SIM.exists() or not (ITCH / "INTC.arrow").exists():
        pytest.skip("flow-sim or ITCH data absent")
    _, bins, d = _real_day()
    p = m1.fit([d], bins)
    p["follow"] = [[1.6, 0.6], [1.4, 0.7], [0.8, 1.25], [1.3, 0.8]]
    pf = tmp_path / "p.json"
    m1.save(p, pf)
    stem = tmp_path / "sim"
    subprocess.run(
        [str(SIM), str(ITCH), "INTC", "--model", "m1", "--params", str(pf), "--from", "09:45", "--to", "10:45",
         "--seed", "5", "--out", str(stem)],
        check=True, capture_output=True,
    )
    us = load_unit(stem, t0=T_0945, t1=T_0945 + 3600 * NS, parts=("flow",))
    est = m1.follow_factors([m1.follow_stats(us, bins)])
    for (a, b), (ta, tb) in zip(est, p["follow"]):
        assert abs((a / b) / (ta / tb) - 1) < 0.10, (a / b, ta / tb)


def test_sqrt_law_fit_unbiased_under_noise():
    """M-LQ-07 estimator: conditional means keep negative impacts, so δ and Y are recovered when noise dominates small
    metaorders; a positive-only fit would not be."""
    from mscl_v2.exp.abm_calib import sqrt_law_fit
    rng = np.random.default_rng(7)
    phi = np.exp(rng.uniform(np.log(1e-4), np.log(3e-2), 40000))
    for delta, Y in [(0.5, 1.0), (1.0, 60.0)]:
        y = Y * phi ** delta + rng.normal(0, 0.05, phi.size)
        f = sqrt_law_fit(phi, y, 0.6 * y)
        assert abs(f["delta"] - delta) < 0.05 and abs(np.log(f["Y"] / Y)) < 0.2, f
        assert abs(f["decay_ratio_300s"] - 0.6) < 0.05
        pos = y > 0
        d_pos = np.polyfit(np.log(phi[pos]), np.log(y[pos]), 1)[0]
        assert abs(d_pos - delta) > 0.1  # the selected fit is biased


def test_ph2_state_modulated_excitation_recovered():
    """PH-2 (M5): with an exogenous two-cell state and the excitation of each child type thinned by ρ_c(cell), the EM
    with `modulate=True` recovers ρ's ratio between the cells and α; plain EM (ρ ≡ 1) does not see the ratio, and the
    modulated fit has the higher likelihood. With modulation absent the E-step is unchanged (ρ ≡ 1 bit for bit)."""
    from mscl_v2.calib import hawkes

    rng = np.random.default_rng(5)
    t0, T_ns = m1.SEASON_FROM, 3 * 3600 * NS
    # exogenous state: alternating cells 0 / 1 with Exp(20 s) sojourns
    sw = [t0]
    while sw[-1] < t0 + T_ns:
        sw.append(sw[-1] + int(rng.exponential(20.0) * NS) + 1)
    sw = np.array(sw[1:], dtype=np.int64)
    cell_at = lambda t: int(np.searchsorted(sw, t, side="right") % 2)  # noqa: E731
    rho = np.array([[1.6, 0.4], [1.6, 0.4], [1.8, 0.2], [1.8, 0.2]])  # per child type, cells 0 / 1
    rmax = rho.max(axis=1)
    mu = np.array([3.0, 2.5, 0.6, 0.5])
    alpha = np.zeros((4, 6, len(hawkes.DECAYS)))
    alpha[0, 0, 1], alpha[1, 1, 1], alpha[0, 4, 2], alpha[2, 4, 3], alpha[3, 5, 4] = 0.25, 0.2, 0.3, 0.25, 0.2
    parent_of = [0, 1, 4, 5]
    ev, queue = [], []
    for c in range(4):
        queue += [(int(t0 + x), c) for x in rng.uniform(0, T_ns, rng.poisson(mu[c] * T_ns / 1e9))]
    while queue:
        t, c = queue.pop()
        ev.append((t, c))
        for c2 in range(4):
            for m, w in enumerate(hawkes.DECAYS):
                for _ in range(rng.poisson(alpha[c2, parent_of[c], m] * rmax[c2])):
                    tc = t + max(1, int(np.ceil(rng.exponential(1 / w) * 1e9)))
                    if tc < t0 + T_ns and rng.uniform() < rho[c2, cell_at(tc)] / rmax[c2]:
                        queue.append((tc, c2))
    ev.sort()
    ts = np.array([e[0] for e in ev], dtype=np.int64)
    ct = np.array([e[1] for e in ev], dtype=np.int8)
    # the state as rows: the events plus a state-change row at each switch (not a parent, not a child)
    ts_all = np.concatenate([ts, sw[sw < t0 + T_ns]])
    ct_all = np.concatenate([ct, np.full((sw < t0 + T_ns).sum(), -1, np.int8)])
    o = np.argsort(ts_all, kind="stable")
    ts_all, ct_all = ts_all[o], ct_all[o]
    pt_all = np.where(ct_all >= 0, np.array([0, 1, 4, 5], np.int8)[np.maximum(ct_all, 0)], -1).astype(np.int8)
    cells = np.array([cell_at(t - 1) for t in ts_all], dtype=np.int32)  # state before each row
    days = [{"ts": ts_all, "ptype": pt_all, "ctype": ct_all, "cell": cells, "sbin": m1.season_bin(ts_all).astype(np.int16),
             "t1": int(t0 + T_ns)}]
    nb = m1.N_SEASON
    edges = m1.SEASON_FROM + np.arange(nb + 1) * m1.SEASON_STEP
    T = np.zeros((1, 2, nb))
    bounds = np.concatenate([[t0], sw[sw < t0 + T_ns], [t0 + T_ns]])
    for a, b in zip(bounds[:-1], bounds[1:]):
        x = cell_at(a)
        T[0, x] += np.clip(np.minimum(edges[1:], b) - np.maximum(edges[:-1], a), 0, None) / NS
    lab = {"labels": [0, 1]}
    params = {"queue_edges": [], "spread_edges": [], "add_rate": [[1.0, 1.0], [1.0, 1.0]], "mkt_rate": [[1.0, 1.0], [1.0, 1.0]],
              "season": {"add": [list(np.ones(nb))] * 2, "mkt": [list(np.ones(nb))] * 2},
              "provenance": {"diagnostics": {"merges": {k: lab for k in ("add_0", "add_1", "mkt_0", "mkt_1")}}}}
    plain = hawkes.em(days, T, params, iters=300)
    fit = hawkes.em(days, T, params, iters=300, modulate=True)
    ratio = fit["rho"][:, 0] / fit["rho"][:, 1]
    true = rho[:, 0] / rho[:, 1]
    assert np.all(np.abs(np.log(ratio / true)) < 0.35), (ratio, true)
    for idx in [(0, 0, 1), (1, 1, 1), (0, 4, 2), (2, 4, 3), (3, 5, 4)]:
        # α is identified up to ρ's normalisation (exposure-weighted mean 1); with ~equal exposure the scale is close
        assert abs(fit["alpha"][idx] - alpha[idx]) < 0.35 * alpha[idx] + 0.02, (idx, fit["alpha"][idx], alpha[idx])
    assert fit["loglik"][-1] > plain["loglik"][-1] + 10
    # ρ ≡ 1 reproduces the plain E-step
    base = np.ones((4, 2, nb))
    a = hawkes._estep_day(days[0], base, plain["alpha"])
    b = hawkes._estep_day(days[0], base, plain["alpha"], np.ones((4, 2)))
    assert np.array_equal(a[0], b[0]) and np.array_equal(a[1], b[1]) and a[3] == b[3]


def test_ph3_hit_queue_market_orders_recovered():
    """PH-3 (M6): with an exogenous hit-queue state (a buy sees a thin ask exactly when a sell sees a thick bid) and
    the whole market-order intensity of each side multiplied by f_c(bin), the EM with `qmod=True` recovers f's ratio
    between the bins and α; plain EM does not see it, the M6 fit has the higher likelihood, and `arrival_ll` of the
    fitted parameters equals the fit's log-likelihood."""
    from mscl_v2.calib import hawkes

    rng = np.random.default_rng(7)
    t0, T_ns = m1.SEASON_FROM, 3 * 3600 * NS
    sw = [t0]
    while sw[-1] < t0 + T_ns:
        sw.append(sw[-1] + int(rng.exponential(15.0) * NS) + 1)
    sw = np.array(sw[1:], dtype=np.int64)
    state_at = lambda t: int(np.searchsorted(sw, t, side="right") % 2)  # noqa: E731
    B_THIN, B_THICK = 0, 4
    qbin_at = lambda c, t: (B_THIN if state_at(t) == c else B_THICK)  # noqa: E731  (buy thin in state 0, sell in 1)
    f_true = np.array([[3.0, 0.5], [2.0, 0.6]])  # [side][thin, thick]
    fmax = f_true.max(axis=1)
    mult = lambda c, t: (1.0 if c < 2 else f_true[c - 2, 0 if qbin_at(c - 2, t) == B_THIN else 1])  # noqa: E731
    cmax = np.array([1.0, 1.0, fmax[0], fmax[1]])
    mu = np.array([3.0, 2.5, 0.4, 0.35])
    alpha = np.zeros((4, 6, len(hawkes.DECAYS)))
    alpha[0, 0, 1], alpha[1, 1, 1], alpha[0, 4, 2], alpha[2, 4, 3], alpha[3, 5, 4], alpha[2, 0, 2] = 0.25, 0.2, 0.3, 0.2, 0.2, 0.05
    parent_of = [0, 1, 4, 5]
    ev, queue = [], []
    for c in range(4):
        for x in rng.uniform(0, T_ns, rng.poisson(mu[c] * cmax[c] * T_ns / 1e9)):
            t = int(t0 + x)
            if rng.uniform() < mult(c, t) / cmax[c]:
                queue.append((t, c))
    while queue:
        t, c = queue.pop()
        ev.append((t, c))
        for c2 in range(4):
            for m, w in enumerate(hawkes.DECAYS):
                for _ in range(rng.poisson(alpha[c2, parent_of[c], m] * cmax[c2])):
                    tc = t + max(1, int(np.ceil(rng.exponential(1 / w) * 1e9)))
                    if tc < t0 + T_ns and rng.uniform() < mult(c2, tc) / cmax[c2]:
                        queue.append((tc, c2))
    ev.sort()
    ts = np.array([e[0] for e in ev], dtype=np.int64)
    ct = np.array([e[1] for e in ev], dtype=np.int8)
    ts_all = np.concatenate([ts, sw[sw < t0 + T_ns]])
    ct_all = np.concatenate([ct, np.full((sw < t0 + T_ns).sum(), -1, np.int8)])
    o = np.argsort(ts_all, kind="stable")
    ts_all, ct_all = ts_all[o], ct_all[o]
    pt_all = np.where(ct_all >= 0, np.array([0, 1, 4, 5], np.int8)[np.maximum(ct_all, 0)], -1).astype(np.int8)
    qbin = np.array([[qbin_at(c, t - 1) for t in ts_all] for c in range(2)], dtype=np.int32)
    nb = m1.N_SEASON
    edges = m1.SEASON_FROM + np.arange(nb + 1) * m1.SEASON_STEP
    T = np.zeros((1, 2, nb))
    Tq = np.zeros((2, 2, hawkes.MQ_NB, nb))
    bounds = np.concatenate([[t0], sw[sw < t0 + T_ns], [t0 + T_ns]])
    for a, b in zip(bounds[:-1], bounds[1:]):
        d = np.clip(np.minimum(edges[1:], b) - np.maximum(edges[:-1], a), 0, None) / NS
        T[0, 0] += d
        for c in range(2):
            Tq[c, 0, qbin_at(c, a)] += d
    Nq = np.zeros((2, hawkes.MQ_NB))
    for c in range(2):
        np.add.at(Nq[c], qbin[c][ct_all == 2 + c], 1)
    day = {"ts": ts_all, "ptype": pt_all, "ctype": ct_all, "cell": np.zeros(len(ts_all), np.int32),
           "sbin": m1.season_bin(ts_all).astype(np.int16), "t1": int(t0 + T_ns), "qbin": qbin, "Tq": Tq, "Nq": Nq}
    lab = {"labels": [0, 0]}
    params = {"queue_edges": [], "spread_edges": [], "add_rate": [[1.0, 1.0], [1.0, 1.0]], "mkt_rate": [[1.0, 1.0], [1.0, 1.0]],
              "season": {"add": [list(np.ones(nb))] * 2, "mkt": [list(np.ones(nb))] * 2},
              "provenance": {"diagnostics": {"merges": {k: lab for k in ("add_0", "add_1", "mkt_0", "mkt_1")}}}}
    plain = hawkes.em([day], T, params, iters=300)
    fit = hawkes.em([day], T, params, iters=300, qmod=True, accel="squarem")
    ratio = fit["fq"][:, B_THIN] / fit["fq"][:, B_THICK]
    true = f_true[:, 0] / f_true[:, 1]
    assert np.all(np.abs(np.log(ratio / true)) < 0.25), (ratio, true)
    assert np.allclose(fit["fq"][:, -1], 1.0)
    for idx in [(0, 0, 1), (1, 1, 1), (0, 4, 2)]:
        assert abs(fit["alpha"][idx] - alpha[idx]) < 0.2 * alpha[idx] + 0.02, (idx, fit["alpha"][idx], alpha[idx])
    # MKT children's α and μ are identified up to f's normalisation; their product with f is what is checked
    for c, idx in ((2, (2, 4, 3)), (3, (3, 5, 4))):
        w = Tq[c - 2].sum(axis=(0, 2))
        fbar_true = (f_true[c - 2, 0] * w[B_THIN] + f_true[c - 2, 1] * w[B_THICK]) / (w[B_THIN] + w[B_THICK])
        fbar_fit = (fit["fq"][c - 2] * w).sum() / w.sum()
        assert abs(fit["alpha"][idx] * fbar_fit - alpha[idx] * fbar_true) < 0.25 * alpha[idx] * fbar_true + 0.02
    assert fit["loglik"][-1] > plain["loglik"][-1] + 50
    out = {"mu": fit["mu"], "season": fit["season"], "alpha": fit["alpha"], "fq": fit["fq"], "iterations": 1, "loglik": [0.0]}
    q = hawkes.add_to_params(params, out)
    assert q["mkt_queue"]["edges"] == list(hawkes.MQ_EDGES) and len(q["mkt_queue"]["mult"][0]) == hawkes.MQ_NB - 1
    ll = hawkes.arrival_ll(day, T[0], q)["ll"]
    assert abs(ll - fit["loglik"][-1]) < 1e-4 * abs(ll) + 1.0, (ll, fit["loglik"][-1])
