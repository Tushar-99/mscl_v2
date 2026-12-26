"""Runs of the ranking study (`reports/ranking_protocol.md` §4).

    python -m mscl_v2.rank.run sizes UNITS_FILE OUT.json [PART]     UNIT = SYM ERA; Q per stock-day-window
    python -m mscl_v2.rank.run windows TASKS_FILE SIZES OUT_DIR PROCS   TASK = SYM DAY K [PART]
    python -m mscl_v2.rank.run tasks UNITS_FILE OUT_TASKS [PART]

Window k of a day: [09:45 + k h, 09:45 + k h + 30 min), k = 0 … 5. Parent size Q = PART (default 1 %) of the median,
over the stock-era's other days, of the market-order volume in the same window (no look-ahead), rounded to lots,
at least one lot.

For every task, each strategy of `mscl_v2.rank.strategies.STRATEGIES`, buy and sell, runs alone in
* `real`: the real day replayed with injection (M2: exact queue position, no reaction), seed 1;
* `ours` (m3qdrktv), `hqr` (Hawkes queue-reactive, m3qr), `qr` (queue-reactive, m1), `pois` (Poisson, m0): the
  frozen leave-one-day-out fit of the test day, warm-started from the real book at the window's start (M4), seeds
  SEEDS. Seeds are shared by all strategies and both sides of a window (common random numbers).
Cost: implementation shortfall in basis points of the arrival mid, executed part plus the opportunity cost of what is
left at the end mid; no fees (the engine's fee schedule is empty)."""

from __future__ import annotations

import json
import os
import sys
import time
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import numpy as np

from .. import execution as X
from .. import scenario
from ..bench.tables import MKT, load_unit
from ..exp.common import DATA, ERAS, HALF_DAYS, real_stem
from .strategies import STRATEGIES

NS = 1_000_000_000
T0 = scenario.hhmm("09:45")
STEP, LEN, K = 3600 * NS, 1800 * NS, 6
PART = 0.01
LOT = 100
SEEDS = tuple(int(x) for x in os.environ.get("RANK_SEEDS", "1,2").split(","))
ARMS = {"real": None, "ours": ("m3", "m3qdrktv"), "hqr": ("m3", "m3qr"), "qr": ("m1", "m1"), "pois": ("m0", "m0")}
ARM_LIST = [a for a in os.environ.get("RANK_ARMS", ",".join(ARMS)).split(",") if a]
LATENCY, SUB = "colo_typical", "l1"
# How the strategy's own events reach a self-exciting background (arms whose parameters have a `hawkes` block):
#   paper      every public event is an excitation parent (the paper's model)
#   nokids     the strategy's market orders draw no market-order children (M1Params.agent_mkt_no_mkt_kids)
#   noparents  no event of the strategy is a parent; it reaches the background only through the book
AGENT = os.environ.get("RANK_AGENT", "paper")
assert AGENT in ("paper", "nokids", "noparents"), AGENT


def window(k: int) -> tuple[int, int]:
    t0 = T0 + k * STEP
    return t0, t0 + LEN


def days(era: str) -> list[str]:
    return [d for d in ERAS[era] if d not in HALF_DAYS]


def mkt_volume(sym: str, day: str) -> list[float]:
    f = load_unit(real_stem(sym, day), parts=("flow",)).flow
    m = f["kind"] == MKT
    ts, q = f["ts"][m], f["qty"][m].astype(float)
    return [float(q[(ts >= a) & (ts < b)].sum()) for a, b in map(window, range(K))]


def day_scale(sym: str, day: str) -> tuple[float, float]:
    """daily volatility (bp, from 1-minute mid log returns 09:45-15:45 scaled to 390 minutes) and the day's market-order
    volume 09:30-16:00 (shares): inputs of the square-root impact check (S8), never of the strategies"""
    g = load_unit(real_stem(sym, day), parts=("grid",)).grid
    ok = (g["bid"] > 0) & (g["ask"] > 0)
    ts, mid = g["ts"][ok], (g["bid"][ok].astype(float) + g["ask"][ok].astype(float)) / 2
    grid = np.arange(T0, T0 + 6 * 3600 * NS + 1, 60 * NS)
    j = np.searchsorted(ts, grid, side="right") - 1
    m = mid[j[j >= 0]]
    r = np.diff(np.log(m))
    f = load_unit(real_stem(sym, day), parts=("flow",)).flow
    w = (f["kind"] == MKT) & (f["ts"] >= scenario.hhmm("09:30")) & (f["ts"] < scenario.hhmm("16:00"))
    return float(np.std(r) * np.sqrt(390) * 1e4), float(f["qty"][w].sum())


def sizes(units_file, out, part=PART):
    res = {}
    for line in Path(units_file).read_text().split("\n"):
        if not line.strip():
            continue
        sym, era = line.split()[:2]
        D = days(era)
        V = {d: mkt_volume(sym, d) for d in D}
        Q = {}
        for d in D:
            med = np.median(np.array([V[x] for x in D if x != d]), axis=0)
            Q[d] = [int(max(LOT, round(part * v / LOT) * LOT)) for v in med]
        sc = {d: day_scale(sym, d) for d in D}
        res[f"{sym}_{era}"] = {"V": V, "Q": Q, "part": part, "sigma_bp": {d: sc[d][0] for d in D},
                               "vday": {d: sc[d][1] for d in D}}
        print(sym, era, "median Q", int(np.median([q for v in Q.values() for q in v])), flush=True)
    Path(out).write_text(json.dumps(res))


