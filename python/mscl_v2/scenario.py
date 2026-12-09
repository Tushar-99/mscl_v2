"""Simulation set-ups built from real days (Stage 8 increment 3).

* `closed_loop`: M3 / M4 closed loop as `flow-sim` (design D-W / D-D of `benchmark_design.md`). The real day's ITCH
  table builds the book until t0 (the real stream stops there); from t0 the calibrated background model, and
  optionally the background agents, generate the flow. Strategies added to the returned simulation start at t0 with
  a snapshot of their view (Glimpse) and trade against the simulated flow. Without strategies the event log is the
  one of `flow-sim` with the same arguments (twin test, `python/tests/test_closed_loop.py`).
* `replay`: M2 replay with injection: the whole real day is replayed, and strategy orders trade against the real book,
  with the real stream adjusted for what they consume (AS-28). The real flow does not react.
"""

from __future__ import annotations

from pathlib import Path

from ._core import Simulation


def hhmm(s: str | int) -> int:
    """"HH:MM" or "HH:MM:SS" → ns since midnight; integers are returned unchanged."""
    if isinstance(s, int):
        return s
    parts = [int(x) for x in s.split(":")]
    h, m, sec = (parts + [0, 0])[:3]
    return ((h * 60 + m) * 60 + sec) * 1_000_000_000


def itch_table(day_dir, sym: str) -> Path:
    p = Path(day_dir) / f"{sym}.arrow"
    if not p.exists():
        raise FileNotFoundError(p)
    return p


def closed_loop(day_dir, sym: str, *, model: str, params, t0, seed: int = 0, run: int = 0, agents=None,
                hash: bool = False, audit: bool = False, out_dir=None, profile=None,
                record_bbo: bool = False) -> Simulation:
    """Closed loop from the real book at `t0` ("HH:MM" or ns). `model` / `params`: the calibrated background
    (`Simulation.add_flow_background`); `agents`: an `AgentsConfig` (dict, JSON text or path) or None. The background
    and the agents are installed before any strategy, so a paired run without the strategy has the same background
    streams."""
    t0 = hhmm(t0)
    sim = Simulation(profile=profile, seed=seed, run=run, start_ns=0, hash=hash, audit=audit, out_dir=out_dir,
                     record_bbo=record_bbo)
    sim.add_itch_replay(str(itch_table(day_dir, sym)), warm_until_ns=t0, end_ns=t0 - 1)
    sim.add_flow_background(model, params)
    if agents:
        sim.add_background_agents(agents)
    return sim


def replay(day_dir, sym: str, *, warm_until=None, end=None, seed: int = 0, run: int = 0, hash: bool = False,
           audit: bool = False, out_dir=None, profile=None, record_bbo: bool = False) -> Simulation:
    """M2: the real day replayed with injection. Strategies start at `warm_until` (if given) with a Glimpse."""
    sim = Simulation(profile=profile, seed=seed, run=run, start_ns=0, hash=hash, audit=audit, out_dir=out_dir,
                     record_bbo=record_bbo)
    sim.add_itch_replay(str(itch_table(day_dir, sym)),
                        warm_until_ns=None if warm_until is None else hhmm(warm_until),
                        end_ns=None if end is None else hhmm(end))
    return sim
