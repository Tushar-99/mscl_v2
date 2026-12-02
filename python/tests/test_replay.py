"""Replay of a real day from Python (PR-1…PR-4, reports/stage6_increment5.md).

Needs data/nasdaq/itch/2019-12-30/PEP.arrow (ingested Nasdaq ITCH, licensed data, not in git); skipped otherwise.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

import mscl_v2 as m
from test_bindings import ViewRecorder

ROOT = Path(__file__).resolve().parents[2]
PEP = ROOT / "data" / "nasdaq" / "itch" / "2019-12-30" / "PEP.arrow"
OPEN = m.OPEN_NS
MIN = 60 * m.NS_PER_S
pytestmark = pytest.mark.skipif(not PEP.exists(), reason="ingested ITCH data not available")


class Taker:
    """Every 5 s, buys 100 shares at the best ask it sees (IOC); logs the fills.

    (A taker buying every 100 ms empties PEP's whole ask side within minutes in M2, up to market makers' stub
    quotes at $199,999.99: the real flow does not react in replay, which is why M2 is only a lower bound.)"""

    def on_start(self, ctx):
        self.ctx = ctx
        self.fills = []
        self.start_ns = ctx.now_ns
        ctx.set_timer(5 * m.NS_PER_S, "t")

    def on_timer(self, t, tag):
        ask = self.ctx.book.best("S")
        if ask:
            self.ctx.submit("B", 100, price=ask[0], tif="IOC")
        self.ctx.set_timer(5 * m.NS_PER_S, "t")

    def on_execution_report(self, r):
        if r.kind == "fill":
            self.fills.append((r.price, r.qty))


def test_pr1_views_match_publisher_after_warm_start():
    """Python strategies joining at 09:30 (Glimpse) keep exactly the publisher's view (core of T-19, real data)."""
    sim = m.Simulation(seed=2, audit=True)
    sim.add_itch_replay(str(PEP), warm_until_ns=OPEN, end_ns=OPEN + 20 * MIN)
    recs = []
    for sub, lat in [("mbo", "colo_fast"), ("mbp:5", "colo_typical"), ("l1", "remote")]:
        r = ViewRecorder()
        recs.append((sim.add_strategy(r, lat, sub, batch=True), sub, r))
    sim.run_until(OPEN + 20 * MIN)
    for owner, sub, r in recs:
        assert r.views[0][0] > 0  # the first packet is the Glimpse of the 09:30 book
        for seq, _, d in r.views:
            assert sim.audit_expected(owner, seq) == d, (sub, seq)
        assert len(r.views) > 1000, sub
    assert sim.stats()["kernel"]["replay_msgs"] > 10_000


def test_pr2_strategy_trades_against_the_real_book_and_the_run_verifies(tmp_path):
    """M2: a Python taker trades against the real PEP book; the logged run replays exactly through the engine."""
    d = tmp_path / "pep_run"
    sim = m.Simulation(seed=4, hash=True, out_dir=str(d))
    sim.add_itch_replay(str(PEP), warm_until_ns=OPEN, end_ns=OPEN + 10 * MIN)
    t = Taker()
    sim.add_strategy(t, "colo_typical", "l1")
    sim.run_until(OPEN + 10 * MIN)
    sim.finish()
    assert len(t.fills) >= 100
    assert all(130 * m.PRICE_SCALE < p < 145 * m.PRICE_SCALE for p, _ in t.fills)
    st = sim.stats()["engine"]
    assert st["m2_excess_moved_qty"] + st["m2_excess_dropped_qty"] + st["m2_cancels_dropped"] > 0  # adjusted
    comp = [c for c in sim.manifest()["config"]["components"] if c["kind"] == "itch_replay"][0]
    assert comp["warm_until_ns"] == OPEN and len(comp["sha256"]) == 64
    exe = ROOT / "target" / "release" / "mscl-log"
    if exe.exists():
        v = json.loads(subprocess.run([str(exe), "verify", str(d)], capture_output=True, text=True, check=True).stdout)
        assert v["mismatches"] == 0 and v["arrivals"] > 5_000


def test_pr3_replay_is_deterministic():
    def run(seed):
        sim = m.Simulation(seed=seed, hash=True)
        sim.add_itch_replay(str(PEP), warm_until_ns=OPEN, end_ns=OPEN + 5 * MIN)
        sim.add_strategy(Taker(), "colo_typical", "mbo")
        sim.run_until(OPEN + 5 * MIN)
        return sim.log_hash()

    assert run(1) == run(1) != run(2)  # the latency draws differ with the seed


def test_pr4_pure_replay_reaches_the_real_close():
    """Without strategies: the whole day replays with no anomalies and no seeds."""
    sim = m.Simulation()
    sim.add_itch_replay(str(PEP))
    sim.run_until(24 * 3600 * m.NS_PER_S)
    st = sim.stats()
    assert st["engine"]["replay_anomalies"] == 0 and st["engine"]["seed_orders"] == 0
    assert st["kernel"]["replay_msgs"] > 200_000
