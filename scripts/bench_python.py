"""Cost of Python strategies (EXP-13, bindings): Rust vs Python twin, and per-message callback cost.

Usage: .venv/bin/python scripts/bench_python.py [seconds=60] > runs/stage6_inc3/bench_python.jsonl
Background: test traffic (PoissonNoise) at 20,000 msg/s; login node, one core.
"""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "python" / "tests"))
import mscl_v2 as m  # noqa: E402
from twin_quoter import TwinQuoter  # noqa: E402

SECS = int(sys.argv[1]) if len(sys.argv) > 1 else 60
CENTER = m.price(100)


class Count:
    def __init__(self):
        self.n = 0

    def on_start(self, ctx):
        self.ctx = ctx

    def on_market_data(self, msg):
        self.n += 1


class CountTrades(Count):
    def on_market_data(self, msg):
        pass

    def on_trade(self, t):
        self.n += 1


class CountPackets(Count):
    def on_packet(self, msgs):
        self.n += len(msgs)


class Silent:
    def on_start(self, ctx):
        self.ctx = ctx


def run(label, add):
    sim = m.Simulation(seed=2026)
    sim.add_noise_background(20_000, CENTER)
    add(sim)
    t = time.perf_counter()
    sim.run_until(m.OPEN_NS + SECS * m.NS_PER_S)
    wall = time.perf_counter() - t
    st = sim.stats()
    msgs = sum(a["stats"]["md_msgs"] for a in st["agents"])
    cb = sum(a["stats"]["md_msgs"] + a["stats"]["reports"] + a["stats"]["timers"] for a in st["agents"])
    print(json.dumps({"case": label, "sim_seconds": SECS, "wall_s": round(wall, 3),
                      "engine_arrivals": st["kernel"]["arrivals"], "md_msgs_delivered": msgs,
                      "agent_callbacks": cb, "us_per_callback": round(wall / max(cb, 1) * 1e6, 3),
                      "sim_s_per_wall_s": round(SECS / wall, 1)}), flush=True)


run("background only", lambda s: None)
for sub in ["mbo", "l1"]:
    run(f"rust twin x3 ({sub})",
        lambda s, sub=sub: [s.add_test_agent("twin_quoter", "colo_typical", sub, center=CENTER) for _ in range(3)])
    run(f"python twin x3 ({sub})",
        lambda s, sub=sub: [s.add_strategy(TwinQuoter(CENTER, 100), "colo_typical", sub) for _ in range(3)])
run("python silent (mbo, no md callbacks)", lambda s: s.add_strategy(Silent(), "colo_typical", "mbo"))
run("python on_market_data counter (mbo)", lambda s: s.add_strategy(Count(), "colo_typical", "mbo"))
run("python on_packet counter (mbo, batch)", lambda s: s.add_strategy(CountPackets(), "colo_typical", "mbo", batch=True))
run("python on_market_data counter (l1)", lambda s: s.add_strategy(Count(), "colo_typical", "l1"))
