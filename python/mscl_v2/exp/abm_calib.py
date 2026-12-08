"""Joint calibration of the agent layers L-B (metaorders) and L-C (market makers) with the scale of the statistical
background L-A, by simulated moments (`background_agents.md` §2, `agent_based_layer.md` §4,
`calibration_methodology.md` §4).

Per stock and era, two folds: the era's days alternate between a calibration half and a test half, then swap, so every
day is evaluated once out of sample. On each calibration half, CMA-ES [hansen2016cma] minimises

    J(θ) = Σ_k w_k (m̄_k(θ) − m̄_k^real)²,   w_k = 1 / max(var_k^real, floor)

over θ = (log scale_add, log scale_mkt, log γ_MM, log κ_MM, log rate_LB, log size_LB, log participation_LB), where
m̄ are the means over the calibration days of 13 moments (`moments`): log event rates (ADD, CANCEL, MKT × side), log
median L1 size (bid, ask), mean spread, sign autocorrelation C(1) and C(10), log mid-change rate, log 1-minute realised
variance; var^real their variance across the calibration days. Every candidate is simulated on every calibration day
from the real 09:45 book with the day's leave-one-day-out M3qdr fit, the same seeds for all candidates (common random
numbers). Fixed: two market makers (colo_fast, 100-share lots, inventory limit 10 lots, withdrawal at 15 lots or
6 ticks/√s), four executors (colo_typical, Pareto tail α = 1 + γ̂ with γ̂ the sign-ACF exponent of the calibration
days, clipped to [1.3, 2.0], half of the children passive).

Experiment 12 (`background_agents.md` §4): three configurations, each calibrated on its own, so that a layer is
credited only with what the simpler configuration cannot reach by recalibration:
  la    L-A only, its scale free (2 parameters);
  lab   L-A + L-B (metaorders; 5 parameters);
  labc  L-A + L-B + L-C (market makers; 7 parameters).
Experiment 12b: labcd, as labc with the market makers anchored to the data (7 parameters): σ, A and κ of the GLFT quotes,
the adverse-selection premium ξ and the withdrawal threshold are estimated on the calibration days (`glft_anchors`); free
are the risk aversion γ and the share of ξ priced into the quotes (makers earn rebates and recover part of the impact
through queue position, so the share is not 1 a priori).
In labc σ = 0.4 ticks/√s and A = 1/s are fixed for every stock and κ is free, so the quotes of a wide-spread stock
(NVDA 2019: 6–10 ticks) cannot be both wide and consistent with its volatility.
`evaluate` simulates the test days (two seeds) of a fold with the calibrated configuration, and `m3qdr` (the unscaled
background), and stores the statistics like the screen (`m1_screen.sim_stats_path`, models abm_la, abm_lab,
abm_labc, abm_m3qdr), with the trade-sign metric M-TM-02.

    python -m mscl_v2.exp.abm_calib calibrate SYM ERA FOLD CONFIG [--jobs N] [--pop 10] [--gens 20]
    python -m mscl_v2.exp.abm_calib evaluate SYM ERA FOLD CONFIG [--jobs N]
    python -m mscl_v2.exp.abm_calib real-stats SYM

Experiment 13 (Stage 7 increment 4): Experiment 12 rerun on the improved background, selected by the environment:
ABM_MODEL (the background's params model, default m3qdr; m3qdrx = capped cancellation prior with a₀ per stock-era and
the trade-gap refill on one-tick stocks of era A) and ABM_BOUNDS=wide (bounds widened where the Experiment 12 fits sat
at them: background add scale down to 0.1, market-order scale 0.15–2.5, executor participation up to 0.6, rate up to
1/20 s, minimum size up to 200,000, κ down to 0.05). Outputs of a non-default model or bounds go to their own
directories and screen models (suffix `_<model>[_wide]`), so Experiment 12 stays as it is.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from ..bench import metrics as M
from ..bench.tables import ADD, CANCEL, MKT, TICK, load_unit
from .common import DATA, ERAS, HALF_DAYS, ROOT, real_stem
from .m1_screen import params_path

MOMENTS = ["log rate ADD bid", "log rate ADD ask", "log rate CANCEL bid", "log rate CANCEL ask", "log rate MKT buy",
           "log rate MKT sell", "log median L1 bid", "log median L1 ask", "mean spread (ticks)", "sign C(1)", "sign C(10)",
           "log mid changes per min", "log 1-min realised variance"]
NAMES = ["scale_add", "scale_mkt", "mm_gamma", "mm_kappa", "lb_rate", "lb_size_min", "lb_participation", "mm_adverse_share"]
X0 = np.log([0.9, 0.9, 0.1, 5.0, 1 / 900, 2000.0, 0.05, 0.5])
LO = np.log([0.3, 0.3, 0.005, 0.2, 1 / 20000, 300.0, 0.005, 0.05])
HI = np.log([1.5, 1.5, 5.0, 50.0, 1 / 60, 50000.0, 0.3, 1.0])
BOUNDS = os.environ.get("ABM_BOUNDS", "default")
if BOUNDS == "wide":
    LO = np.log([0.1, 0.15, 0.005, 0.05, 1 / 20000, 300.0, 0.005, 0.05])
    HI = np.log([1.5, 2.5, 5.0, 50.0, 1 / 20, 200000.0, 0.6, 1.0])
SEED = 4100
MODEL = os.environ.get("ABM_MODEL", "m3qdr")


def _tag() -> str:
    """Suffix of the outputs of a non-default background model or bounds (Experiment 13)."""
    return ("" if MODEL == "m3qdr" else f"_{MODEL}") + ("" if BOUNDS == "default" else f"_{BOUNDS}")
CONFIGS = {"la": [0, 1], "lab": [0, 1, 4, 5, 6], "labc": [0, 1, 2, 3, 4, 5, 6], "labcd": [0, 1, 2, 4, 5, 6, 7], "m3qdr": []}
DEPTH_MIN = 20  # market orders reaching a depth for it to enter the fit of λ(δ)
ADVERSE_S = 5.0  # seconds after a market order at which its adverse selection is measured (about a quote's life)


def folds(era: str) -> tuple[list[str], list[str]]:
    days = [d for d in ERAS[era] if d not in HALF_DAYS]
    return days[0::2], days[1::2]


def out_dir(sym: str, era: str, fold: int, config: str) -> Path:
    return DATA / "flow" / "abm" / f"{sym}_{era}_{fold}_{config}{_tag()}"


def moments(stem) -> np.ndarray:
    u = load_unit(stem, parts=("flow", "grid"))
    f, g = u.flow, u.grid
    w = (f["ts"] >= u.t0) & (f["ts"] < u.t1)
    secs = (u.t1 - u.t0) / 1e9
    kind, side = f["kind"][w], f["side"][w]
    r = [np.log((np.sum((kind == k) & (side == s)) + 1) / secs) for k in (ADD, CANCEL, MKT) for s in (1, -1)]
    gw = (g["ts"] >= u.t0) & (g["ts"] < u.t1)
    bid, ask = g["bid"][gw].astype(float), g["ask"][gw].astype(float)
    two = np.isfinite(bid) & np.isfinite(ask)
    l1 = [np.log1p(np.median(g["vb0"][gw][two])), np.log1p(np.median(g["va0"][gw][two]))]
    spread = [float(np.mean((ask[two] - bid[two]) / TICK))]
    c = M.sign_acf(side[(kind == MKT) & (side != 0)].astype(float))
    sg = [c[list(M.SIGN_LAGS).index(1)], c[list(M.SIGN_LAGS).index(10)]]
    mid = (bid + ask) / 2
    mid = mid[two]
    changes = np.log((np.sum(np.diff(mid) != 0) + 1) / (secs / 60))
    m1 = mid[:: 600]  # 100-ms grid → 1-minute samples
    lr = np.diff(np.log(m1))
    rv = np.log(np.sum(lr * lr) + 1e-12)
    return np.array(r + l1 + spread + sg + [changes, rv], dtype=float)


def real_moments(sym: str, days: list[str]) -> np.ndarray:
    return np.stack([moments(real_stem(sym, d)) for d in days])


def sign_gamma(sym: str, days: list[str]) -> float:
    """Exponent of C(ℓ) ~ ℓ^(−γ) fitted on lags 2 … 100 of the pooled sign ACF of the days (positive lags only)."""
    cs = []
    for d in days:
        u = load_unit(real_stem(sym, d), parts=("flow",))
        f = u.flow
        w = (f["ts"] >= u.t0) & (f["ts"] < u.t1) & (f["kind"] == MKT) & (f["side"] != 0)
        cs.append(M.sign_acf(f["side"][w].astype(float)))
    c = np.nanmean(cs, axis=0)
    ok = (M.SIGN_LAGS >= 2) & (M.SIGN_LAGS <= 100) & (c > 0)
    return float(-np.polyfit(np.log(M.SIGN_LAGS[ok]), np.log(c[ok]), 1)[0]) if ok.sum() >= 3 else 0.5


def glft_anchors(sym: str, days: list[str]) -> dict:
    """Data anchors of the market makers in labcd, pooled over the days [avellaneda2008high; gueant2013dealing]:
    * sigma: volatility of the mid, ticks/√s, from its 1-minute increments;
    * a, kappa: the fill intensity λ(δ) = A e^(−κδ) of a quote δ ticks from the mid, estimated by the rate per side of
      market orders executing at least δ ticks from the mid before them (a quote at δ would have been reached first),
      least squares of log λ on δ = 0.5, 1, 1.5, … ticks while at least DEPTH_MIN orders reach δ;
    * withdraw_vol: 99th percentile of the realised volatility of the mid over 10-s windows (100-ms grid, ticks/√s),
      the scale on which the market maker measures it;
    * adverse: the adverse-selection premium ξ, mean move of the mid (ticks) in the direction of a market order
      ADVERSE_S seconds after it [glosten1985bid; cartea2015algorithmic]. Plain GLFT quotes cannot be wider than 1/κ
      however small γ, narrower than the half-spread of a wide-spread stock (NVDA 2019: about 1.5 against 3 ticks)."""
    deps, secs, inc2, wv, adv = [], 0.0, 0.0, [], []
    for d in days:
        u = load_unit(real_stem(sym, d), parts=("flow", "grid"))
        f, g = u.flow, u.grid
        w = (f["ts"] >= u.t0) & (f["ts"] < u.t1) & (f["kind"] == MKT) & (f["side"] != 0)
        mid = (f["bid"][w] + f["ask"][w]) / 2
        dep = np.where(f["side"][w] > 0, f["price"][w] - mid, mid - f["price"][w]) / TICK
        deps.append(dep[np.isfinite(dep)])
        secs += u.secs
        gt, gm = g["ts"], np.where((g["bid"] > 0) & (g["ask"] > 0), (g["bid"] + g["ask"]) / 2.0, np.nan)
        j = np.searchsorted(gt, f["ts"][w] + int(ADVERSE_S * 1e9))
        ok = j < len(gt)
        mv = np.where(f["side"][w][ok] > 0, gm[j[ok]] - mid[ok], mid[ok] - gm[j[ok]]) / TICK
        adv.append(mv[np.isfinite(mv)])
        gw = (g["ts"] >= u.t0) & (g["ts"] < u.t1)
        b, a_ = g["bid"][gw].astype(float), g["ask"][gw].astype(float)
        m = np.where((b > 0) & (a_ > 0), (b + a_) / 2, np.nan)
        m = m[np.isfinite(m)] / TICK
        inc2 += float(np.sum(np.diff(m[::600]) ** 2))
        dm2 = np.diff(m) ** 2
        n = len(dm2) // 100
        wv.append(np.sqrt(dm2[: n * 100].reshape(n, 100).sum(axis=1) / 10.0))
    dep = np.concatenate(deps)
    grid = np.arange(0.5, 50.0, 0.5)
    cnt = np.array([(dep >= x - 1e-9).sum() for x in grid])
    ok = cnt >= DEPTH_MIN
    lam = cnt[ok] / (2 * secs)
    slope, icpt = np.polyfit(grid[ok], np.log(lam), 1, w=np.sqrt(cnt[ok]))
    return {"sigma": float(np.sqrt(inc2 / secs)), "a": float(np.exp(icpt)), "kappa": float(max(-slope, 0.05)),
            "withdraw_vol": float(np.quantile(np.concatenate(wv), 0.99)), "adverse": float(max(np.mean(np.concatenate(adv)), 0.0)),
            "depth_grid": grid[ok].tolist(),
            "depth_rate": lam.tolist(), "days": days}


def _clip(x: np.ndarray) -> np.ndarray:
    """Clip to the bounds; a 7-vector of the first calibrations (before mm_adverse_share) gets the default 8th."""
    x = np.asarray(x, float)
    if len(x) < len(X0):
        x = np.concatenate([x, X0[len(x):]])
    return np.clip(x, LO, HI)


def agents_config(x: np.ndarray, tail: float, config: str = "labc", anchors: dict | None = None) -> dict:
    v = np.exp(_clip(x))
    cfg = {
        "market_makers": [{"count": 2, "latency": "colo_fast", "params": {
            "gamma": v[2], "kappa": v[3], "a": 1.0, "sigma": 0.4, "lot": 100, "q_max": 10, "requote_ticks": 1.0,
            "min_life_s": 0.05, "max_life_s": 5.0, "withdraw_q": 15, "withdraw_vol": 6.0, "vol_window_s": 10.0,
            "recover_s": 30.0, "tick": int(TICK)}}],
        "executors": [{"count": 4, "latency": "colo_typical", "params": {
            "rate": v[4], "size_min": v[5], "tail": tail, "size_cap": 500000.0, "participation": v[6],
            "participation_sd": 0.5, "check_s": 5.0, "child_min": 100, "passive_prob": 0.5, "passive_s": 10.0,
            "after_s": [60.0, 300.0]}}],
    }
    if config in ("la", "m3qdr"):
        return {}
    if config == "lab":
        cfg["market_makers"] = []
    if config == "labcd":
        cfg["market_makers"][0]["params"].update({k: anchors[k] for k in ("sigma", "a", "kappa", "withdraw_vol")})
        cfg["market_makers"][0]["params"]["adverse"] = anchors["adverse"] * v[7]
    return cfg


def _flow_sim() -> str:
    return os.environ.get("FLOWSIM") or str(ROOT / "target/release/flow-sim")


def full_x(free: np.ndarray, config: str) -> np.ndarray:
    """The 7-vector of (log) parameters from the free ones of a configuration (the others at X0)."""
    x = X0.copy()
    x[CONFIGS[config]] = free
    return x


def run_day(sym: str, day: str, x: np.ndarray, tail: float, seed: int, config: str, stem: Path,
            anchors: dict | None = None) -> None:
    v = np.exp(_clip(x))
    p = json.loads(params_path(MODEL, sym, day).read_text())
    if config != "m3qdr":
        p["scale"] = [float(v[0]), float(v[1])]
    pp, ap = Path(f"{stem}.params.json"), Path(f"{stem}.agents.json")
    pp.write_text(json.dumps(p))
    cmd = [_flow_sim(), str(DATA / "nasdaq/itch" / day), sym, "--model", MODEL[:2], "--params", str(pp), "--from", "09:45",
           "--to", "15:45", "--seed", str(seed), "--out", str(stem)]
    a = agents_config(x, tail, config, anchors)
    if a:
        ap.write_text(json.dumps(a))
        cmd[-2:-2] = ["--agents", str(ap)]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)


def simulate(sym: str, day: str, x: np.ndarray, tail: float, seed: int, work: Path, config: str = "labc",
             anchors: dict | None = None) -> np.ndarray:
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        stem = Path(tmp) / "run"
        run_day(sym, day, x, tail, seed, config, stem, anchors)
        return moments(stem)


class CMA:
    """Minimal (μ/μ_w, λ)-CMA-ES with rank-one and rank-μ updates and step-size adaptation [hansen2016cma]."""

    def __init__(self, x0: np.ndarray, sigma: float, lam: int, seed: int):
        n = len(x0)
        self.n, self.m, self.sigma, self.lam = n, x0.astype(float), sigma, lam
        self.mu = lam // 2
        w = np.log(self.mu + 0.5) - np.log(np.arange(1, self.mu + 1))
        self.w = w / w.sum()
        self.mueff = 1 / np.sum(self.w ** 2)
        self.cc = (4 + self.mueff / n) / (n + 4 + 2 * self.mueff / n)
        self.cs = (self.mueff + 2) / (n + self.mueff + 5)
        self.c1 = 2 / ((n + 1.3) ** 2 + self.mueff)
        self.cmu = min(1 - self.c1, 2 * (self.mueff - 2 + 1 / self.mueff) / ((n + 2) ** 2 + self.mueff))
        self.damps = 1 + 2 * max(0, np.sqrt((self.mueff - 1) / (n + 1)) - 1) + self.cs
        self.pc, self.ps, self.C = np.zeros(n), np.zeros(n), np.eye(n)
        self.chin = np.sqrt(n) * (1 - 1 / (4 * n) + 1 / (21 * n * n))
        self.rng = np.random.default_rng(seed)
        self.gen = 0

    def ask(self) -> np.ndarray:
        self.D2, self.B = np.linalg.eigh(self.C)
        self.D = np.sqrt(np.maximum(self.D2, 1e-20))
        self.z = self.rng.standard_normal((self.lam, self.n))
        self.y = self.z @ (self.B * self.D).T
        return self.m + self.sigma * self.y

    def tell(self, f: np.ndarray) -> None:
        idx = np.argsort(f)[: self.mu]
        yw = self.w @ self.y[idx]
        self.m = self.m + self.sigma * yw
        cinv = self.B @ np.diag(1 / self.D) @ self.B.T
        self.ps = (1 - self.cs) * self.ps + np.sqrt(self.cs * (2 - self.cs) * self.mueff) * (cinv @ yw)
        self.gen += 1
        hs = np.linalg.norm(self.ps) / np.sqrt(1 - (1 - self.cs) ** (2 * self.gen)) < (1.4 + 2 / (self.n + 1)) * self.chin
        self.pc = (1 - self.cc) * self.pc + hs * np.sqrt(self.cc * (2 - self.cc) * self.mueff) * yw
        rank_mu = (self.y[idx].T * self.w) @ self.y[idx]
        self.C = (1 - self.c1 - self.cmu) * self.C + self.c1 * (np.outer(self.pc, self.pc) + (not hs) * self.cc * (2 - self.cc) * self.C) + self.cmu * rank_mu
        self.sigma *= np.exp((self.cs / self.damps) * (np.linalg.norm(self.ps) / self.chin - 1))


def calibrate(sym: str, era: str, fold: int, config: str, jobs: int, pop: int, gens: int, max_days: int = 0) -> None:
    cal, test = folds(era)
    if fold == 1:
        cal, test = test, cal
    if max_days:
        cal = cal[:max_days]
    od = out_dir(sym, era, fold, config)
    od.mkdir(parents=True, exist_ok=True)
    real = real_moments(sym, cal)
    target = real.mean(axis=0)
    w = 1 / np.maximum(real.var(axis=0, ddof=1), 1e-3)
    tail = float(np.clip(1 + sign_gamma(sym, cal), 1.3, 2.0))
    anchors = glft_anchors(sym, cal) if config == "labcd" else None
    if anchors:
        print(f"{sym} {era} fold {fold} anchors: sigma {anchors['sigma']:.3f} ticks/√s, A {anchors['a']:.3f}/s, "
              f"kappa {anchors['kappa']:.3f}/tick, withdraw at {anchors['withdraw_vol']:.2f} ticks/√s", flush=True)
    free = CONFIGS[config]
    es = CMA(X0[free], 0.5, pop, seed=SEED + fold)
    hist, best = [], (np.inf, None, None)
    with ThreadPoolExecutor(jobs) as ex:
        for g in range(gens):
            xs = np.clip(es.ask(), LO[free], HI[free])
            futs = {(i, d): ex.submit(simulate, sym, d, full_x(xs[i], config), tail, SEED + k, od, config, anchors)
                    for i in range(pop) for k, d in enumerate(cal)}
            sims = {key: f.result() for key, f in futs.items()}
            fs = []
            for i in range(pop):
                mbar = np.mean([sims[(i, d)] for d in cal], axis=0)
                fs.append(float(np.sum(w * (mbar - target) ** 2)))
                if fs[-1] < best[0]:
                    best = (fs[-1], xs[i].tolist(), mbar.tolist())
            es.tell(np.array(fs))
            hist.append({"gen": g, "best": float(min(fs)), "median": float(np.median(fs)), "sigma": float(es.sigma)})
            print(f"{sym} {era} fold {fold} {config} gen {g}: best {min(fs):.2f} median {np.median(fs):.2f} sigma {es.sigma:.3f}", flush=True)
    xb = full_x(np.array(best[1]), config)
    res = {"symbol": sym, "era": era, "fold": fold, "config": config, "calibration_days": cal, "test_days": test,
           "tail": tail, "objective": best[0], "free": [NAMES[i] for i in free],
           "theta": dict(zip(NAMES, np.exp(xb).tolist())), "x": xb.tolist(), "moments": MOMENTS, "target": target.tolist(),
           "weights": w.tolist(), "fit": best[2], "history": hist, "agents": agents_config(xb, tail, config, anchors),
           "anchors": anchors, "model": MODEL, "bounds": BOUNDS}
    (od / "calibration.json").write_text(json.dumps(res, indent=1) + "\n")
    print("saved", od / "calibration.json", flush=True)


def evaluate(sym: str, era: str, fold: int, config: str, jobs: int) -> None:
    """Simulate the fold's test days (two seeds) with the calibrated configuration and store screen statistics."""
    from .common import save_pickle
    from .m0_screen import SEEDS, edges_path
    from .m1_screen import sim_stats_path
    cal, test = folds(era)
    if fold == 1:
        cal, test = test, cal
    if config == "m3qdr":
        x, tail, anchors = X0, 1.5, None
    else:
        c = json.loads((out_dir(sym, era, fold, config) / "calibration.json").read_text())
        x, tail, anchors = np.array(c["x"]), c["tail"], c.get("anchors")
    e = json.loads(edges_path(sym, era).read_text())
    work = out_dir(sym, era, fold, config) / "eval"
    work.mkdir(parents=True, exist_ok=True)

    def one(d: str, seed: int) -> None:
        stem = work / f"{d}_s{seed}"
        run_day(sym, d, x, tail, seed, config, stem, anchors)
        u = load_unit(stem)
        F = M.unit_stats(u, e)
        F["summary"] = {k: u.summary.get(k) for k in ("model_stats", "counts", "seconds", "clean", "agents")}
        F["moments"] = moments(stem)
        save_pickle(F, sim_stats_path(f"abm_{config}{_tag()}", sym, d, seed))
        for part in ("flow", "orders", "grid"):
            Path(f"{stem}.{part}.arrow").unlink(missing_ok=True)

    with ThreadPoolExecutor(jobs) as ex:
        for f in [ex.submit(one, d, s) for d in test for s in SEEDS]:
            f.result()
    print(sym, era, fold, config, "evaluated on", test, flush=True)


