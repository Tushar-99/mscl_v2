"""Reference strategies end to end in M2 and M3 (Stage 8 increment 4; G8 "reference strategies run end to end").

    python -m mscl_v2.reference run --day data/nasdaq/itch/2019-12-30 --sym INTC --from 10:00 --to 10:30 \\
        --params data/flow/params/m3qdrx/INTC/loo_2019-12-30.json --out runs/stage8_inc4/ref_INTC.json

Each strategy runs alone in its own simulation, once in M2 (replay with injection) and once in M3 (closed loop from
the real book at `--from`, the calibrated background, optionally agents), with default risk limits on
(`strategy_testing.md` §1). The result holds the execution metrics (`mscl_v2.execution`), the account, order
statistics, run statistics and an accounting series summary.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import numpy as np

from . import execution as X
from . import scenario
from .strategies import EXECUTION, REFERENCE

NS = 1_000_000_000

# Limits on by default (`strategy_interface.md` §7): generous enough not to bind in normal operation.
RISK = {"max_order_qty": 50_000, "max_position": 100_000, "collar_bps": 500, "max_orders_per_s": 50,
        "max_open_orders": 50}


def make(name: str, t0: int, t1: int, *, qty: int = 20_000, side: str = "B", curve=None, **kw):
    """A reference strategy over [t0, t1]: execution strategies get one parent order of `qty` on `side`."""
    cls = REFERENCE[name]
    if name in EXECUTION:
        extra = {"curve": curve} if name == "vwap" and curve is not None else {}
        return cls(side, qty, t0, t1, **extra, **kw)
    return cls(t0, t1, **kw)


def volume_curve(day_dirs, sym, t0, t1, bins=20):
    """Cumulative traded-volume curve over [t0, t1] (time of day) averaged over training days (flow tables
    `data/flow/real/<date>/<sym>.flow.arrow`, market orders' executed size), as (t_ns, fraction) points."""
    from .bench.tables import MKT, load_unit
    edges = np.linspace(t0, t1, bins + 1)
    acc = np.zeros(bins)
    for d in day_dirs:
        u = load_unit(Path(d) / sym, parts=("flow",))
        f = u.flow
        w = (f["kind"] == MKT) & (f["ts"] >= t0) & (f["ts"] < t1)
        h, _ = np.histogram(f["ts"][w], bins=edges, weights=f["qty"][w] if "qty" in f else None)
        if h.sum() > 0:
            acc += h / h.sum()
    if acc.sum() == 0:
        return None
    cum = np.concatenate([[0.0], np.cumsum(acc) / acc.sum()])
    return [(int(t), float(c)) for t, c in zip(edges, cum)]


def run_one(name, mode, day, sym, t0, t1, *, seed=1, params=None, model="m3", agents=None, latency="colo_typical",
            subscription="l1", strategy_kw=None, out_dir=None):
    t0, t1 = scenario.hhmm(t0), scenario.hhmm(t1)
    kw = dict(seed=seed, out_dir=out_dir, record_bbo=True)
    if mode == "m3":
        sim = scenario.closed_loop(day, sym, model=model, params=params, t0=t0, agents=agents, **kw)
    elif mode == "m2":
        sim = scenario.replay(day, sym, warm_until=t0, end=t1 + 2 * NS, **kw)
    else:
        raise ValueError(mode)
    s = make(name, t0, t1, **(strategy_kw or {}))
    owner = sim.add_strategy(s, latency, subscription, risk=RISK)
    wall = time.time()
    sim.run_until(t1 + 2 * NS)  # deadline children and flattening settle
    sim.finish()
    wall = time.time() - wall
    mkt = X.Market.of(sim)
    fills, orders = sim.fills(owner), sim.orders(owner)
    res = {"strategy": name, "mode": mode, "symbol": sym, "day": Path(day).name, "from": t0, "to": t1, "seed": seed,
           "latency": latency, "subscription": subscription, "wall_s": wall, "account": sim.account(owner),
           "audit_account": sim.audit_account(owner), "orders": X.order_metrics(orders, fills, t1),
           "fills": X.fill_metrics(fills, mkt), "decisions": len(s.decisions), "stats": sim.stats()["kernel"]}
    if name in EXECUTION:
        res["parent"] = X.parent_metrics(fills, s.side, s.Q, t0, t1, mkt, s.decisions)
    else:
        res["mm"] = X.mm_metrics(fills, mkt, t1)
    acc = X.accounting_series(fills, mkt, t0, t1 + 2 * NS)
    res["accounting"] = {"final_position": float(acc["position"][-1]), "final_pnl": float(acc["pnl"][-1]),
                         "max_abs_position": float(np.max(np.abs(acc["position"])))}
    if out_dir:
        X.write_accounting(Path(out_dir) / f"accounting_{owner}.arrow", acc)
    return res


def run_all(day, sym, t0, t1, *, params, seed=1, agents=None, names=None, modes=("m2", "m3"), qty=20_000):
    out = []
    for name in names or list(REFERENCE):
        for mode in modes:
            out.append(run_one(name, mode, day, sym, t0, t1, seed=seed, params=params, agents=agents,
                               strategy_kw={"qty": qty} if name in EXECUTION else None))
    return out


def _clean(x):
    if isinstance(x, dict):
        return {str(k): _clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_clean(v) for v in x]
    if isinstance(x, (np.floating, float)):
        return None if not np.isfinite(x) else float(x)
    if isinstance(x, np.integer):
        return int(x)
    return x


def main(argv=None):
    ap = argparse.ArgumentParser(prog="mscl_v2.reference")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("run")
    a.add_argument("--day", required=True)
    a.add_argument("--sym", required=True)
    a.add_argument("--from", dest="t0", required=True)
    a.add_argument("--to", dest="t1", required=True)
    a.add_argument("--params", required=True)
    a.add_argument("--agents")
    a.add_argument("--seed", type=int, default=1)
    a.add_argument("--qty", type=int, default=20_000)
    a.add_argument("--only", nargs="*")
    a.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    agents = json.loads(Path(args.agents).read_text()) if args.agents else None
    res = run_all(args.day, args.sym, args.t0, args.t1, params=args.params, seed=args.seed, agents=agents,
                  names=args.only, qty=args.qty)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(_clean(res), indent=1))
    for r in res:
        key = r.get("parent", r.get("mm", {}))
        print(r["strategy"], r["mode"], "fills", r["fills"].get("n"), "IS/pnl",
              round(key.get("is_bps", key.get("pnl", float("nan"))) or 0, 3), "audit", r["audit_account"], flush=True)


if __name__ == "__main__":
    main()
