"""Information firewall through the Python path (PF-1…PF-5, reports/stage8_increment2.md; PF-6, increment 4).

Python probe strategies (MBO, MBP-5, L1) act on what they see and record every input: local time, feed sequence,
message, and their book view at each decision. Each run is repeated with engine-only information perturbed (T-19).
PF-5 re-checks T-16 through the kernel and the bindings: an order sent by a Python strategy and the identical order
entered as background traffic at the same engine time give the same engine event stream.
"""

from __future__ import annotations

import re

import pytest

import mscl_v2 as m

pa = pytest.importorskip("pyarrow")
from mscl_v2 import io as mio  # noqa: E402

T0 = m.OPEN_NS
SEC = m.NS_PER_S
CENTER = m.price(100)
TICK = 100
BAND = (m.price(70), m.price(130))
CANARIES = [7_717, 31_337, 4_242, 9_901]
SUBS = [("mbo", "colo_fast"), ("mbp:5", "colo_typical"), ("l1", "remote")]


def order(ts, i, side, px, qty, hidden=False, tif="Day"):
    return {"ts": ts, "msg": {"type": "New", "id": i, "owner": 0, "side": side, "price": px, "qty": qty,
                              "tif": tif, "non_displayed": hidden}}


def setting():
    """Every run: a price band from the open and, at 1.5 s, one displayed order each side beyond it (never trades)."""
    return [{"ts": T0, "msg": {"type": "SetBand", "lo": BAND[0], "hi": BAND[1]}},
            order(T0 + 1_500_000_000, 1, "Buy", BAND[0] - 50_000, 100),
            order(T0 + 1_500_000_000, 2, "Sell", BAND[1] + 50_000, 100)]


def canaries():
    """Hidden orders with canary sizes behind the floor, from 2 s to 5 s: they can never trade nor be the best."""
    v = []
    for k, q in enumerate(CANARIES):
        t = T0 + 2 * SEC + k * 10_000_000
        v.append(order(t, 10 + 2 * k, "Buy", BAND[0] - 100_000 - 100 * k, q, hidden=True))
        v.append(order(t, 11 + 2 * k, "Sell", BAND[1] + 100_000 + 100 * k, q, hidden=True))
    v += [{"ts": T0 + 5 * SEC, "msg": {"type": "Cancel", "owner": 0, "id": i}} for i in range(10, 18)]
    return v


class Probe:
    """Trades on its book view with its own random stream; records every input."""

    def __init__(self):
        self.log = []

    def note(self, what):
        self.log.append((self.ctx.now_ns, self.ctx.book.feed_seq, what))

    def on_start(self, ctx):
        self.ctx = ctx
        self.open = []
        self.note("start")
        ctx.set_timer(1_000_000, "t")

    def on_market_data(self, msg):
        self.note(repr(msg))

    def on_trade(self, msg):
        self.note(repr(msg))

    def on_session(self, state):
        self.note("session " + state)

    def on_execution_report(self, r):
        self.note(f"{r!r} seq={r.seq}")
        if r.kind == "ack":
            self.open.append(r.cl_ord_id)
        elif r.kind in ("cancel_ack", "expired") or (r.kind == "fill" and r.leaves == 0):
            if r.cl_ord_id in self.open:
                self.open.remove(r.cl_ord_id)

    def on_timer(self, t, tag):
        c = self.ctx
        b = c.book
        bid, ask = b.best("B"), b.best("S")
        view = (b.levels("B", 3), b.levels("S", 3), b.last_trade, b.mid(), b.session)
        if bid:
            view += (["oid=%d q=%d" % x for x in b.orders_at("B", bid[0])],)
        self.note(f"timer {tag} view={view!r} pos={c.position.qty} n_orders={len(c.orders)}")
        u = c.rng.random()
        side = "B" if c.rng.random() < 0.5 else "S"
        qty = 1 + int(c.rng.random() * 300)
        ref = (bid if side == "B" else ask) or (ask if side == "B" else bid)
        px = ref[0] if ref else CENTER
        if u < 0.4:
            k = int(c.rng.random() * 5) - 1
            px = px - k * TICK if side == "B" else px + k * TICK
            c.submit(side, qty, price=max(px, TICK), hidden=c.rng.random() < 0.1)
        elif u < 0.5:
            opp = ask if side == "B" else bid
            if opp:
                c.submit(side, qty, price=opp[0] + (TICK if side == "B" else -TICK), tif="IOC")
        elif u < 0.8 and self.open:
            c.cancel(self.open[int(c.rng.random() * len(self.open))])
        c.set_timer(500_000 + int(c.rng.random() * 1_000_000), "t")


class Quiet:
    """Listens to everything, never acts."""