def tasks(units_file, out):
    lines = []
    for line in Path(units_file).read_text().split("\n"):
        if line.strip():
            sym, era = line.split()[:2]
            lines += [f"{sym} {d} {k}" for d in days(era) for k in range(K)]
    Path(out).write_text("\n".join(lines) + "\n")
    print(len(lines), "tasks")


def risk(Q: int) -> dict:
    return {"max_order_qty": max(50_000, Q), "max_position": 2 * Q + 100_000, "collar_bps": 500,
            "max_orders_per_s": 50, "max_open_orders": 50}


def one(arm, sym, day, k, name, side, Q, seed):
    t0, t1 = window(k)
    dd = DATA / "nasdaq" / "itch" / day
    kw = dict(seed=seed, record_bbo=True)
    if arm == "real":
        sim = scenario.replay(dd, sym, warm_until=t0, end=t1 + 3 * NS, **kw)
    else:
        model, tag = ARMS[arm]
        p = json.loads((DATA / "flow" / "params" / tag / sym / f"loo_{day}.json").read_text())
        if "hawkes" in p and AGENT == "nokids":
            p["agent_mkt_no_mkt_kids"] = True
        elif "hawkes" in p and AGENT == "noparents":
            p["agent_no_parents"] = True
        sim = scenario.closed_loop(dd, sym, model=model, params=p, t0=t0, **kw)
    s = STRATEGIES[name](side, Q, t0, t1)
    owner = sim.add_strategy(s, LATENCY, SUB, risk=risk(Q))
    w = time.time()
    sim.run_until(t1 + 3 * NS)
    sim.finish()
    wall = time.time() - w
    mkt = X.Market.of(sim)
    fills = sim.fills(owner)
    pm = X.parent_metrics(fills, side, Q, t0, t1, mkt, None)
    j = np.searchsorted(mkt.t, t0, side="right") - 1
    spread0 = float(mkt.ask[j] - mkt.bid[j]) if j >= 0 else float("nan")
    acc = sim.account(owner)
    ex = sum(x["qty"] for x in fills if x["side"] == side)
    mk = sum(x["qty"] for x in fills if x["side"] == side and x["liquidity"] == "add")
    return {"arm": arm, "seed": seed, "strat": name, "side": side, "Q": Q,
            "is": pm["is_exec_bps"] + pm["is_opportunity_bps"], "is_exec": pm["is_exec_bps"],
            "opp": pm["is_opportunity_bps"], "completion": pm["completion"], "n_fills": pm["n_fills"],
            "maker": mk / ex if ex else float("nan"), "m0": pm["arrival_mid"], "mT": pm["end_mid"], "spread0": spread0,
            "wrong_side": sum(x["qty"] for x in fills if x["side"] != side), "position": acc["position"],
            "killed": acc["killed"], "risk_events": len(acc["risk_events"]), "wall": round(wall, 2),
            # own fills: time after t0 (ms), shares, price minus the arrival mid (price units), 1 = passive
            "f": [[int((x["t"] - t0) // 1_000_000), int(x["qty"]), int(x["price"] - round(pm["arrival_mid"])),
                   int(x["liquidity"] == "add")] for x in fills if x["side"] == side]}


def run_task(task, Q, out_dir):
    sym, day, k = task
    rows, err = [], []
    for arm in ARM_LIST:
        for seed in ((1,) if arm == "real" else SEEDS):
            sd = seed if arm == "real" else 1000 * (k + 1) + seed
            for name in STRATEGIES:
                for side in ("B", "S"):
                    try:
                        r = one(arm, sym, day, k, name, side, Q, sd)
                        r["seed"] = seed
                        rows.append(r)
                    except Exception as e:  # noqa: BLE001 (recorded, the window is kept)
                        err.append({"arm": arm, "seed": seed, "strat": name, "side": side,
                                    "error": f"{type(e).__name__}: {e}"[:300], "tb": traceback.format_exc()[-600:]})
    res = {"sym": sym, "day": day, "k": k, "Q": Q, "agent": AGENT, "rows": rows, "errors": err}
    out = Path(out_dir) / f"{sym}_{day}_{k}.json"
    tmp = out.with_suffix(".tmp")
    tmp.write_text(json.dumps(res, default=lambda x: None if isinstance(x, float) and not np.isfinite(x) else x))
    tmp.replace(out)
    return f"{sym} {day} {k}: {len(rows)} runs, {len(err)} errors"


def windows(tasks_file, sizes_file, out_dir, procs):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    S = json.loads(Path(sizes_file).read_text())
    era = {d: e for e, ds in ERAS.items() for d in ds}
    todo = []
    for line in Path(tasks_file).read_text().split("\n"):
        if not line.strip():
            continue
        sym, day, k = line.split()[:3]
        k = int(k)
        if (out_dir / f"{sym}_{day}_{k}.json").exists():
            continue
        todo.append(((sym, day, k), S[f"{sym}_{era[day]}"]["Q"][day][k]))
    print("tasks", len(todo), "arms", ARM_LIST, "seeds", SEEDS, "agent", AGENT, flush=True)
    if procs <= 1:
        for t, q in todo:
            print(run_task(t, q, out_dir), flush=True)
        return
    with ProcessPoolExecutor(procs) as ex:
        futs = [ex.submit(run_task, t, q, out_dir) for t, q in todo]
        for f in as_completed(futs):
            print(f.result(), time.strftime("%H:%M:%S"), flush=True)


def main(argv):
    cmd = argv[0]
    if cmd == "sizes":
        sizes(argv[1], argv[2], float(argv[3]) if len(argv) > 3 else PART)
    elif cmd == "tasks":
        tasks(argv[1], argv[2])
    elif cmd == "windows":
        windows(argv[1], argv[2], argv[3], int(argv[4]))
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
