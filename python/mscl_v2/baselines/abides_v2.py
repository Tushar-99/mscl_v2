"""Agent-based market baseline: ABIDES RMSC04 (Byrd, Hybinette, Balch 2020; Amrouni et al. 2021) scored with the same 13
closed-loop moments as every other model (`abm_calib.moments`).

Stand-alone (the ABIDES environment has its own python): reads `real_moments.json` written by `real` mode from the
mscl_v2 environment. `search`: one configuration per task id, id 0 = RMSC04 as published, ids ≥ 1 log-uniform draws of
nine agent parameters; simulated at the stock-era's mean price. `test`: the configuration chosen on the fold's training
days, at each test day's opening price."""
import json, os, sys, tempfile, time
from pathlib import Path
import numpy as np

A = Path("/wd/users/s24124/mscl/ext/mscl_abides/abides")
T0, T1 = 35100.0, 56700.0  # 09:45-15:45
DATE_NS = int(np.datetime64("2021-02-05T00:00:00", "ns").astype(np.int64))


def draw(i: int) -> dict:
    if i == 0:
        return {}
    r = np.random.default_rng(20261220 + i)
    u = lambda a, b: float(np.exp(r.uniform(np.log(a), np.log(b))))
    return {"num_noise_agents": int(u(500, 8000)), "num_value_agents": int(u(20, 400)), "lambda_a": u(1e-12, 3e-9),
            "fund_vol_x": u(0.2, 20), "mm_pov": u(0.005, 0.2), "mm_num_ticks": int(u(3, 30)),
            "mm_wake_s": int(u(2, 60)), "num_momentum_agents": int(u(3, 60)), "mm_backstop_quantity": int(u(1, 20000))}


def moments(b) -> np.ndarray:
    """`abm_calib.moments` on the LOBSTER rows of a replayed ABIDES book (prices 1e-4 $, tick 100)."""
    a = b.arrays()
    t, ty, sz, dr, ob = a["time"], a["type"], a["size"], a["dir"], a["ob"]
    w = (t >= T0) & (t < T1)
    secs = T1 - T0
    ex = w & ((ty == 4) | (ty == 5))
    # an aggressor = the executions of one instant against one side; a hit bid is a sell
    key = np.stack([np.round(t[ex] * 1e9).astype(np.int64), -dr[ex]], 1)
    first = np.r_[True, np.any(key[1:] != key[:-1], axis=1)] if len(key) else np.zeros(0, bool)
    ms = key[first, 1].astype(float) if len(key) else np.zeros(0)
    n = [np.sum(w & (ty == 1) & (dr == s)) for s in (1, -1)] + [np.sum(w & ((ty == 2) | (ty == 3)) & (dr == s)) for s in (1, -1)]
    n += [np.sum(ms == 1), np.sum(ms == -1)]
    r = [np.log((x + 1) / secs) for x in n]
    g = np.arange(T0, T1, 0.1)
    i = np.searchsorted(t, g, side="right") - 1
    q = ob[np.maximum(i, 0)].astype(float)  # ask, ask size, bid, bid size
    two = (i >= 0) & (q[:, 0] < 9999999999) & (q[:, 2] > 0)
    q = q[two]
    mid = (q[:, 0] + q[:, 2]) / 2
    l1 = [np.log1p(np.median(q[:, 3])), np.log1p(np.median(q[:, 1]))]
    s = ms - ms.mean() if len(ms) else ms
    c = [float((s[k:] * s[:-k]).mean() / (s * s).mean()) if len(s) > k + 1 and s.any() else 0.0 for k in (1, 10)]
    m1 = mid[::600]
    lr = np.diff(np.log(m1))
    return np.array(r + l1 + [float(np.mean((q[:, 0] - q[:, 2]) / 100.0))] + c
                    + [np.log((np.sum(np.diff(mid) != 0) + 1) / (secs / 60)), np.log(np.sum(lr * lr) + 1e-12)], float), int(len(t))


def run(price_cents: int, cfg: dict, seed: int):
    sys.path.insert(0, str(A))
    import run_abides as R
    cfg = dict(cfg)
    ratio = price_cents / 100_000.0
    fx = cfg.pop("fund_vol_x", 1.0)
    if "mm_wake_s" in cfg:
        cfg["mm_wake_up_freq"] = f"{cfg.pop('mm_wake_s')}S"
    c = R.rmsc04.build_config(seed=seed, date=R.DATE, end_time="15:46:00", stdout_log_level="WARNING", log_orders=False,
                              exchange_log_orders=True, book_logging=False, r_bar=int(price_cents), fund_vol=5e-5 * ratio * fx,
                              megashock_mean=1000 * ratio, megashock_var=50_000 * ratio ** 2, **cfg)
    t = time.time()
    # ABIDES names its log directory after the current second: two runs that end in the same second crashed. Own directory per run.
    with tempfile.TemporaryDirectory() as tmp:
        back = os.getcwd(); os.chdir(tmp)
        try:
            end = R.abides.run(c)
        finally:
            os.chdir(back)
    m, n = moments(R.replay(end["agents"][0].order_books["ABM"].history))
    return m, n, time.time() - t


if __name__ == "__main__":
    mode = sys.argv[1]
    out = Path(os.environ["ABOUT"])
    real = json.loads((out / "real_moments.json").read_text()) if mode != "real" else None
    if mode == "real":  # mscl_v2 environment
        sys.path.insert(0, "python")
        from mscl_v2.bench.tables import load_unit
        from mscl_v2.exp import confirm as C
        from mscl_v2.exp.common import real_stem
        from mscl_v2.exp.m1_screen import days_with_tables
        R = {}
        for s in sys.argv[2].split(","):
            for e in ("A", "C"):
                for d in days_with_tables(s, e):
                    g = load_unit(real_stem(s, d), parts=("grid",)).grid
                    ok = np.isfinite(g["bid"].astype(float)) & np.isfinite(g["ask"].astype(float))
                    R[f"{s}/{e}/{d}"] = {"m": C.real_mom(s, d).tolist(), "price_cents": int((g["bid"][ok][0] + g["ask"][ok][0]) / 200)}
        out.mkdir(parents=True, exist_ok=True)
        (out / "real_moments.json").write_text(json.dumps(R))
        print(len(R))
    elif mode == "search":
        u, i = sys.argv[2], int(sys.argv[3])
        f = out / "search2" / u.replace("/", "_") / f"{i}.json"
        if not f.exists():
            P = int(np.mean([v["price_cents"] for k, v in real.items() if k.startswith(u + "/")]))
            m, n, s = run(P, draw(i), 1000 + i)
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps({"cfg": draw(i), "m": m.tolist(), "rows": n, "seconds": s}))
            print(u, i, n, "rows", round(s), "s", m.round(2).tolist(), flush=True)
    elif mode == "test":
        u, cfgid, seed = sys.argv[2], int(sys.argv[3]), int(sys.argv[4])  # u = SYM/ERA/DAY
        f = out / "test" / f"c{cfgid}" / (u.replace("/", "_") + f"_s{seed}.json")
        if not f.exists():
            m, n, s = run(real[u]["price_cents"], draw(cfgid), 7000 + seed)
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps({"m": m.tolist(), "rows": n, "seconds": s}))