def real_stats(sym: str) -> None:
    """Real statistics with all metrics (M-TM-02 included) for the screen's real-to-real bands."""
    from .common import save_pickle
    from .m0_screen import edges_path
    from .m1_screen import real_stats_path
    for era, days in ERAS.items():
        e = json.loads(edges_path(sym, era).read_text())
        for d in days:
            if d in HALF_DAYS:
                continue
            save_pickle(M.unit_stats(load_unit(real_stem(sym, d)), e), real_stats_path(sym, d))
    print(sym, "real statistics done", flush=True)


def impact(configs: list[str], syms: list[str], out: str) -> None:
    """M-LQ-07 on the logged metaorders of the evaluation runs: per completed metaorder the signed impact
    I = ε (mid_end − mid_start) / mid_start, normalised by the day's volatility σ_day (√ of the 1-minute realised variance
    of the run), against φ = Q / V_day (V_day from the volume rate while the metaorder ran, over the 6-hour window); fit I/σ_day = Y φ^δ by least squares in logs over
    metaorders with I > 0 (and report the share with I ≤ 0), with the decay ratio I(end + 300 s) / I(end).
    Literature ranges (benchmark_metrics.md M-LQ-07): δ 0.4–0.7, Y of order 1, decay to ½–⅔."""
    import pickle
    from .m1_screen import sim_stats_path
    res = {}
    for cfg in configs:
        rows = []
        for sym in syms:
            for f in sorted((DATA / "flow" / "stats" / f"sim2_abm_{cfg}" / sym).glob("*.pkl")):
                F = pickle.loads(f.read_bytes())
                ag = (F.get("summary") or {}).get("agents") or {}
                mo = F.get("moments")
                if mo is None:
                    continue
                sig = float(np.exp(mo[MOMENTS.index("log 1-min realised variance")] / 2))
                for m in ag.get("metaorders", []):
                    if not m.get("end") or not m.get("mid_end"):
                        continue
                    eps = 1.0 if m["buy"] else -1.0
                    i_end = eps * (m["mid_end"] - m["mid_start"]) / m["mid_start"]
                    after = m.get("mid_after") or []
                    i_after = eps * (after[-1] - m["mid_start"]) / m["mid_start"] if after else np.nan
                    dur = (m["end"] - m["start"]) / 1e9
                    rows.append((sym, m["size"], m["executed"], i_end, i_after, sig, m.get("market_volume", 0), dur))
        if not rows:
            continue
        a = np.array([r[1:] for r in rows], dtype=float)
        size, ex, i_end, i_after, sig, mv, dur = a.T
        # φ = Q / V_day, the day's volume estimated from the volume rate while the metaorder ran over the 6-hour window
        vday = np.where(dur > 0, mv / np.maximum(dur, 1.0) * 6 * 3600, np.nan)
        phi = np.where(vday > 0, ex / vday, np.nan)
        y = i_end / np.where(sig > 0, sig, np.nan)
        ok = np.isfinite(phi) & np.isfinite(y) & (y > 0) & (phi > 0)
        fit = np.polyfit(np.log(phi[ok]), np.log(y[ok]), 1) if ok.sum() >= 10 else [np.nan, np.nan]
        dec = i_after / np.where(np.abs(i_end) > 0, i_end, np.nan)
        res[cfg] = {"metaorders": int(len(rows)), "positive_impact_share": float(np.mean(i_end > 0)),
                    "zero_impact_share": float(np.mean(i_end == 0)), "delta": float(fit[0]), "Y": float(np.exp(fit[1])),
                    "median_decay_ratio_300s": float(np.nanmedian(dec[np.isfinite(dec) & (i_end > 0)])) if (i_end > 0).any() else None,
                    "median_impact_bp": float(np.median(i_end) * 1e4)}
        print(cfg, res[cfg], flush=True)
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_text(json.dumps(res, indent=1) + "\n")


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("calibrate")
    a.add_argument("sym")
    a.add_argument("era")
    a.add_argument("fold", type=int)
    a.add_argument("config", choices=sorted(CONFIGS))
    a.add_argument("--jobs", type=int, default=16)
    a.add_argument("--pop", type=int, default=10)
    a.add_argument("--gens", type=int, default=20)
    a.add_argument("--max-days", type=int, default=0, help="smoke runs only: use the first N calibration days")
    a = sub.add_parser("evaluate")
    a.add_argument("sym")
    a.add_argument("era")
    a.add_argument("fold", type=int)
    a.add_argument("config", choices=sorted(CONFIGS))
    a.add_argument("--jobs", type=int, default=8)
    a = sub.add_parser("real-stats")
    a.add_argument("sym")
    a = sub.add_parser("impact")
    a.add_argument("out")
    a.add_argument("--configs", nargs="+", default=["lab", "labc"])
    a.add_argument("--syms", nargs="+", default=["AMD", "MSFT", "INTC", "NVDA"])
    x = ap.parse_args(argv)
    if x.cmd == "calibrate":
        calibrate(x.sym, x.era, x.fold, x.config, x.jobs, x.pop, x.gens, x.max_days)
    elif x.cmd == "evaluate":
        evaluate(x.sym, x.era, x.fold, x.config, x.jobs)
    elif x.cmd == "impact":
        impact(x.configs, x.syms, x.out)
    else:
        real_stats(x.sym)


if __name__ == "__main__":
    sys.exit(main())