class HiddenPlacer:
    """Hidden orders beyond the band behind the floor from 2 s on, alternating sides; each cancelled 50 ms later."""

    def on_start(self, ctx):
        self.ctx, self.n, self.open = ctx, 0, []
        ctx.set_timer(T0 + 2 * SEC - ctx.now_ns, "h")

    def on_timer(self, t, tag):
        c = self.ctx
        if self.n % 2 == 0:
            self.open.append(c.submit("B", 100 + self.n % 50, price=BAND[0] - 150_000, hidden=True))
        else:
            self.open.append(c.submit("S", 100 + self.n % 50, price=BAND[1] + 150_000, hidden=True))
        if len(self.open) > 10:
            c.cancel(self.open.pop(0))
        self.n += 1
        c.set_timer(5_000_000, "h")


def run(seed, perturb=0, extra_after=None, seconds=6):
    """`perturb`: 1 canaries, 2 a listener (owner 5), 4 a hidden-order participant (owner 6)."""
    sim = m.Simulation(seed=seed, first_order_id=1_000)
    sim.add_noise_background(4_000, CENTER)
    probes = [Probe() for _ in SUBS]
    owners = [sim.add_strategy(p, lat, sub) for p, (sub, lat) in zip(probes, SUBS)]
    sim.add_test_agent("chaos", "colo_typical", "mbo", mean_gap_ns=2_000_000.0)
    sim.add_script(setting())
    if perturb & 1:
        sim.add_script(canaries())
    if perturb & 6:
        sim.add_strategy(Quiet(), "colo_fast", "mbo")
    if perturb & 4:
        sim.add_strategy(HiddenPlacer(), "colo_fast", "none")
    if extra_after is not None:
        sim.add_script([order(extra_after + j * 1_000_000, 100 + j, "Buy" if j % 2 == 0 else "Sell",
                              CENTER - 300 if j % 2 == 0 else CENTER + 300, 500) for j in range(200)])
    sim.run_until(T0 + seconds * SEC)
    sim.finish()
    sent = [[(o.cl_ord_id, o.side, o.price, o.qty, o.sent_ns, o.status) for o in sim.orders(w)] for w in owners]
    acct = [repr(sim.account(w)) for w in owners]
    return probes, sent, acct


ID = re.compile(r"(?<=order_id=)\d+|(?<=oid=)\d+")


def canon(log):
    """Order ids renamed by first appearance; also the ids in that order."""
    names = {}

    def sub(mt):
        return "#%d" % names.setdefault(int(mt.group()), len(names))

    out = [(t, f, ID.sub(sub, w)) for t, f, w in log]
    return out, list(names)


def first_diff(a, b):
    for i, (x, y) in enumerate(zip(a, b)):
        if x != y:
            return i, x, y
    return None if len(a) == len(b) else (min(len(a), len(b)), "<end>", "<end>")


def test_pf1_engine_only_perturbation_changes_nothing_delivered():
    """T-19: hidden canaries and a listening participant change nothing any Python strategy receives or does."""
    pa_, sa, aa = run(1)
    pb, sb, ab = run(1, perturb=3)
    for k, (x, y) in enumerate(zip(pa_, pb)):
        assert len(x.log) > 2_000, (k, len(x.log))
        assert first_diff(x.log, y.log) is None, (k, first_diff(x.log, y.log))
    assert sa == sb and aa == ab
    assert all(len(s) > 100 for s in sa)


def test_pf2_hidden_orders_of_others_leave_no_trace_in_order_ids():
    """Another participant's hidden orders take engine ids: inputs identical up to renaming of order ids, and the
    public ids of the same orders differ by amounts that do not count the hidden orders."""
    pa_, sa, aa = run(2)
    pb, sb, ab = run(2, perturb=4)
    for k, (x, y) in enumerate(zip(pa_, pb)):
        (cx, ix), (cy, iy) = canon(x.log), canon(y.log)
        assert first_diff(cx, cy) is None, (k, first_diff(cx, cy))
        moved = [(p, q) for p, q in zip(ix, iy) if p != q]
        if k < 2:  # MBO and MBP probes see ids of their own orders; MBO also the feed's
            assert len(moved) > 50, (k, len(moved))
        assert sum(abs(p - q) < 1 << 40 for p, q in moved) * 100 <= len(moved), k
    assert sa == sb and aa == ab


def test_pf3_canaries_never_reach_a_python_strategy():
    probes, _, _ = run(3, perturb=1)
    pat = re.compile(r"\bqty=(%s)\b" % "|".join(map(str, CANARIES)))
    for k, p in enumerate(probes):
        hits = [w for _, _, w in p.log if pat.search(w)]
        assert not hits, (k, hits[:3])


