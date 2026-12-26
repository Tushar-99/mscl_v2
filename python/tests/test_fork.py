"""A forked copy of one warm pass equals a fresh run warm-started at the same time (`Simulation.warm_advance`,
`Simulation.fork_start`): closed loop (M4) for the Poisson, queue-reactive and self-exciting backgrounds, and the
replay with injection (M2), each with a strategy that rests, reprices and crosses. Needs the INTC 30 Dec 2019 day and
its leave-one-day-out fits under data/ (skipped otherwise)."""

import json
import os
import pickle
from pathlib import Path

import pytest

from mscl_v2 import execution as X
from mscl_v2 import scenario
from mscl_v2._core import Simulation
from mscl_v2.rank.strategies import STRATEGIES

ROOT = Path(__file__).resolve().parents[2]
DAY = ROOT / "data" / "nasdaq" / "itch" / "2019-12-30"
SYM = "INTC"
NS = 1_000_000_000
T_E = [scenario.hhmm("10:07:13"), scenario.hhmm("13:41:02")]
H = 90 * NS
RISK = {"max_order_qty": 50_000, "max_position": 100_000, "collar_bps": 500, "max_orders_per_s": 50,
        "max_open_orders": 50}


def params(tag):
    p = ROOT / "data" / "flow" / "params" / tag / SYM / "loo_2019-12-30.json"
    if not p.exists():
        pytest.skip(f"missing {p}")
    x = json.loads(p.read_text())
    if "hawkes" in x:
        x["agent_mkt_no_mkt_kids"] = True
    return x


def outcome(sim, t_e, name, side):
    s = STRATEGIES[name](side, 700, t_e, t_e + H)
    o = sim.add_strategy(s, "colo_typical", "l1", risk=RISK)
    sim.run_until(t_e + H + 3 * NS)
    sim.finish()
    f = [(x["t"], x["price"], x["qty"], x["liquidity"]) for x in sim.fills(o)]
    m = X.Market.of(sim)
    b = sim.bbo_series()
    # a fresh run also records the warm phase; from the warm start on the two must agree
    keep = [i for i, t in enumerate(b["ts"]) if t > t_e]
    tail = [(b["ts"][i], b["bid"][i], b["ask"][i]) for i in keep]
    return f, float(m.mid(t_e)), float(m.mid(t_e + H)), tail


def fresh(model, tag, t_e, seed, run, name, side):
    if model is None:
        sim = scenario.replay(DAY, SYM, warm_until=t_e, seed=seed, run=run, record_bbo=True)
    else:
        sim = scenario.closed_loop(DAY, SYM, model=model, params=params(tag), t0=t_e, seed=seed, run=run,
                                   record_bbo=True)
    return outcome(sim, t_e, name, side)


def forked(model, tag, seed, run, name, side):
    sim = Simulation(seed=0, run=0, start_ns=0, record_bbo=True)
    sim.add_itch_replay(str(DAY / f"{SYM}.arrow"), None, None)
    if model is not None:
        sim.add_flow_background(model, json.dumps(params(tag)), 0)
    res = []
    for t_e in T_E:
        sim.warm_advance(t_e)
        r, w = os.pipe()
        pid = os.fork()
        if pid == 0:
            os.close(r)
            try:
                sim.fork_start(t_e, seed, run, model is not None)
                out = outcome(sim, t_e, name, side)
                os.write(w, pickle.dumps(out))
            finally:
                os._exit(0)
        os.close(w)
        data = b""
        while chunk := os.read(r, 1 << 16):
            data += chunk
        os.close(r)
        os.waitpid(pid, 0)
        res.append(pickle.loads(data))
    return res


@pytest.mark.skipif(not (DAY / f"{SYM}.arrow").exists(), reason="INTC 2019-12-30 not present")
@pytest.mark.parametrize("model,tag", [(None, None), ("m0", "m0"), ("m1", "m1"), ("m3", "m3qdrktv")])
@pytest.mark.parametrize("name,side", [("hyb_join", "B"), ("twap_30", "S")])
def test_fork_equals_fresh(model, tag, name, side):
    seed, run = 7, 3
    got = forked(model, tag, seed, run, name, side)
    for t_e, g in zip(T_E, got):
        want = fresh(model, tag, t_e, seed, run, name, side)
        assert g[0] == want[0], (model, t_e, len(g[0]), len(want[0]))
        assert g[1:] == want[1:]
        assert len(g[0]) > 0
