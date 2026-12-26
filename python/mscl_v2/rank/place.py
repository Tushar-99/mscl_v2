"""Part A of the ranking study: placement tactics for one small child order (`reports/ranking_protocol.md` §3A).

    python -m mscl_v2.rank.place day SYM DAY OUT.json PROCS [ARMS] [SEEDS]
    python -m mscl_v2.rank.place tasks UNITS_FILE OUT_TASKS

A child order of Q = 100 shares (one round lot), buy or sell, must be complete by its tactic's deadline; at the
deadline what rests is cancelled and the rest crossed. Entry times: N_ENTRY per stock-day, uniform within 13 equal
time-of-day strata of [09:45, 15:43), drawn from a generator seeded by the stock and day (the same in every arm).

Tactics (`TACTICS`; L1 data, `colo_typical` latency, decisions from the strategy's own delayed view):
  cross           marketable at once (IOC at most 2 ticks through, retried every 0.2 s)
  join_10/30/120  rest at the same-side best, repriced to it every 0.25 s when it moves; cross at 10 / 30 / 120 s
  static_30/120   rest at the same-side best at entry, never repriced; cross at 30 / 120 s
  behind_30/120   rest one tick behind the same-side best, repriced; cross at 30 / 120 s
  improve_30      rest one tick inside the spread when it is at least two ticks (else at the best), repriced; 30 s
  imb_30          as join_30, but cross at once when the L1 imbalance points against the order
                  (signed (bid - ask) / (bid + ask) > 0.5 for a buy, the mirror for a sell)

Arms: `real` = the real day replayed with injection (M2, exact queue position; the real flow does not react; for one
lot this is the accepted reference, EXP-5); `ours`, `hqr`, `qr`, `pois` = the frozen leave-one-day-out fits
warm-started from the real book at the entry (M4). One warm pass per arm and stock-day; at each entry the process is
forked once per tactic, side and seed (`Simulation.warm_advance` / `fork_start`; a copy equals a fresh run,
`python/tests/test_fork.py`). Seeds are shared by every tactic and both sides of an entry (common random numbers);
the run key is (seed, entry). Self-exciting arms run with the strategy's market orders drawing no market-order
children (`agent_mkt_no_mkt_kids`, `RANK_AGENT`), as in the live twin.

Cost: implementation shortfall of the child in bp of the arrival mid (executed + opportunity at the deadline mid)."""

from __future__ import annotations

import json
import os
import sys
import time
import zlib
from pathlib import Path

import numpy as np

from .. import execution as X
from .. import scenario
from .._core import Simulation
from ..exp.common import DATA, ERAS, HALF_DAYS
from ..strategies import NS, _opp, _sgn
from .strategies import _Finisher

Q = 100
N_ENTRY = int(os.environ.get("RANK_ENTRIES", "104"))
STRATA = 13
T_LO, T_HI = scenario.hhmm("09:45"), scenario.hhmm("15:43")
ARMS = {"real": None, "ours": ("m3", "m3qdrktv"), "hqr": ("m3", "m3qr"), "qr": ("m1", "m1"), "pois": ("m0", "m0")}
# second ranking study: the adopted join-timing model (runs/rank2/NOTES.md 2026-12-23 10:50), by name only
EXTRA_ARMS = {"ours_ja": ("m3", "m3qdrktv_ja")}
AGENT = os.environ.get("RANK_AGENT", "nokids")
LATENCY, SUB = "colo_typical", "l1"
MS = 1_000_000


