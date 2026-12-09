"""M2 / M3 from Python (CL-1…CL-6, reports/stage8_increment3.md).

The calibrated background (`add_flow_background`) and agents (`add_background_agents`) from a warm start on a real
day (`mscl_v2.scenario.closed_loop`) reproduce `flow-sim` bit for bit; strategies attach after the background and
trade against it.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

import mscl_v2 as m
from mscl_v2 import scenario

pa = pytest.importorskip("pyarrow")
from mscl_v2 import io as mio  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
DAY = ROOT / "data/nasdaq/itch/2019-12-30"
SYM = "INTC"
PARAMS = ROOT / "data/flow/params"
FLOWSIM = ROOT / "target/release/flow-sim"
T0, T1 = "10:00", "10:02"

pytestmark = pytest.mark.skipif(not (DAY / f"{SYM}.arrow").exists() or not FLOWSIM.exists(),
                                reason="needs the development day 2019-12-30 and target/release/flow-sim")


def params(model_dir):
    return PARAMS / model_dir / SYM / "loo_2019-12-30.json"


def agents():
    from mscl_v2.exp import abm_calib as ab
    return ab.agents_config(ab.X0, 1.5, "labc")


def flow_sim(tmp_path, model, model_dir, seed, with_agents):
    cmd = [str(FLOWSIM), str(DAY), SYM, "--model", model, "--params", str(params(model_dir)), "--from", T0, "--to", T1,
           "--seed", str(seed), "--hash", "--out", str(tmp_path / f"fs_{model}_{seed}")]
    if with_agents:
        a = tmp_path / "agents.json"
        a.write_text(json.dumps(agents()))
        cmd[-2:-2] = ["--agents", str(a)]
    out = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return json.loads(out.stdout.strip().splitlines()[-1])


def python_run(model, model_dir, seed, with_agents, **kw):
    sim = scenario.closed_loop(DAY, SYM, model=model, params=params(model_dir), t0=T0, seed=seed,
                               agents=agents() if with_agents else None, hash=True, **kw)
    return sim


@pytest.mark.parametrize("model,model_dir,seed,with_agents", [
    ("m3", "m3qdrx", 7, True),   # the Stage 7 selected kind: M3 background + labc agents
    ("m3", "m3qdr", 8, False),
    ("m2", "m2", 9, False),
    ("m1", "m1", 10, False),
    ("m0", "m0", 11, False),
])
def test_cl1_python_closed_loop_reproduces_flow_sim(tmp_path, model, model_dir, seed, with_agents):
    fs = flow_sim(tmp_path, model, model_dir, seed, with_agents)
    sim = python_run(model, model_dir, seed, with_agents)
    sim.run_until(scenario.hhmm(T1))
    sim.finish()
    assert fs["clean"] and fs["log_sha256"] == sim.log_hash()
    assert sim.background_stats() == [fs["model_stats"]]
    if with_agents:
        assert sim.agents_summary() == fs["agents"]
    comps = {c["kind"]: c for c in sim.config()["components"]}
    assert comps["flow_background"]["model"] == model
    assert comps["flow_background"]["params_path"] == str(params(model_dir))


class Listener:
    def on_start(self, ctx):
        self.ctx, self.n = ctx, 0

    def on_market_data(self, msg):
        self.n += 1


def engine_events(d):
    return mio.load_run(d).events.to_pylist()


def test_cl2_a_listening_strategy_leaves_the_background_unchanged(tmp_path):
    """Background and agents are installed first: a strategy attached afterwards does not change their streams."""
    a = python_run("m3", "m3qdrx", 3, True, out_dir=str(tmp_path / "a"))
    a.run_until(scenario.hhmm(T1))
    a.finish()
    b = python_run("m3", "m3qdrx", 3, True, out_dir=str(tmp_path / "b"))
    w = Listener()
    b.add_strategy(w, "colo_typical", "mbo")
    b.run_until(scenario.hhmm(T1))
    b.finish()
    assert w.n > 1_000
    ea, eb = engine_events(tmp_path / "a"), engine_events(tmp_path / "b")
    assert len(ea) > 10_000 and ea == eb
    assert a.background_stats() == b.background_stats() and a.agents_summary() == b.agents_summary()


def test_cl3_set_up_errors():
    sim = m.Simulation(start_ns=0)
    sim.add_strategy(Listener(), "colo_typical", "l1")
    with pytest.raises(RuntimeError, match="before any strategy"):
        sim.add_background_agents(agents())
    sim = m.Simulation(start_ns=0)
    with pytest.raises(ValueError, match="at-best hazard, excitation"):
        sim.add_flow_background("m2", params("m3qdrx"))
    with pytest.raises(ValueError, match="unknown background model"):
        sim.add_flow_background("m9", params("m1"))
    sim.add_flow_background("m3", params("m3qdrx"))
    with pytest.raises(ValueError, match="random stream"):
        sim.add_flow_background("m1", params("m1"))
    with pytest.raises(ValueError, match="random stream"):
        sim.add_noise_background(1_000, m.price(50))
    sim.add_flow_background("m1", str(params("m1")), component=1)  # a path given as str
    sim.add_noise_background(1_000, m.price(50), component=11)
    with pytest.raises(OSError):
        sim.add_flow_background("m1", "/nonexistent/params.json", component=2)


class Trader:
    """Joins the best bid every 2 s and takes the ask every 5 s; checks its view against the audit oracle."""

    def on_start(self, ctx):
        self.ctx, self.views, self.reports = ctx, [], []
        ctx.set_timer(1_000_000_000, "quote")
        ctx.set_timer(2_500_000_000, "take")

    def on_packet(self, msgs):  # batch=True: the view after the whole packet, as the audit oracle records it
        b = self.ctx.book
        self.views.append((b.feed_seq, b.digest()))

    def on_execution_report(self, r):
        self.reports.append(r.kind)

    def on_timer(self, t, tag):
        c = self.ctx
        if tag == "quote":
            bid = c.book.best("B")
            if bid:
                c.submit("B", 100, price=bid[0])
            c.set_timer(2_000_000_000, "quote")
        else:
            ask = c.book.best("S")
            if ask:
                c.submit("B", 100, price=ask[0], tif="IOC")
            c.set_timer(5_000_000_000, "take")


def test_cl4_strategy_trades_end_to_end_in_m3_with_agents():
    sim = python_run("m3", "m3qdrx", 5, True, audit=True)
    t = Trader()
    owner = sim.add_strategy(t, "colo_typical", "mbo", batch=True)
    sim.run_until(scenario.hhmm(T1))
    sim.finish()
    assert "ack" in t.reports and "fill" in t.reports
    assert sim.audit_account(owner)
    pos = sim.account(owner)
    assert pos["bought"] > 0
    assert len(t.views) > 1_000
    for seq, d in t.views[:: max(1, len(t.views) // 500)]:
        assert sim.audit_expected(owner, seq) == d


def test_cl5_m2_replay_with_a_strategy():
    sim = scenario.replay(DAY, SYM, warm_until="10:00", end="10:01", hash=True)
    t = Trader()
    owner = sim.add_strategy(t, "colo_typical", "mbo")
    sim.run_until(scenario.hhmm("10:01"))
    sim.finish()
    assert "ack" in t.reports and sim.audit_account(owner)


def test_cl6_hhmm():
    assert scenario.hhmm("09:30") == m.OPEN_NS
    assert scenario.hhmm("16:00:00") == m.CLOSE_NS
    assert scenario.hhmm(5) == 5
