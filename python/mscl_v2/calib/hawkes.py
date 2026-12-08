"""Excitation of the arrival processes (M3, `order_flow_models.md` §2.2 and §5.3; `parameter_estimation.md` §4).

Children (the excited arrival processes, as in M1/M2): ADD bid, ADD ask (non-replace population adds inside the offset
support) and MKT buy, MKT sell (aggressor side known). Parents: the visible ADDs and CANCELs (incl. replace legs) of the
population (placed 1 … 200 ticks from the opposite best: the events the generator can produce; deep quotes, EV-12, would
excite children that a simulation never gets) and the MKTs, by side. Intensity of child type e:

    λ_e(t) = μ_e(x_t) s_e(τ_t) + Σ_{e', m} α^m_{e e'} ω_m Σ_{parents j of type e', t_j < t} exp(−ω_m (t − t_j))

on a fixed decay grid ω (`DECAYS`, 10 µs … 1 s mean delays: the real inter-arrival gaps are 10⁻⁴–10⁻⁶·⁵ s, EV-14).
Deviations from `parameter_estimation.md` §4, recorded: the grid reaches 10 µs (§4's fastest is 0.35 ms); excitation is
not multiplied by the seasonality (it acts on µs–s scales). Parents at the same nanosecond as a child do not excite it
(those pairs are mechanical: resting remainders after a trade, replace legs).

EM with branching (`em`): the E-step attributes every child to the baseline or to a (parent type, decay) class; the
M-step updates α in closed form and the baseline by the occupation-time IPF of `calib/m1.py` on the baseline
responsibilities (cell merges of the M1 fit). The sequential pass is numba-compiled.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import numpy as np
from numba import njit

from ..bench.tables import ADD, CANCEL, MKT, NS
from . import m1

RHO_PRIOR = 5.0  # M5: pseudo-children shrinking each cell's excitation multiplier toward its current level
# M6 (Stage 7 increment 9): bins of the displayed queue a market order would hit, in shares: [0, 100), [100, 200), …,
# [5000, ∞), plus one bin for an empty side (multiplier fixed at 1)
MQ_EDGES = (100, 200, 500, 1000, 2000, 5000)
MQ_NB = len(MQ_EDGES) + 2
MQ_PRIOR = 5.0  # M6: pseudo-children shrinking each hit-queue multiplier toward 1
DECAYS = np.array([1e5, 1e4, 1e3, 1e2, 1e1, 1.0])  # ω (1/s): mean delays 10 µs, 100 µs, 1 ms, 10 ms, 0.1 s, 1 s
N_CHILD, N_PARENT = 4, 6  # children: ADD b, ADD a, MKT buy, MKT sell; parents: ADD b, ADD a, CAN b, CAN a, MKT buy, MKT sell
CHILD_OF_PARENT = np.array([0, 1, -1, -1, 2, 3])  # parent type → child type (cancels are not children)


def events(u, bins: dict, mq: bool = False) -> dict:
    """Event arrays of one unit, in time order: ts (ns), parent type (−1 none), child type (−1 none), state cell and
    season bin of child events. `mq`: also the M6 tables (`mq_tables`)."""
    f = u.flow
    kind, side = f["kind"], f["side"]
    off = f["off"]
    s = np.where(side > 0, 0, 1)
    ptype = np.full(len(kind), -1)
    pop = f["pop"].astype(bool)
    ptype[(kind == ADD) & pop] = s[(kind == ADD) & pop]
    ptype[(kind == CANCEL) & pop] = 2 + s[(kind == CANCEL) & pop]
    mk = (kind == MKT) & (side != 0)
    ptype[mk] = 4 + s[mk]
    ctype = np.full(len(kind), -1)
    ok_off = ~np.isfinite(off) | ((off >= m1.OFF_LO) & (off <= m1.OFF_HI))
    a = (kind == ADD) & ~f["repl"].astype(bool) & f["pop"].astype(bool) & ok_off
    ctype[a] = s[a]
    ctype[mk] = 2 + s[mk]
    ev = {
        "ts": f["ts"].astype(np.int64),
        "ptype": ptype.astype(np.int8),
        "ctype": ctype.astype(np.int8),
        "cell": m1.cells(f, bins).astype(np.int32),
        "sbin": m1.season_bin(f["ts"]).astype(np.int16),
        "t1": int(u.t1),
    }
    if mq:
        ev.update(mq_tables(u, ev, m1.n_cells(bins)))
    return ev


def mq_bins(f: dict) -> np.ndarray:
    """M6: per row, the hit-queue bin before it [MKT buy (best ask queue), MKT sell (best bid queue), row]; MQ_NB − 1
    when that side is empty. As `m1::MktQueue::bin`."""
    out = np.empty((2, len(f["ts"])), np.int32)
    for c, col in enumerate(("qa", "qb")):
        q = np.nan_to_num(f[col].astype(float))
        out[c] = np.where(q > 0, np.searchsorted(np.asarray(MQ_EDGES), q, side="right"), MQ_NB - 1)
    return out


def mq_tables(u, ev: dict, nc: int) -> dict:
    """M6 tables of one day: hit-queue bins `qbin` [2, row]; occupation `Tq` [MKT side, cell, hit-queue bin, season
    bin] on the convention of `m1._occupation` (Σ over the hit-queue bins = the day's T); market-order children by
    hit-queue bin `Nq` [MKT side, bin]."""
    qb = mq_bins(u.flow)
    Tq = np.stack([m1._occupation(u, ev["cell"].astype(np.int64) * MQ_NB + qb[c], nc * MQ_NB).reshape(nc, MQ_NB, -1)
                   for c in range(2)])
    Nq = np.zeros((2, MQ_NB))
    for c in range(2):
        k = ev["ctype"] == 2 + c
        np.add.at(Nq[c], qb[c][k], 1)
    return {"qbin": qb, "Tq": Tq, "Nq": Nq}


def day_mq_kernel(ev: dict) -> np.ndarray:
    """M6: excitation exposure by hit-queue bin, Iq [MKT side, parent, decay, bin] (`_kernel_by_cell` on the bins),
    computed once and kept in the event dict."""
    if "Iq" not in ev:
        ev["Iq"] = np.stack([_kernel_by_cell(ev["ts"], ev["ptype"], ev["qbin"][c], DECAYS, ev["t1"], N_PARENT, MQ_NB)
                             for c in range(2)])
    return ev["Iq"]


@njit(cache=True, nogil=True)
def _den(ts, ptype, omega, t1, npar):
    """The α denominators Σ_j (1 − exp(−ω (t1 − t_j))) per (parent type, decay): fixed by the data."""
    nm = len(omega)
    den = np.zeros((npar, nm))
    for k in range(len(ts)):
        p = ptype[k]
        if p >= 0:
            for m in range(nm):
                den[p, m] += 1.0 - np.exp(-omega[m] * (t1 - ts[k]) * 1e-9)
    return den


def day_den(ev: dict) -> np.ndarray:
    """`_den` of one day, computed once and kept in the event dict."""
    if "den" not in ev:
        ev["den"] = _den(ev["ts"], ev["ptype"], DECAYS, ev["t1"], N_PARENT)
    return ev["den"]


@njit(cache=True, nogil=True)
def _kernel_by_cell(ts, ptype, cell, omega, t1, npar, ncell):
    """M5: I[p, m, x] = ∫ 1{x_t = x} ω_m Σ_{parents j of type p, t_j < t} exp(−ω_m (t − t_j)) dt over [ts[0], t1]: the
    excitation exposure by state cell. The state between rows k and k + 1 is the cell of row k + 1 (state before it);
    after the last row, the last row's cell. Σ_x I equals `_den` up to the parents of the last timestamp."""
    nm = len(omega)
    I = np.zeros((npar, nm, ncell))
    R = np.zeros((npar, nm))
    n = len(ts)
    for k in range(n):
        p = ptype[k]
        if p >= 0:
            for m in range(nm):
                R[p, m] += 1.0
        t_next = ts[k + 1] if k + 1 < n else t1
        x = cell[k + 1] if k + 1 < n else cell[k]
        dt = (t_next - ts[k]) * 1e-9
        if dt > 0:
            for m in range(nm):
                f = np.exp(-omega[m] * dt)
                for q in range(npar):
                    if R[q, m] > 0:
                        I[q, m, x] += R[q, m] * (1.0 - f)
                        R[q, m] *= f
    return I


def day_kernel(ev: dict, ncell: int) -> np.ndarray:
    """`_kernel_by_cell` of one day, computed once and kept in the event dict."""
    if "kcell" not in ev or ev["kcell"].shape[2] != ncell:
        ev["kcell"] = _kernel_by_cell(ev["ts"], ev["ptype"], ev["cell"], DECAYS, ev["t1"], N_PARENT, ncell)
    return ev["kcell"]


@njit(cache=True, nogil=True)
def _estep(ts, ptype, ctype, cell, sbin, base, alpha, omega, rho):
    """One pass: baseline responsibilities by (child type, cell, bin), α numerators and Σ log λ. One exp per decay
    and timestamp gap (2.9× faster than one per (parent, decay) on Haswell, same values bit for bit)."""
    nc, ncell, nb = base.shape
    npar, nm = alpha.shape[1], alpha.shape[2]
    pi0 = np.zeros((nc, ncell, nb))
    exc = np.zeros((nc, ncell))
    num = np.zeros((nc, npar, nm))
    R = np.zeros((npar, nm))
    e = np.zeros(nm)
    pending = np.zeros(npar, dtype=np.int64)  # parents at the current timestamp, added after its children
    ll = 0.0
    t_last = ts[0] if len(ts) else 0
    n = len(ts)
    i = 0
    contrib = np.zeros((npar, nm))
    while i < n:
        t = ts[i]
        dt = (t - t_last) * 1e-9
        if dt > 0:
            for m in range(nm):
                e[m] = np.exp(-omega[m] * dt)
            for p in range(npar):
                for m in range(nm):
                    R[p, m] = (R[p, m] + pending[p]) * e[m]
                pending[p] = 0
            t_last = t
        # all events at timestamp t: children first (excited by strictly earlier parents), then parents
        j = i
        while j < n and ts[j] == t:
            c = ctype[j]
            if c >= 0:
                b0 = base[c, cell[j], sbin[j]]
                lam = b0
                r_c = rho[c, cell[j]]
                for p in range(npar):
                    for m in range(nm):
                        x = r_c * alpha[c, p, m] * omega[m] * R[p, m]
                        contrib[p, m] = x
                        lam += x
                if lam > 0:
                    ll += np.log(lam)
                    pi0[c, cell[j], sbin[j]] += b0 / lam
                    exc[c, cell[j]] += 1.0 - b0 / lam
                    for p in range(npar):
                        for m in range(nm):
                            num[c, p, m] += contrib[p, m] / lam
            j += 1
        for k in range(i, j):
            p = ptype[k]
            if p >= 0:
                pending[p] += 1
        i = j
    return pi0, num, ll, exc


def _estep_day(ev: dict, base: np.ndarray, alpha: np.ndarray, rho: np.ndarray | None = None):
    r = np.ones((base.shape[0], base.shape[1])) if rho is None else rho
    pi0, num, ll, exc = _estep(ev["ts"], ev["ptype"], ev["ctype"], ev["cell"], ev["sbin"], base, alpha, DECAYS, r)
    if rho is None:
        return pi0, num, day_den(ev), ll
    return pi0, num, day_den(ev), ll, exc, day_kernel(ev, base.shape[1])


def estep_days(days_ev: list[dict], base: np.ndarray, alpha: np.ndarray, threads: int = 1, rho: np.ndarray | None = None):
    """The E-step over days, in parallel threads (the numba kernels release the GIL)."""
    run = lambda ev: _estep_day(ev, base, alpha, rho)  # noqa: E731
    if threads > 1 and len(days_ev) > 1:
        with ThreadPoolExecutor(threads) as ex:
            return list(ex.map(run, days_ev))
    return [run(ev) for ev in days_ev]


def em(days_ev: list[dict], T: np.ndarray, params: dict, iters: int = 200, tol: float = 1e-8, alpha0: float = 0.01,
       verbose: bool | int = False, init: dict | None = None, threads: int = 1, accel: str | None = None,
       modulate: bool = False, rho_prior: float = RHO_PRIOR, qmod: bool = False, mq_prior: float = MQ_PRIOR) -> dict:
    """Joint EM of the baseline (μ per cell, seasonality per child type) and the excitation α [child, parent, decay].
    `T` [day, cell, bin] occupation; `params` an M1/M2 parameter object (bins, cell merges, starting baseline);
    `init` a previous fit to start from (warm start of leave-one-day-out folds). `iters` bounds the E-steps.

    `accel="squarem"`: SQUAREM, scheme S3 [varadhan2008simple]. Plain EM crawls along the ridge where excitation by
    an add and by a cancel of the same instant are nearly interchangeable (replace legs, fleeting orders); SQUAREM
    extrapolates x0 − 2a r + a² v from two EM steps (r = x1 − x0, v = x2 − 2x1 + x0, a = −|r|/|v|, at most −1), on
    x = log θ for the positive parameters (zeros stay zero: EM keeps them there), takes one stabilising EM step, and
    falls back to θ2 when the log-likelihood at the extrapolated point is below that at θ1 (monotone by construction).
    The step bound starts at 1 and grows ×4 whenever it binds (and the step is accepted), shrinks ÷4 after a
    rejection.

    `modulate=True` (M5, Stage 7 increment 8): the excitation of child type c is multiplied by ρ_c(x_t), a profile
    over the state cells, λ_c = μ_c(x) s_c(τ) + ρ_c(x) Σ α φ. M-step: α_cpm = num_cpm / Σ_x ρ_c(x) I_pm(x) and
    ρ_c(x) = (exc_c(x) + κ ρ_c(x)) / (Σ_pm α_cpm I_pm(x) + κ) with κ = `rho_prior` pseudo-children toward the current
    level, then normalised to an exposure-weighted mean 1 (Σ_x ρ_c(x) K_c(x) = Σ_x K_c(x), K_c = Σ_pm α I), which
    fixes the scale between ρ and α. exc_c(x) are the children of type c in cell x attributed to excitation, I the
    excitation exposure by cell (`_kernel_by_cell`).

    `qmod=True` (M6, Stage 7 increment 9): the whole intensity of a market order (baseline and excitation) is
    multiplied by f_c(b_t), a profile over the bins b of the displayed queue it would hit (`MQ_EDGES`; f ≡ 1 when that
    side is empty), λ_c = f_c(b) [μ_c(x) s_c(τ) + Σ α φ]. f cancels in the branching responsibilities, so the E-step
    is unchanged; the M-step weights the exposures by f: μ and s by the IPF on Σ_b f T(x, b, τ), α_cpm = num_cpm /
    Σ_b f I_pm(b); then f_c(b) = (N_c(b) + κ) / (Λ_c(b) + κ) with Λ the intensity without f integrated over bin b and
    κ = `mq_prior` pseudo-children toward 1, normalised to Σ_b f Λ = Σ_b Λ. Needs the events with `mq=True`."""
    if modulate and qmod:
        raise ValueError("em: modulate (M5) and qmod (M6) are exclusive")
    nq = len(params["queue_edges"]) + 1
    ncell = (len(params["spread_edges"]) + 2) * nq * nq
    labels = m1.merge_labels(params)
    lab = [np.asarray(labels[k]) for k in ("add_0", "add_1", "mkt_0", "mkt_1")]
    mu = np.array([params["add_rate"][0], params["add_rate"][1], params["mkt_rate"][0], params["mkt_rate"][1]])
    season = np.array([params["season"]["add"][0], params["season"]["add"][1], params["season"]["mkt"][0], params["season"]["mkt"][1]])
    alpha = np.full((N_CHILD, N_PARENT, len(DECAYS)), alpha0)
    rho = np.ones((N_CHILD, ncell))
    if init is not None:
        mu, season, alpha = init["mu"].copy(), init["season"].copy(), init["alpha"].copy()
        if modulate and init.get("rho") is not None:
            rho = init["rho"].copy()
    Tsum = T.sum(axis=0, keepdims=True)
    fq = np.ones((2, MQ_NB))
    if qmod:
        if init is not None and init.get("fq") is not None:
            fq = init["fq"].copy()
        Tq = sum(ev["Tq"] for ev in days_ev)
        Iq = sum(day_mq_kernel(ev) for ev in days_ev)
        Nq = sum(ev["Nq"] for ev in days_ev)
        if not np.allclose(Tq.sum(axis=2), Tsum[0][None], rtol=1e-6, atol=1e-6):
            raise ValueError("em: the M6 occupation does not add up to T")

    def step(mu, season, alpha, rho, fq):
        """E-step at θ = (μ, s, α, ρ, f) → log-likelihood at θ; M-step → the next θ."""
        base = mu[:, :, None] * season[:, None, :]
        pi0 = np.zeros((N_CHILD, ncell, m1.N_SEASON))
        num = np.zeros_like(alpha)
        den = np.zeros((N_PARENT, len(DECAYS)))
        exc = np.zeros((N_CHILD, ncell))
        I = np.zeros((N_PARENT, len(DECAYS), ncell))
        ll = 0.0
        for out in estep_days(days_ev, base, alpha, threads, rho if modulate else None):
            pi0 += out[0]
            num += out[1]
            den += out[2]
            ll += out[3]
            if modulate:
                exc += out[4]
                I += out[5]
        f_new = fq
        Tw = [Tsum] * N_CHILD
        if qmod:
            ll += float((Nq * np.log(fq)).sum())
            Tw = [Tsum, Tsum] + [np.einsum("xbs,b->xs", Tq[c], fq[c])[None] for c in range(2)]
            D = np.stack([den, den] + [np.einsum("pmb,b->pm", Iq[c], fq[c]) for c in range(2)])
            comp = float(sum((base[c] * Tw[c][0]).sum() for c in range(N_CHILD)) + (alpha * D).sum())
            ll -= comp
            a_new = np.where(D > 0, num / np.where(D > 0, D, 1), 0.0)
            r_new = rho
        elif not modulate:
            comp = float((base[None, :, :, :] * T[:, None, :, :]).sum() + (alpha * den[None, :, :]).sum())
            ll -= comp
            a_new = np.where(den[None, :, :] > 0, num / np.where(den[None, :, :] > 0, den[None, :, :], 1), 0.0)
            r_new = rho
        else:
            # denominators per child: Σ_x ρ_c(x) I_pm(x)
            D = np.einsum("cx,pmx->cpm", rho, I)
            comp = float((base[None, :, :, :] * T[:, None, :, :]).sum() + (alpha * D).sum())
            ll -= comp
            a_new = np.where(D > 0, num / np.where(D > 0, D, 1), 0.0)
            K = np.einsum("cpm,pmx->cx", a_new, I)  # excitation exposure by cell at the new α
            r_new = (exc + rho_prior * rho) / (K + rho_prior)
            for c in range(N_CHILD):
                w = K[c].sum()
                if w > 0:
                    r_new[c] *= w / (r_new[c] * K[c]).sum()
        # baseline: occupation-time IPF on the baseline responsibilities (pooled over days)
        mu_new, s_new = mu.copy(), season.copy()
        for c in range(N_CHILD):
            Nd = np.zeros((1, ncell, m1.N_SEASON))
            Nd[0] = pi0[c]
            r = m1.ipf(Nd, Tw[c], lab[c])
            mu_new[c], s_new[c] = r["mu"], r["season"]
        if qmod:
            f_new = np.ones_like(fq)
            for c in range(2):
                lam = (np.einsum("xs,xbs->b", mu_new[2 + c][:, None] * s_new[2 + c][None, :], Tq[c])
                       + np.einsum("pm,pmb->b", a_new[2 + c], Iq[c]))[:-1]
                f = (Nq[c, :-1] + mq_prior) / (lam + mq_prior)
                f_new[c, :-1] = f * lam.sum() / (f * lam).sum()
        return ll, (mu_new, s_new, a_new, r_new, f_new)

    def report(k, ll, a):
        if verbose and k % int(verbose) == 0:  # verbose = True, or report every `verbose` E-steps
            print(f"  EM {k}: loglik {ll:.1f}  branching {branching(a).max():.3f}", flush=True)

    hist = []
    if accel is None:
        prev = -np.inf
        for it in range(iters):
            ll, nxt = step(mu, season, alpha, rho, fq)
            hist.append(ll)
            report(it, ll, alpha)
            if abs(ll - prev) <= tol * max(1.0, abs(ll)):
                break
            prev = ll
            mu, season, alpha, rho, fq = nxt
        return {"mu": mu, "season": season, "alpha": alpha, "loglik": hist, "iterations": it + 1,
                **({"rho": rho} if modulate else {}), **({"fq": fq} if qmod else {})}
    if accel != "squarem":
        raise ValueError(accel)
    flat = lambda th: np.concatenate([x.ravel() for x in th])  # noqa: E731
    shapes = [mu.shape, season.shape, alpha.shape, rho.shape, fq.shape]

    def unflat(x):
        out, k = [], 0
        for sh in shapes:
            n = int(np.prod(sh))
            out.append(x[k:k + n].reshape(sh))
            k += n
        return tuple(out)

    th0 = (mu, season, alpha, rho, fq)
    n_e, prev, step_max, accepted = 0, -np.inf, 1.0, 0
    while n_e < iters:
        ll0, th1 = step(*th0)
        n_e += 1
        hist.append(ll0)
        report(n_e, ll0, th0[2])
        if abs(ll0 - prev) <= tol * max(1.0, abs(ll0)):
            break
        prev = ll0
        ll1, th2 = step(*th1)
        n_e += 1
        y0, y1, y2 = flat(th0), flat(th1), flat(th2)
        pos = (y0 > 0) & (y1 > 0) & (y2 > 0)
        x0, x1, x2 = np.log(y0[pos]), np.log(y1[pos]), np.log(y2[pos])
        r, v = x1 - x0, x2 - 2 * x1 + x0
        nr, nv = np.linalg.norm(r), np.linalg.norm(v)
        a_raw = -nr / nv if nv > 0 else -1.0
        a = min(max(a_raw, -step_max), -1.0)
        if a == -1.0:  # no extrapolation this cycle (plain EM); the bound grows when it was the binding constraint
            th0 = th2
            if a_raw < -step_max:
                step_max *= 4.0
            continue
        yp = y2.copy()
        yp[pos] = np.exp(x0 - 2 * a * r + a * a * v)
        llp, thn = step(*unflat(yp))
        n_e += 1
        if llp >= ll1:
            th0 = thn
            accepted += 1
            if a == -step_max:
                step_max *= 4.0
        else:
            th0 = th2
            step_max = max(1.0, step_max / 4.0)
    mu, season, alpha, rho, fq = th0
    return {"mu": mu, "season": season, "alpha": alpha, "loglik": hist, "iterations": n_e, "accel": accel,
            "accepted": accepted, **({"rho": rho} if modulate else {}), **({"fq": fq} if qmod else {})}


def arrival_ll(ev: dict, T: np.ndarray, params: dict) -> dict:
    """Held-out log-likelihood of one day's child arrivals (times, by child type) under a parameter object, with its
    excitation if it has one (M3) and without (M1/M2), and the number of child events."""
    mu = np.array([params["add_rate"][0], params["add_rate"][1], params["mkt_rate"][0], params["mkt_rate"][1]])
    season = np.array([params["season"]["add"][0], params["season"]["add"][1], params["season"]["mkt"][0], params["season"]["mkt"][1]])
    base = mu[:, :, None] * season[:, None, :]
    h = params.get("hawkes")
    alpha = np.asarray(h["alpha"]) if h else np.zeros((N_CHILD, N_PARENT, len(DECAYS)))
    mq = params.get("mkt_queue")
    if mq is not None:  # M6
        if tuple(mq["edges"]) != MQ_EDGES:
            raise ValueError("arrival_ll: mkt_queue edges differ from MQ_EDGES")
        fq = np.c_[np.asarray(mq["mult"], dtype=float), np.ones(2)]
        _, _, den, ll = _estep_day(ev, base, alpha)
        Iq = day_mq_kernel(ev)
        ll += float((ev["Nq"] * np.log(fq)).sum())
        comp = float(sum((base[c] * T).sum() + (alpha[c] * den).sum() for c in range(2))
                     + sum((base[2 + c] * np.einsum("xbs,b->xs", ev["Tq"][c], fq[c])).sum()
                           + (alpha[2 + c] * np.einsum("pmb,b->pm", Iq[c], fq[c])).sum() for c in range(2)))
        return {"ll": ll - comp, "n": int((ev["ctype"] >= 0).sum())}
    if h and h.get("rho") is not None:  # M5
        rho = np.asarray(h["rho"], dtype=float)
        out = _estep_day(ev, base, alpha, rho)
        ll, I = out[3], out[5]
        comp = float((base * T[None, :, :]).sum() + (alpha * np.einsum("cx,pmx->cpm", rho, I)).sum())
        return {"ll": ll - comp, "n": int((ev["ctype"] >= 0).sum())}
    _, _, den, ll = _estep_day(ev, base, alpha)
    comp = float((base * T[None, :, :]).sum() + (alpha * den[None, :, :]).sum())
    return {"ll": ll - comp, "n": int((ev["ctype"] >= 0).sum())}


def branching(alpha: np.ndarray) -> np.ndarray:
    """Expected children per parent, by parent type: Σ over child types and decays."""
    return alpha.sum(axis=(0, 2))


def spectral_radius(alpha: np.ndarray) -> float:
    """ρ of the child-to-child branching matrix (cancels are not children, so they do not feed back directly)."""
    G = np.zeros((N_CHILD, N_CHILD))
    for p in range(N_PARENT):
        c = CHILD_OF_PARENT[p]
        if c >= 0:
            G[:, c] += alpha[:, p, :].sum(axis=1)
    return float(np.max(np.abs(np.linalg.eigvals(G))))


def add_to_params(params: dict, fit: dict) -> dict:
    """An M3 parameter object: the M2 object with the refitted baseline and the excitation."""
    out = dict(params)
    out["add_rate"] = [fit["mu"][0].tolist(), fit["mu"][1].tolist()]
    out["mkt_rate"] = [fit["mu"][2].tolist(), fit["mu"][3].tolist()]
    season = dict(params["season"])
    season["add"] = [fit["season"][0].tolist(), fit["season"][1].tolist()]
    season["mkt"] = [fit["season"][2].tolist(), fit["season"][3].tolist()]
    out["season"] = season
    out["hawkes"] = {"decays": DECAYS.tolist(), "alpha": fit["alpha"].tolist()}
    if fit.get("rho") is not None:
        out["hawkes"]["rho"] = fit["rho"].tolist()
    if fit.get("fq") is not None:
        out["mkt_queue"] = {"edges": list(MQ_EDGES), "mult": fit["fq"][:, :-1].tolist()}
    prov = dict(params.get("provenance", {}))
    prov["model"] = "m3"
    prov["hawkes"] = {"iterations": fit["iterations"], "loglik": fit["loglik"][-1], "spectral_radius": spectral_radius(fit["alpha"]),
                      "children_per_parent": branching(fit["alpha"]).tolist()}
    out["provenance"] = prov
    return out
