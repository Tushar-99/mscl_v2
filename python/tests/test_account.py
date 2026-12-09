"""Strategy accounts from Python (Stage 8 increment 1): PA-1…PA-5.

Run: .venv/bin/python -m pytest python/tests -q   (after `.venv/bin/maturin develop --release`)
"""

from __future__ import annotations

import pytest

import mscl_v2 as m

CENTER = m.price(100)
SEC = m.NS_PER_S
T0 = m.OPEN_NS
FEES = {"take_fee": 30.0, "make_rebate": 20.0, "hidden_make_rebate": 10.5, "source": "test values"}


class Trader:
    """Random quotes and takes; checks on every report that its position equals the sum of its fills."""

    def __init__(self):
        self.fill_sum = 0
        self.mismatch = 0
        self.kinds = {}

    def on_start(self, ctx):
        self.ctx = ctx
        ctx.set_timer(1_000_000, "t")

    def on_timer(self, t, tag):
        c, r = self.ctx, self.ctx.rng
        side = "B" if r.random() < 0.5 else "S"
        b = c.book.best("S" if side == "B" else "B")
        if b is not None:
            if r.random() < 0.4:
                c.submit(side, int(r.integers(1, 300)), price=b[0], tif="IOC", tag="take")
            else:
                own = c.book.best(side)
                if own is not None:
                    c.submit(side, int(r.integers(100, 400)), price=own[0], tag="quote")
        for o in c.orders:
            if o.status == "live" and not o.cancel_pending and r.random() < 0.3:
                c.cancel(o.cl_ord_id)
        c.set_timer(int(r.exponential(2e6)) + 1, "t")

    def on_execution_report(self, rep):
        self.kinds[rep.kind] = self.kinds.get(rep.kind, 0) + 1
        if rep.kind == "fill":
            self.fill_sum += rep.qty if self.ctx.order(rep.cl_ord_id).side == "B" else -rep.qty
        if self.ctx.position.qty != self.fill_sum:
            self.mismatch += 1


def run_trader(seed=7, seconds=30, risk=None, fees=FEES):
    sim = m.Simulation(seed=seed)
    sim.add_noise_background(8_000, CENTER)
    t = Trader()
    o = sim.add_strategy(t, "colo_typical", "mbo", fees=fees, risk=risk)
    sim.run_until(T0 + seconds * SEC)
    return sim, o, t


def test_pa1_position_matches_fills_and_identity_holds():
    sim, o, t = run_trader()
    a = sim.account(o)
    assert t.mismatch == 0 and t.kinds.get("fill", 0) > 100
    assert sim.audit_account(o)
    fills = sim.fills(o)
    assert a["position"] == sum(f["qty"] if f["side"] == "B" else -f["qty"] for f in fills)
    fee = {"remove": 30.0, "add": -20.0, "hidden_add": -10.5}
    assert a["fees"] == pytest.approx(sum(fee[f["liquidity"]] * f["qty"] for f in fills))
    cash = -sum((1 if f["side"] == "B" else -1) * f["price"] * f["qty"] for f in fills) - a["fees"]
    assert a["cash"] == pytest.approx(cash)
    assert a["fee_schedule"]["source"] == "test values"


def test_pa2_orders_and_tags():
    sim, o, t = run_trader(seconds=10)
    orders = sim.orders(o)
    assert {x.tag for x in orders} == {"take", "quote"}
    st = {x.status for x in orders}
    assert {"filled", "cancelled"} <= st and st <= {"pending_new", "live", "filled", "cancelled", "expired",
                                                    "rejected", "replaced"}
    for x in orders:
        assert x.filled + x.leaves <= x.qty
        if x.status in ("filled", "cancelled", "expired"):
            assert x.leaves == 0 and x.order_id is not None


class Burst:
    """Sends a too-large order, then 5 orders at once (rate limit 3/s), then one 2 % below the bid."""

    def __init__(self):
        self.reports = []

    def on_start(self, ctx):
        self.ctx = ctx
        ctx.set_timer(200_000_000, "go")

    def on_timer(self, t, tag):
        c = self.ctx
        bid = c.book.best("B")[0]
        self.big = c.submit("B", 5_000, price=bid)
        self.small = [c.submit("B", 10, price=bid) for _ in range(5)]
        self.far = c.submit("B", 10, price=bid - 20_000)

    def on_execution_report(self, rep):
        self.reports.append((self.ctx.now_ns, rep.kind, rep.cl_ord_id, rep.reason))


def test_pa3_risk_rejects_are_local_reports_with_the_rule():
    sim = m.Simulation(seed=3)
    sim.add_noise_background(5_000, CENTER)
    b = Burst()
    o = sim.add_strategy(b, "remote", "l1", risk={"max_order_qty": 1_000, "max_orders_per_s": 3, "collar_bps": 100})
    sim.run_until(T0 + SEC)
    rr = {cl: (t, reason) for t, kind, cl, reason in b.reports if kind == "risk_reject"}
    assert rr[b.big][1] == "max_order_qty"
    assert [rr.get(cl, (0, None))[1] for cl in b.small] == [None, None, None, "message_rate", "message_rate"]
    assert rr[b.far][1] == "price_collar"  # size, collar and position are checked before the rate
    t_decision = min(t for t, *_ in rr.values())
    assert all(t == t_decision for t, _ in rr.values()), "delivered at the decision time (no latency)"
    a = sim.account(o)
    assert [e["rule"] for e in a["risk_events"]].count("MessageRate") == 2
    assert sim.orders(o)[0].status == "risk_rejected"
    cfg = [c for c in sim.config()["components"] if c["kind"] == "python_strategy"][0]
    assert cfg["risk"]["max_orders_per_s"] == 3 and cfg["fees"]["source"] == "none"


def test_pa4_collar_and_validation():
    sim = m.Simulation(seed=4)
    sim.add_noise_background(5_000, CENTER)
    b = Burst()
    sim.add_strategy(b, "remote", "l1", risk={"collar_bps": 100})
    sim.run_until(T0 + SEC)
    assert [r for _, k, cl, r in b.reports if k == "risk_reject"] == ["price_collar"]
    s2 = m.Simulation()
    with pytest.raises(ValueError, match="source"):
        s2.add_strategy(Trader(), "remote", "l1", fees={"take_fee": 30.0})
    with pytest.raises(ValueError, match="unknown risk key"):
        s2.add_strategy(Trader(), "remote", "l1", risk={"max_pos": 1})
    with pytest.raises(ValueError, match="finer"):
        s2.add_strategy(Trader(), "remote", "l1", fees={"take_fee": 0.00001, "source": "x"})


def test_pa5_limits_off_do_not_change_the_run():
    """Fees and the account do not influence the simulation; only limits can (by blocking)."""
    def h(fees):
        sim = m.Simulation(seed=11, hash=True)
        sim.add_noise_background(8_000, CENTER)
        sim.add_strategy(Trader(), "colo_typical", "mbo", fees=fees)
        sim.run_until(T0 + 5 * SEC)
        return sim.log_hash()

    assert h(None) == h(FEES)
