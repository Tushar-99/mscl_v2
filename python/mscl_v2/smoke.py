"""Mechanics smoke scenarios (`strategy_testing.md` §1 step 2; Stage 8 increment 4).

Deterministic micro-scenarios on a synthetic market ($100, tick $0.01, Poisson test background and scripted events).
A strategy must go through each without an error, position drift or an accounting break:

| Scenario | What happens |
|---|---|
| `partial_fills` | Small scripted aggressors (7 shares) hit both bests every 20 ms |
| `halt_resume` | Trading halts twice (2 s and 1 s); orders sent during a halt are rejected |
| `band_rejects` | A narrow price band (LULD) for 3 s: orders beyond it are rejected, market orders stop at it |
| `empty_side` | A scripted book only, whose ask side is cancelled for 2 s |
| `fast_market` | 30 000 messages/s with a remote latency: post-only rejections after moves, too-late cancels, cancel–fill races |
| `tight_risk` | Risk limits that bind (order size 150, 3 orders/s, position 300, collar 2 %): local risk rejects |

Checks per run: completed without an exception; T-18 account identity (`audit_account`); the account position equals
the signed sum of fills; every order has 0 ≤ leaves ≤ qty and filled + leaves ≤ qty; no order older than 1 s is still
pending; execution strategies never execute more than their parent quantity; the market maker stays within its
inventory limit plus one lot; the imbalance taker within one lot.
"""

from __future__ import annotations

from ._core import Simulation

OPEN_NS = 34_200_000_000_000
from .strategies import EXECUTION, REFERENCE

NS = 1_000_000_000
CENTER = 1_000_000
TICK = 100
T0 = OPEN_NS
START, END, STOP = T0 + NS // 2, T0 + 8 * NS, T0 + 10 * NS


def _new(ts, i, side, px, qty, tif="Day"):
    return {"ts": ts, "msg": {"type": "New", "id": i, "owner": 0, "side": side, "price": px, "qty": qty, "tif": tif}}


def _session(ts, cmd):
    return {"ts": ts, "msg": {"type": "Session", "cmd": cmd}}


def build(scenario: str, seed: int = 1):
    """Simulation and strategy risk limits of a scenario (strategy not yet added)."""
    sim = Simulation(seed=seed, first_order_id=100_000)
    risk = {"max_order_qty": 50_000, "max_position": 100_000, "collar_bps": 500, "max_orders_per_s": 50}
    if scenario == "partial_fills":
        sim.add_noise_background(2_000, CENTER)
        v = []
        for j in range(400):
            t = T0 + NS // 4 + j * 20_000_000
            buy = j % 2 == 0
            v.append(_new(t, 1 + j, "Buy" if buy else "Sell", CENTER + (TICK * 50 if buy else -TICK * 50), 7, "Ioc"))
        sim.add_script(v)
    elif scenario == "halt_resume":
        sim.add_noise_background(4_000, CENTER)
        sim.add_script([_session(T0 + 2 * NS, "Halt"), _session(T0 + 4 * NS, "Resume"),
                        _session(T0 + 6 * NS, "Halt"), _session(T0 + 7 * NS, "Resume")])
    elif scenario == "band_rejects":
        sim.add_noise_background(4_000, CENTER)
        sim.add_script([{"ts": T0 + 2 * NS, "msg": {"type": "SetBand", "lo": CENTER - 3 * TICK, "hi": CENTER + 3 * TICK}},
                        {"ts": T0 + 5 * NS, "msg": {"type": "SetBand", "lo": None, "hi": None}}])
    elif scenario == "empty_side":
        v = []
        for k in range(5):
            v.append(_new(T0 + 1_000_000, 1 + k, "Buy", CENTER - (k + 1) * TICK, 500))
            v.append(_new(T0 + 1_000_000, 11 + k, "Sell", CENTER + (k + 1) * TICK, 500))
        v += [{"ts": T0 + 3 * NS, "msg": {"type": "Cancel", "owner": 0, "id": 11 + k}} for k in range(5)]
        v += [_new(T0 + 5 * NS, 21 + k, "Sell", CENTER + (k + 1) * TICK, 500) for k in range(5)]
        sim.add_script(v)
    elif scenario == "fast_market":
        sim.add_noise_background(30_000, CENTER)
    elif scenario == "tight_risk":
        sim.add_noise_background(4_000, CENTER)
        risk = {"max_order_qty": 150, "max_position": 300, "collar_bps": 200, "max_orders_per_s": 3}
    else:
        raise ValueError(scenario)
    return sim, risk


SCENARIOS = ("partial_fills", "halt_resume", "band_rejects", "empty_side", "fast_market", "tight_risk")


def make(name: str):
    cls = REFERENCE[name]
    if name in EXECUTION:
        return cls("B", 2_000, START, END, slices=10) if name in ("twap", "vwap", "almgren_chriss") \
            else cls("B", 2_000, START, END)
    if name == "avellaneda_stoikov":
        return cls(START, END, q_max=3, requote_s=0.2)
    return cls(START, END, theta=0.3, hold_s=1.0, cooldown_s=0.5)


def run(name: str, scenario: str, seed: int = 1) -> dict:
    sim, risk = build(scenario, seed)
    s = make(name)
    latency = "remote" if scenario == "fast_market" else "colo_typical"
    owner = sim.add_strategy(s, latency, "mbo", risk=risk)
    res = {"strategy": name, "scenario": scenario, "checks": {}}
    try:
        sim.run_until(STOP)
        sim.finish()
    except Exception as e:  # a strategy error fails the scenario
        res["error"] = f"{type(e).__name__}: {e}"
        res["pass"] = False
        return res
    c = res["checks"]
    c["account_identity"] = sim.audit_account(owner)
    fills = sim.fills(owner)
    signed = sum((1 if f["side"] == "B" else -1) * f["qty"] for f in fills)
    acct = sim.account(owner)
    c["position_equals_fills"] = acct["position"] == signed
    orders = sim.orders(owner)
    c["order_quantities"] = all(0 <= o.leaves <= o.qty and o.filled + o.leaves <= o.qty for o in orders)
    c["nothing_stuck_pending"] = all(not (o.status == "pending_new" and o.sent_ns < STOP - NS) for o in orders)
    if name in EXECUTION:
        c["no_over_execution"] = sum(f["qty"] for f in fills if f["side"] == "B") <= s.Q
    elif name == "avellaneda_stoikov":
        c["inventory_limit"] = abs(_max_abs_position(fills)) <= (s.qmax + 1) * s.lot
    else:
        c["inventory_limit"] = abs(_max_abs_position(fills)) <= s.lot
    res["pass"] = all(c.values())
    res["n_orders"], res["n_fills"] = len(orders), len(fills)
    st = {}
    for o in orders:
        key = o.status if o.reason is None else f"{o.status}:{o.reason}"
        st[key] = st.get(key, 0) + 1
    res["order_outcomes"] = st
    return res


def _max_abs_position(fills):
    q, m = 0, 0
    for f in sorted(fills, key=lambda f: f["engine_ts"]):
        q += (1 if f["side"] == "B" else -1) * f["qty"]
        m = max(m, abs(q))
    return m


def run_all(seed: int = 1, names=None, scenarios=SCENARIOS) -> list[dict]:
    return [run(n, sc, seed) for n in (names or list(REFERENCE)) for sc in scenarios]