class Place(_Finisher):
    """One child order placed by a fixed tactic until `end`, then crossed (see the module docstring)."""

    name = "place"

    def __init__(self, side, qty, start, end, *, place="join", reprice=True, imb=None, check_s=0.25, **kw):
        super().__init__(side, qty, start, end, **kw)
        assert place in ("cross", "join", "behind", "improve")
        self.place, self.reprice, self.imb, self.check = place, reprice, imb, int(check_s * NS)
        self.cl = None
        self.crossing = place == "cross"

    def mine(self):
        return next((o for o in self.ctx.orders if o.cl_ord_id == self.cl), None)

    def price(self):
        best, opp = self.ctx.book.best(self.side), self.ctx.book.best(_opp(self.side))
        if best is None:
            return None
        g = _sgn(self.side)
        if self.place == "behind":
            return max(best[0] - g * self.tick, self.tick)
        if self.place == "improve" and opp is not None and g * (opp[0] - best[0]) >= 2 * self.tick:
            return best[0] + g * self.tick
        return best[0]

    def adverse(self) -> bool:
        if self.imb is None:
            return False
        b, a = self.ctx.book.best("B"), self.ctx.book.best("S")
        if b is None or a is None or b[1] + a[1] <= 0:
            return False
        return _sgn(self.side) * (b[1] - a[1]) / (b[1] + a[1]) > self.imb

    def begin(self):
        self.step("check")

    def step(self, tag):
        if self.done:
            return
        if tag == "check":
            self.ctx.set_timer(self.check if not self.crossing else 200 * MS, "check")
        o = self.mine()
        live = o is not None and o.is_open and o.leaves > 0
        if not self.crossing and self.adverse():
            self.crossing = True
            self._note("adverse")
        if self.crossing:
            if live:
                if not o.cancel_pending:
                    self.ctx.cancel(o.cl_ord_id)
                self.ctx.set_timer(MS, "recheck")
                return
            if self._open_qty(self.side) == 0 and self.filled < self.Q:
                self.take(self.Q - self.filled, "cross")
            return
        if self._open_qty(self.side) > 0 and not live:
            return
        if self.filled >= self.Q:
            return
        if not live:
            px = self.price()
            if px is not None and self._open_qty(self.side) == 0:
                self.cl = self.ctx.submit(self.side, self.Q - self.filled, price=px, tag="passive")
                self._note("passive", self.cl, self.Q - self.filled, px)
            return
        if self.reprice and o.status == "live" and not o.cancel_pending and o.replace_pending is None:
            px = self.price()
            if px is not None and px != o.price:
                self.cl = self.ctx.replace(o.cl_ord_id, px, o.leaves)
                self._note("reprice", self.cl, o.leaves, px)


def _t(place, tau_s, reprice=True, imb=None):
    return place, tau_s, dict(place=place, reprice=reprice, imb=imb)


# name -> (placement, deadline s, keyword arguments); the order is the protocol's
TACTICS = {
    "cross": _t("cross", 10.0),
    "join_10": _t("join", 10.0),
    "join_30": _t("join", 30.0),
    "join_120": _t("join", 120.0),
    "static_30": _t("join", 30.0, reprice=False),
    "static_120": _t("join", 120.0, reprice=False),
    "behind_30": _t("behind", 30.0),
    "behind_120": _t("behind", 120.0),
    "improve_30": _t("improve", 30.0),
    "imb_30": _t("join", 30.0, imb=0.5),
}


def entries(sym: str, day: str) -> list[int]:
    rng = np.random.default_rng(zlib.crc32(f"{sym}|{day}|place".encode()))
    edges = np.linspace(T_LO, T_HI, STRATA + 1)
    per = N_ENTRY // STRATA
    ts = []
    for a, b in zip(edges[:-1], edges[1:]):
        ts += sorted(int(x) for x in rng.uniform(a, b, per))
    return ts


def risk():
    return {"max_order_qty": 50_000, "max_position": 100_000, "collar_bps": 500, "max_orders_per_s": 50,
            "max_open_orders": 50}


def child_run(sim, arm, t_e, eid, name, side, seed):
    _, tau, kw = TACTICS[name]
    sim.fork_start(t_e, seed, eid, arm != "real")
    t1 = t_e + int(tau * NS)
    s = Place(side, Q, t_e, t1, **kw)
    owner = sim.add_strategy(s, LATENCY, SUB, risk=risk())
    sim.run_until(t1 + 2 * NS)
    sim.finish()
    mkt = X.Market.of(sim)
    fills = sim.fills(owner)
    pm = X.parent_metrics(fills, side, Q, t_e, t1, mkt, None)
    b = sim.bbo_series()
    j = int(np.searchsorted(np.asarray(b["ts"]), t_e, side="right") - 1)
    bid, ask = (b["bid"][j], b["ask"][j]) if j >= 0 else (None, None)
    ex = sum(x["qty"] for x in fills if x["side"] == side)
    mk = sum(x["qty"] for x in fills if x["side"] == side and x["liquidity"] == "add")
    tf = [x["t"] for x in fills if x["side"] == side]
    return {"arm": arm, "e": eid, "t_e": t_e, "tac": name, "side": side, "seed": seed,
            "is": pm["is_exec_bps"] + pm["is_opportunity_bps"], "completion": pm["completion"],
            "maker": mk / ex if ex else None, "t_fill": (max(tf) - t_e) / NS if tf else None,
            "m0": pm["arrival_mid"], "spread0": None if bid is None or ask is None else ask - bid,
            "qb": b["bid_qty"][j] if j >= 0 else None, "qa": b["ask_qty"][j] if j >= 0 else None,
            "wrong_side": sum(x["qty"] for x in fills if x["side"] != side),
            "position": sim.account(owner)["position"]}