def test_pf4_nothing_from_the_future():
    ts = T0 + 4 * SEC
    pa_, _, _ = run(4, seconds=5)
    pb, _, _ = run(4, extra_after=ts, seconds=5)
    for k, (x, y) in enumerate(zip(pa_, pb)):
        before = [r for r in x.log if r[0] < ts], [r for r in y.log if r[0] < ts]
        assert first_diff(*before) is None, k
        assert x.log != y.log, k


# ------------------------------------------------------------------------------------------------------------ T-16


class OneShot:
    """At 3 s: a passive sell at the best ask, and a marketable IOC sell two ticks through the best bid."""

    def __init__(self):
        self.sent = []

    def on_start(self, ctx):
        self.ctx = ctx
        ctx.set_timer(T0 + 3 * SEC - ctx.now_ns, "go")

    def on_timer(self, t, tag):
        c = self.ctx
        ask, bid = c.book.best("S"), c.book.best("B")
        self.sent.append(("Sell", ask[0], 400, "Day"))
        c.submit("S", 400, price=ask[0])
        self.sent.append(("Sell", bid[0] - 2 * TICK, 250, "Ioc"))
        c.submit("S", 250, price=bid[0] - 2 * TICK, tif="IOC")


class Idle:
    pass


def t16_run(d, strategy, script=()):
    sim = m.Simulation(seed=9, first_order_id=1_000, out_dir=str(d))
    sim.add_noise_background(4_000, CENTER)
    owner = sim.add_strategy(strategy, "colo_typical", "mbo")
    sim.add_test_agent("chaos", "colo_typical", "mbo", mean_gap_ns=2_000_000.0)
    if script:
        sim.add_script(list(script))
    sim.run_until(T0 + 6 * SEC)
    sim.finish()
    return owner, mio.load_run(d).events.to_pylist()


def normalised(events, owner):
    """Engine events with ids renamed by first appearance and the strategy's ownership erased."""
    names = {}
    out = []
    for e in events:
        e = dict(e)
        for f in ("id", "new_id"):
            if e[f] is not None:
                e[f] = names.setdefault(e[f], len(names))
        if e["owner"] == owner:
            e["owner"] = 0
        out.append(tuple(sorted(e.items())))
    return out


def test_pf5_t16_python_strategy_order_equals_background_order(tmp_path):
    """T-16 through the bindings: the strategy's two orders and identical background orders entered at the same
    engine times give the same engine event stream (ids renamed, owner erased)."""
    s = OneShot()
    owner, ev_b = t16_run(tmp_path / "b", s)
    acks = [e for e in ev_b if e["owner"] == owner and e["kind"] == "Ack"]
    assert len(acks) == 2 and len(s.sent) == 2
    fills = [e for e in ev_b if e["owner"] == owner and e["kind"] == "Fill"]
    liq = {f["liq"] for f in fills}
    assert liq == {"Add", "Remove"}, f"both orders should trade, the IOC on arrival: {liq}"
    script = [order(a["ts"], 3 + j, side, px, q, tif=tif) for j, (a, (side, px, q, tif)) in enumerate(zip(acks, s.sent))]
    owner_a, ev_a = t16_run(tmp_path / "a", Idle(), script)
    assert owner_a == owner
    na, nb = normalised(ev_a, owner), normalised(ev_b, owner)
    assert len(na) == len(nb) > 10_000
    assert first_diff(na, nb) is None, first_diff(na, nb)


def test_pf6_the_simulation_is_unreachable_from_inside_a_callback():
    """A strategy holding a reference to its `Simulation` cannot read run state (true BBO, other accounts, stats)
    while the run is in progress: every accessor raises while `run_until` holds the simulation."""
    sim = m.Simulation(seed=2, record_bbo=True)
    sim.add_noise_background(1000, CENTER)
    seen = {}

    class Peek:
        def on_start(self, ctx):
            ctx.set_timer(SEC, "peek")

        def on_timer(self, t, tag):
            for name, args in [("bbo_series", ()), ("trade_series", ()), ("stats", ()), ("log_hash", ()),
                               ("background_stats", ()), ("fills", (1,)), ("account", (1,)), ("orders", (1,)),
                               ("strategy_log", (1,))]:
                try:
                    getattr(sim, name)(*args)
                    seen[name] = "allowed"
                except RuntimeError as e:
                    seen[name] = str(e)

    sim.add_strategy(Peek(), "colo_typical", "l1")
    sim.run_for(3 * SEC)
    assert len(seen) == 9
    assert all("borrowed" in v for v in seen.values()), seen
    assert len(sim.bbo_series()["ts"]) > 0  # available again after the run returns
