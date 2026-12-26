"""Tests of the Python bindings (P-1…P-12, reports/stage6_increment3.md).

Run: .venv/bin/python -m pytest python/tests -q   (after `.venv/bin/maturin develop --release`)
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np
import pytest

import mscl_v2 as m
from twin_quoter import TwinQuoter

ROOT = Path(__file__).resolve().parents[2]
CENTER = m.price(100)
SEC = m.NS_PER_S
T0 = m.OPEN_NS

LAT_MIXED = {
    "name": "mixed_test",
    "entry": {"kind": "cubic", "min_ns": 2000, "a_ns": 3000.0, "clip": 0.1},
    "cancel": {"kind": "constant", "ns": 1000},
    "ack": {"kind": "empirical", "samples_ns": [40000, 55000, 61000, 90000, 250000, 1200000]},
    "feed": {"kind": "lognormal", "min_ns": 20000, "median_ns": 80000, "p99_ns": 900000},
    "compute": {"kind": "lognormal", "min_ns": 500, "median_ns": 2000, "p99_ns": 30000},
}
SETUPS = [("mbo", "colo_fast"), ("l1", "colo_typical"), ("mbp:5", LAT_MIXED), ("snapshot:3:1000000", "remote")]


def rng_words(seed, run, stream, sub, n):
    exe = ROOT / "target" / "release" / "rng-dump"
    if not exe.exists():
        pytest.skip("build rng-dump first: cargo build --release -p mscl-tools")
    out = subprocess.run([str(exe), str(seed), str(run), str(stream), str(sub), str(n)], capture_output=True, text=True)
    return [int(line.split()[0], 16) for line in out.stdout.splitlines()]


# ---------------------------------------------------------------------------------------------------- P-1 twins


def twin_run(seed: int, python: bool, seconds: int = 10, rate: float = 15_000.0):
    sim = m.Simulation(seed=seed, run=2, hash=True)
    sim.add_noise_background(rate, CENTER)
    sim.add_test_agent("chaos", "colo_typical", "mbo", mean_gap_ns=2e6)
    for sub, lat in SETUPS[:3]:
        if python:
            sim.add_strategy(TwinQuoter(CENTER, 100), lat, sub)
        else:
            sim.add_test_agent("twin_quoter", lat, sub, center=CENTER, tick=100)
    sim.run_until(T0 + seconds * SEC)
    sim.finish()
    return sim.log_hash(), sim.stats()


@pytest.mark.parametrize("seed", [1, 2, 3, 2026])
def test_p01_python_twin_equals_rust_twin(seed):
    """The same strategy written in Rust and in Python gives a bitwise-identical event log."""
    h_rust, s_rust = twin_run(seed, python=False)
    h_py, s_py = twin_run(seed, python=True)
    acts = [a["stats"]["actions"] for a in s_py["agents"]]
    assert min(acts[1:]) > 1000, acts  # the twins were active
    assert s_rust["kernel"] == s_py["kernel"]
    assert h_rust == h_py


# ---------------------------------------------------------------------------------------------------- P-2 views


class ViewRecorder:
    """Records its view after every delivered packet (batch mode)."""

    def __init__(self):
        self.views = []

    def on_start(self, ctx):
        self.ctx = ctx

    def on_packet(self, msgs):
        snap = any(x.kind == "snapshot" for x in msgs)
        self.views.append((self.ctx.book.feed_seq, snap, self.ctx.book.digest()))


def test_p02_view_equals_publisher_after_every_packet():
    """Core of T-19: each Python strategy's BookView equals the publisher's state after the same feed batch."""
    sim = m.Simulation(seed=7, audit=True)
    sim.add_noise_background(10_000, CENTER)
    sim.add_test_agent("chaos", "colo_typical", "mbo", mean_gap_ns=5e5, snipe_p=0.5)
    recs = []
    for sub, lat in SETUPS + [("none", "colo_typical")]:
        r = ViewRecorder()
        recs.append((sim.add_strategy(r, lat, sub, batch=True), sub, r))
    sim.add_script([{"ts": T0 + 2 * SEC, "msg": {"type": "Session", "cmd": "Halt"}},
                    {"ts": T0 + 2 * SEC + 50_000_000, "msg": {"type": "Session", "cmd": "Resume"}}])
    sim.run_until(T0 + 5 * SEC)
    for owner, sub, r in recs:
        checked = 0
        for seq, snap, d in r.views:
            if sub.startswith("snapshot") and not snap:
                continue  # trades-only packets do not change a snapshot subscriber's book
            if sub == "none":
                continue
            assert sim.audit_expected(owner, seq) == d, (sub, seq)
            checked += 1
        assert sub == "none" or checked > 1000, (sub, checked)
    none_views = recs[-1][2].views
    assert len(none_views) == 2  # the two session messages


# ---------------------------------------------------------------------------------------------------- P-3 rng


def test_p03_strategy_rng_is_the_kernel_stream():
    class Grab:
        def on_start(self, ctx):
            self.ctx = ctx
            self.words = [int(x) for x in ctx.rng.bit_generator.random_raw(1001)]
            self.is_gen = isinstance(ctx.rng, np.random.Generator)

    for seed, run in [(0, 0), (2026, 3)]:
        sim = m.Simulation(seed=seed, run=run)
        sim.add_noise_background(1000, CENTER)
        gs = [Grab(), Grab()]
        owners = [sim.add_strategy(g, "colo_typical", "l1") for g in gs]
        sim.run_until(T0 + 1)
        for o, g in zip(owners, gs):
            assert g.is_gen
            assert g.words == rng_words(seed, run, 100 + o, 0, 1001)


# ---------------------------------------------------------------------------------------------------- P-4 errors


class Boom:
    def __init__(self, when_ns):
        self.when = when_ns

    def on_start(self, ctx):
        self.ctx = ctx
        ctx.set_timer(self.when, "boom")

    def on_timer(self, t, tag):
        raise ValueError(f"strategy failed at {t}")


def test_p04_exception_propagates_and_stops():
    sim = m.Simulation(seed=1)
    sim.add_noise_background(1000, CENTER)
    sim.add_strategy(Boom(SEC), "colo_typical", "l1")
    with pytest.raises(ValueError, match="strategy failed at"):
        sim.run_until(T0 + 10 * SEC)
    assert sim.now_ns == T0 + SEC  # stopped at the failing event
    with pytest.raises(RuntimeError, match="stopped after a strategy error"):
        sim.run_until(T0 + 20 * SEC)


def test_p05_context_only_inside_callbacks_and_no_reentry():
    class Keep:
        def on_start(self, ctx):
            self.ctx = ctx

    sim = m.Simulation(seed=1)
    k = Keep()
    sim.add_strategy(k, "colo_typical", "l1")
    sim.run_until(T0 + 10)
    with pytest.raises(RuntimeError, match="only valid inside a strategy callback"):
        k.ctx.submit("B", 100, price=CENTER)

    class Reenter:
        def __init__(self, sim):
            self.sim = sim

        def on_start(self, ctx):
            self.sim.run_until(T0 + SEC)  # a strategy must not drive (or inspect) the simulation

    sim2 = m.Simulation(seed=1)
    sim2.add_strategy(Reenter(sim2), "colo_typical", "l1")
    with pytest.raises(RuntimeError):
        sim2.run_until(T0 + 10)


def test_p06_validation():
    sim = m.Simulation()
    with pytest.raises(ValueError):
        sim.add_strategy(object(), "colo_typical", "mbp:0")
    with pytest.raises(ValueError):
        sim.add_strategy(object(), "nowhere", "l1")
    with pytest.raises(ValueError):
        sim.add_strategy(object(), {"name": "x"}, "l1")  # incomplete latency profile
    with pytest.raises(ValueError, match="on_packet"):
        sim.add_strategy(object(), "colo_typical", "l1", batch=True)
    with pytest.raises(TypeError):
        sim.add_strategy(object(), "colo_typical")  # latency and subscription are required
    with pytest.raises(ValueError):
        m.Simulation(profile="nyse")

    class BadOrder:
        def on_start(self, ctx):
            ctx.submit("B", 100)  # limit without price

    sim.add_strategy(BadOrder(), "colo_typical", "l1")
    with pytest.raises(ValueError, match="needs a price"):
        sim.run_until(T0 + 1)
    with pytest.raises(RuntimeError, match="before the simulation starts"):
        sim.add_noise_background(1, CENTER)


# ---------------------------------------------------------------------------------------------------- P-7 race


def test_p07_cancel_fill_race_exact_sequence():
    """Kernel test K-7 through Python: report kinds, ids, fields and delivery times."""
    lat = {"name": "p07", "entry": {"kind": "constant", "ns": 10_000}, "cancel": {"kind": "constant", "ns": 10_000},
           "ack": {"kind": "constant", "ns": 7_000}, "feed": {"kind": "constant", "ns": 4_000}}

    class Poster:
        def __init__(self):
            self.log = []

        def on_start(self, ctx):
            self.ctx = ctx
            self.cl = ctx.submit("S", 100, price=CENTER)
            ctx.set_timer(30_000, "cancel")

        def on_timer(self, t, tag):
            self.ctx.cancel(self.cl)
            self.ctx.cancel(424_242)

        def on_execution_report(self, r):
            self.log.append((self.ctx.now_ns, r.kind, r.cl_ord_id, r.order_id, r.qty, r.leaves, r.reason, r.liquidity))

        def on_market_data(self, msg):
            if msg.kind == "bbo":
                self.log.append((self.ctx.now_ns, "bbo", msg.bid, msg.ask))

    def buy(i, ts, q):
        return {"ts": ts, "msg": {"type": "New", "id": i, "owner": 0, "side": "Buy", "price": CENTER, "qty": q,
                                  "tif": "Ioc"}}

    sim = m.Simulation(seed=1, first_order_id=1000)
    p = Poster()
    sim.add_strategy(p, lat, "l1")
    sim.add_script([buy(1, T0 + 35_000, 60), buy(2, T0 + 38_000, 40)])
    sim.run_until(T0 + SEC)
    oid = sim.public_order_id(1000)  # reports carry the public id of engine id 1000
    assert oid != 1000 and sim.engine_order_id(oid) == 1000
    assert p.log == [
        (T0 + 14_000, "bbo", None, (CENTER, 100)),
        (T0 + 17_000, "ack", 1, oid, None, None, None, None),
        (T0 + 39_000, "bbo", None, (CENTER, 40)),
        (T0 + 42_000, "fill", 1, oid, 60, 40, None, "add"),
        (T0 + 42_000, "bbo", None, None),
        (T0 + 45_000, "fill", 1, oid, 40, 0, None, "add"),
        (T0 + 47_000, "cancel_reject", 1, None, None, None, "TooLate", None),
        (T0 + 47_000, "cancel_reject", 424_242, None, None, None, "Unknown", None),
    ]


# ---------------------------------------------------------------------------------------------------- P-8 … P-12


class RandomTaker:
    """Uses the numpy Generator API (not raw words) on its own stream."""

    def on_start(self, ctx):
        self.ctx = ctx
        ctx.set_timer(int(ctx.rng.exponential(1e6)), "t")

    def on_timer(self, t, tag):
        c = self.ctx
        side = "B" if c.rng.random() < 0.5 else "S"
        b = c.book.best("S" if side == "B" else "B")
        if b is not None and c.rng.normal() > 0:
            c.submit(side, int(c.rng.integers(1, 200)), price=b[0], tif="IOC")
        c.set_timer(int(c.rng.exponential(1e6)) + 1, "t")
        c.log(side=side, best=b)


def taker_hash(seed):
    sim = m.Simulation(seed=seed, hash=True)
    sim.add_noise_background(10_000, CENTER)
    o = sim.add_strategy(RandomTaker(), "colo_typical", "mbp:10")
    sim.run_until(T0 + 3 * SEC)
    return sim.log_hash(), sim.strategy_log(o)


def test_p08_determinism_with_numpy_generator():
    (h1, log1), (h2, log2), (h3, _) = taker_hash(5), taker_hash(5), taker_hash(6)
    assert h1 == h2 and h1 != h3
    assert log1 == log2 and len(log1) > 1000 and set(log1[0]) == {"t_ns", "side", "best"}


def test_p09_sessions_and_halt_rejects():
    class S:
        def __init__(self):
            self.states, self.rejects = [], []

        def on_start(self, ctx):
            self.ctx = ctx

        def on_session(self, state):
            self.states.append(state)
            if state == "halted":
                self.ctx.submit("B", 10, price=CENTER)

        def on_execution_report(self, r):
            if r.kind == "reject":
                self.rejects.append(r.reason)

    sim = m.Simulation()
    s = S()
    sim.add_strategy(s, "constant:1000", "none")
    sim.add_script([{"ts": T0 + 100, "msg": {"type": "Session", "cmd": "Halt"}},
                    {"ts": T0 + 1_000_000, "msg": {"type": "Session", "cmd": "Resume"}}])
    sim.run_until(T0 + SEC)
    assert s.states == ["halted", "continuous"] and s.rejects == ["Session"]


def test_p10_api_surface_exposes_no_engine_state():
    """Guard against accidental exposure: the public attributes are exactly these."""
    def public(cls):
        return {n for n in dir(cls) if not n.startswith("_")}

    assert public(m.Simulation) == {
        "account", "add_background_agents", "add_flow_background", "add_itch_replay", "add_noise_background",
        "add_script", "add_strategy", "add_test_agent", "agents_summary", "audit_account", "audit_expected",
        "background_stats", "bbo_series", "config", "engine_order_id", "fills",
        "finish", "fork_start", "log_hash", "manifest", "now_ns", "orders", "out_dir", "public_order_id", "run",
        "run_for", "run_until", "seed", "stats", "strategy_log", "trade_series", "warm_advance"}
    # fork_start / warm_advance (fork drivers, Dec 2026) act only before the run starts and return nothing
    assert public(m.Context) == {"book", "cancel", "log", "mass_cancel", "modify_qty_down", "now_ns", "order",
                                 "orders", "owner", "position", "replace", "risk", "rng", "set_timer", "submit"}
    assert public(m.BookView) == {"best", "digest", "feed_seq", "last_trade", "levels", "mid", "orders_at",
                                  "session", "subscription"}


def test_p11_config_records_latency_and_subscription():
    sim = m.Simulation(seed=3, run=4)
    sim.add_noise_background(1000, CENTER)
    sim.add_strategy(RandomTaker(), "remote", "mbp:10")
    c = sim.config()
    s = [x for x in c["components"] if x["kind"] == "python_strategy"][0]
    assert (c["seed"], c["run"], s["class"], s["subscription"], s["latency"]["name"]) == (
        3, 4, "RandomTaker", "mbp:10", "remote")
    assert "not calibrated" in c["components"][0]["note"]


def test_p12_market_data_objects():
    class Grab:
        def __init__(self):
            self.md, self.tr = [], []

        def on_start(self, ctx):
            self.ctx = ctx

        def on_market_data(self, msg):
            self.md.append(msg)

        def on_trade(self, t):
            self.tr.append(t)

    sim = m.Simulation(seed=2)
    sim.add_noise_background(20_000, CENTER)
    g = sim.add_strategy(Grab(), "colo_fast", "mbo")
    gs = Grab()
    sim.add_strategy(gs, "colo_fast", "l1")
    sim.run_until(T0 + SEC)
    kinds = {x.kind for x in gs.md}
    assert kinds == {"bbo"}
    assert gs.tr and all(t.aggressor_side != t.resting_side for t in gs.tr)
    assert {t.hidden for t in gs.tr} == {False}  # the test background sends no hidden orders
    assert "MarketData(kind=" in repr(gs.md[0]) and "TradePrint(" in repr(gs.tr[0])
    del g


# ---------------------------------------------------------------------------------------------------- controls


def test_control_twin_test_detects_a_one_line_change(monkeypatch):
    """Negative control for P-1: a twin differing in one statement must give a different hash."""
    original = TwinQuoter.on_timer

    def mutated(self, t_ns, tag):
        ctx = self.ctx

        class Proxy:
            def __getattr__(_, name):
                if name == "modify_qty_down":
                    return lambda cl, q: ctx.modify_qty_down(cl, (q * 2) // 3)
                return getattr(ctx, name)

        self.ctx = Proxy()
        try:
            original(self, t_ns, tag)
        finally:
            self.ctx = ctx

    h_rust, _ = twin_run(1, python=False, seconds=5)
    monkeypatch.setattr(TwinQuoter, "on_timer", mutated)
    h_mut, _ = twin_run(1, python=True, seconds=5)
    assert h_rust != h_mut


def test_control_view_check_detects_wrong_view():
    """Negative control for P-2: views compared with another subscription's oracle must disagree."""
    sim = m.Simulation(seed=7, audit=True)
    sim.add_noise_background(10_000, CENTER)
    a, b = ViewRecorder(), ViewRecorder()
    oa = sim.add_strategy(a, "colo_fast", "mbp:5", batch=True)
    ob = sim.add_strategy(b, "colo_fast", "mbp:2", batch=True)
    sim.run_until(T0 + SEC)
    mism = sum(sim.audit_expected(ob, seq) != d for seq, _, d in a.views)
    assert mism > len(a.views) // 2
    assert all(sim.audit_expected(oa, seq) == d for seq, _, d in a.views)


def test_p13_same_hash_in_fresh_processes():
    """Reproducible across interpreter processes (and str-hash seeds) for a strategy that does not iterate sets."""
    import os
    import sys

    code = ("import sys; sys.path.insert(0, %r); import test_bindings as t; print(t.taker_hash(5)[0])"
            % str(Path(__file__).parent))
    hs = set()
    for hs_seed in ["0", "12345"]:
        env = dict(os.environ, PYTHONHASHSEED=hs_seed)
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, check=True)
        hs.add(out.stdout.strip())
    assert hs == {taker_hash(5)[0]}