def arm_spec(arm):
    """(engine model, params tag) of a simulator arm; "<arm>_hf" = the same model fitted on one half of the days
    (scripts/rank/foldfit2.py, second ranking study)."""
    known = {**ARMS, **EXTRA_ARMS}
    if arm in known:
        return known[arm]
    if arm.endswith("_hf") and known.get(arm[:-3]):
        model, tag = known[arm[:-3]]
        return model, tag + "_hf"
    raise KeyError(arm)


def base_sim(arm, sym, day):
    sim = Simulation(seed=0, run=0, start_ns=0, record_bbo=True)
    sim.add_itch_replay(str(DATA / "nasdaq" / "itch" / day / f"{sym}.arrow"), None, None)
    if arm != "real":
        model, tag = arm_spec(arm)
        p = json.loads((DATA / "flow" / "params" / tag / sym / f"loo_{day}.json").read_text())
        if "hawkes" in p and AGENT == "nokids":
            p["agent_mkt_no_mkt_kids"] = True
        sim.add_flow_background(model, json.dumps(p), 0)
    return sim


def run_day(sym, day, out, procs, arms=tuple(ARMS), seeds=(1, 2, 3, 4)):
    """All arms of one stock-day; children write one JSON line each to a pipe read by the parent."""
    out = Path(out)
    ts = entries(sym, day)
    rows, crashed = [], 0
    t_wall = time.time()
    for arm in arms:
        sim = base_sim(arm, sym, day)
        running = {}  # pid -> read fd

        def reap(block):
            nonlocal crashed
            if not running:
                return False
            pid, st = os.waitpid(-1, 0 if block else os.WNOHANG)
            if pid == 0:
                return False
            fd = running.pop(pid)
            data = b""
            while chunk := os.read(fd, 1 << 16):
                data += chunk
            os.close(fd)
            if os.WIFEXITED(st) and os.WEXITSTATUS(st) == 0 and data:
                rows.append(json.loads(data))
            else:
                crashed += 1
            return True

        for eid, t_e in enumerate(ts):
            sim.warm_advance(t_e)
            for name in TACTICS:
                for side in ("B", "S"):
                    for seed in ((1,) if arm == "real" else seeds):
                        while len(running) >= procs:
                            reap(True)
                        r, w = os.pipe()
                        pid = os.fork()
                        if pid == 0:
                            code = 3
                            try:
                                os.close(r)
                                res = child_run(sim, arm, t_e, eid, name, side, seed)
                                os.write(w, json.dumps(res, default=lambda x: None).encode())
                                code = 0
                            except BaseException as e:  # noqa: BLE001 (counted by the parent as a crash)
                                try:
                                    os.write(2, f"child {arm} {eid} {name} {side} {seed}: {e!r}\n".encode())
                                except OSError:
                                    pass
                            finally:
                                os._exit(code)
                        os.close(w)
                        running[pid] = r
                        while reap(False):
                            pass
        while running:
            reap(True)
        del sim
        print(f"{sym} {day} {arm}: rows {len(rows)} crashed {crashed} {time.time() - t_wall:.0f} s", flush=True)
    res = {"sym": sym, "day": day, "q": Q, "entries": ts, "agent": AGENT, "arms": list(arms), "seeds": list(seeds),
           "rows": rows, "crashed": crashed, "wall_s": time.time() - t_wall}
    tmp = out.with_suffix(".tmp")
    tmp.write_text(json.dumps(res, default=lambda x: None))
    tmp.replace(out)


def tasks(units_file, out):
    lines = []
    for line in Path(units_file).read_text().split("\n"):
        if line.strip():
            sym, era = line.split()[:2]
            lines += [f"{sym} {d}" for d in ERAS[era] if d not in HALF_DAYS]
    Path(out).write_text("\n".join(lines) + "\n")
    print(len(lines), "stock-days")


def main(argv):
    if argv[0] == "day":
        sym, day, out, procs = argv[1], argv[2], argv[3], int(argv[4])
        arms = tuple(argv[5].split(",")) if len(argv) > 5 else tuple(ARMS)
        seeds = tuple(int(s) for s in argv[6].split(",")) if len(argv) > 6 else (1, 2, 3, 4)
        run_day(sym, day, out, procs, arms, seeds)
    elif argv[0] == "tasks":
        tasks(argv[1], argv[2])
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
