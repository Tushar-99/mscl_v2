"""Reference strategies (`strategy_testing.md` §3; Stage 8 increment 4).

Probes of the simulator, not candidate trading strategies. Each one uses only its `Context` (delivered messages, its
own orders and account), never engine state. Every decision is recorded in `self.decisions` (local time, local mid,
client id, intended quantity, kind) for the execution metrics (`mscl_v2.execution`).

Execution (one parent order of side "B" / "S", quantity Q, window [start, end] in ns since midnight):

* `TWAP`: n equal slices; each slice sends a marketable IOC child for the shortfall against the linear schedule.
* `VWAP`: as TWAP with the schedule from a cumulative volume curve (training days).
* `POV`: every `check_s`, an IOC child for the shortfall against ρ / (1 − ρ) × the volume printed by others since the
  start (trade feed only; own fills are subtracted).
* `PassiveThenAggressive`: rests at the same-side best, repriced when the best moves; crosses the rest at the end.
* `AlmgrenChriss`: holdings x(t) = Q sinh(κ(T − t)) / sinh(κT) on n slices; marketable children as TWAP.

Others:

* `AvellanedaStoikov`: market maker with inventory skew; reservation price r = s − q γ σ² τ and half-spread
  δ = γ σ² τ / 2 + ln(1 + γ / k) / γ, in ticks, with a rolling horizon τ (the stationary variant; a horizon to the
  close would make the skew grow without bound over a day); post-only quotes, requoted on a timer and after fills.
* `ImbalanceTaker`: takes one lot when the L1 imbalance (vb − va) / (vb + va) exceeds θ, exits after `hold_s`.

Prices are integer price units (1e-4 $); `tick` is the price increment (100 above $1 on Nasdaq).
"""

from __future__ import annotations

import math

TICK = 100
NS = 1_000_000_000


def _sgn(side: str) -> int:
    return 1 if side == "B" else -1


def _opp(side: str) -> str:
    return "S" if side == "B" else "B"


class _Base:
    def on_start(self, ctx):
        self.ctx = ctx
        self.decisions = []
        self.errors = []

    def _note(self, kind, cl=None, qty=0, price=None):
        c = self.ctx
        self.decisions.append({"t": c.now_ns, "mid": c.book.mid(), "kind": kind, "cl": cl, "qty": qty, "price": price})

    def _open_qty(self, side=None):
        return sum(o.leaves for o in self.ctx.orders if side is None or o.side == side)


class Execution(_Base):
    """Common part of the execution strategies: one parent order."""

    name = "execution"

    def __init__(self, side: str, qty: int, start: int, end: int, *, lot: int = 100, tick: int = TICK,
                 through_ticks: int = 2):
        assert side in ("B", "S") and qty > 0 and end > start
        self.side, self.Q, self.start, self.end = side, int(qty), int(start), int(end)
        self.lot, self.tick, self.through = lot, tick, through_ticks
        self.filled = 0
        self.done = False

    def on_start(self, ctx):
        super().on_start(ctx)
        ctx.set_timer(max(0, self.start - ctx.now_ns), "start")
        ctx.set_timer(max(0, self.end - ctx.now_ns), "end")

    def on_execution_report(self, r):
        if r.kind == "fill":
            self.filled += r.qty

    def remaining(self) -> int:
        return self.Q - self.filled - self._open_qty(self.side)

    def take(self, qty: int, kind: str = "child"):
        """Marketable IOC child, limited `through` ticks beyond the opposite best (no child without a quote)."""
        qty = min(int(qty), self.remaining())
        if qty <= 0:
            return None
        opp = self.ctx.book.best(_opp(self.side))
        if opp is None:
            self._note("no_quote", qty=qty)
            return None
        px = opp[0] + _sgn(self.side) * self.through * self.tick
        cl = self.ctx.submit(self.side, qty, price=max(px, self.tick), tif="IOC", tag=kind)
        self._note(kind, cl, qty, px)
        return cl

    def on_timer(self, t, tag):
        if tag == "start":
            self._note("parent_start", qty=self.Q)
            self.begin()
        elif tag == "end":
            self.finish()
        else:
            self.step(tag)

    def begin(self):
        pass

    def step(self, tag):
        pass

    def finish(self):
        """At the deadline: cancel what rests and cross the remainder."""
        for o in self.ctx.orders:
            if not o.cancel_pending:
                self.ctx.cancel(o.cl_ord_id)
        self.done = True
        self._note("parent_end", qty=self.Q - self.filled)


class _Scheduled(Execution):
    """Marketable children against a cumulative target schedule F(t) ∈ [0, 1] on n slices."""

    def __init__(self, side, qty, start, end, *, slices: int = 20, **kw):
        super().__init__(side, qty, start, end, **kw)
        self.n = slices
        self.k = 0

    def target(self, t) -> float:
        raise NotImplementedError

    def begin(self):
        self.step("slice")

    def step(self, tag):
        if self.done:
            return
        t = self.ctx.now_ns
        want = int(round(self.Q * self.target(t + (self.end - self.start) / self.n)))
        short = want - self.filled - self._open_qty(self.side)
        if short >= min(self.lot, self.Q - self.filled):
            self.take(short)
        self.k += 1
        if self.k < self.n:
            nxt = self.start + self.k * (self.end - self.start) // self.n
            self.ctx.set_timer(max(1, nxt - t), "slice")

    def finish(self):
        super().finish()
        rest = self.Q - self.filled
        if rest > 0:
            self.take(rest, "deadline")


class TWAP(_Scheduled):
    name = "twap"

    def target(self, t):
        return min(1.0, max(0.0, (t - self.start) / (self.end - self.start)))


class VWAP(_Scheduled):
    """`curve`: list of (t_ns, cumulative fraction) over the window, increasing, ending at 1 (from training days)."""

    name = "vwap"

    def __init__(self, side, qty, start, end, *, curve=None, **kw):
        super().__init__(side, qty, start, end, **kw)
        self.curve = curve or [(start, 0.0), (end, 1.0)]

    def target(self, t):
        c = self.curve
        if t <= c[0][0]:
            return c[0][1]
        for (t0, f0), (t1, f1) in zip(c, c[1:]):
            if t <= t1:
                return f0 + (f1 - f0) * (t - t0) / max(1, t1 - t0)
        return 1.0


class AlmgrenChriss(_Scheduled):
    """`kappa_T`: urgency κT (0 → TWAP); holdings x(t) = Q sinh(κ(T − t)) / sinh(κT)."""

    name = "almgren_chriss"

    def __init__(self, side, qty, start, end, *, kappa_T: float = 2.0, **kw):
        super().__init__(side, qty, start, end, **kw)
        self.kT = kappa_T

    def target(self, t):
        u = min(1.0, max(0.0, (t - self.start) / (self.end - self.start)))
        if self.kT < 1e-9:
            return u
        return 1.0 - math.sinh(self.kT * (1 - u)) / math.sinh(self.kT)


class POV(Execution):
    """Participation ρ of the volume printed by others since the start (trade feed; information-firewall test)."""

    name = "pov"

    def __init__(self, side, qty, start, end, *, rho: float = 0.05, check_s: float = 1.0, **kw):
        super().__init__(side, qty, start, end, **kw)
        assert 0 < rho < 1
        self.rho, self.check = rho, int(check_s * NS)
        self.printed = 0
        self.active = False

    def begin(self):
        self.active = True
        self.ctx.set_timer(self.check, "check")

    def on_trade(self, m):
        if self.active:
            self.printed += m.qty

    def step(self, tag):
        if self.done:
            return
        others = max(0, self.printed - self.filled)
        want = min(self.Q, int(self.rho / (1 - self.rho) * others))
        short = want - self.filled - self._open_qty(self.side)
        if short >= self.lot or (short > 0 and want == self.Q):
            self.take(short)
        if self.filled < self.Q:
            self.ctx.set_timer(self.check, "check")

    def finish(self):
        super().finish()
        rest = self.Q - self.filled
        if rest > 0:
            self.take(rest, "deadline")


class PassiveThenAggressive(Execution):
    """Rests the remainder at the same-side best, repriced every `check_s` when the best has moved; crosses at
    the end."""

    name = "passive_aggressive"

    def __init__(self, side, qty, start, end, *, check_s: float = 0.25, **kw):
        super().__init__(side, qty, start, end, **kw)
        self.check = int(check_s * NS)
        self.cl = None

    def begin(self):
        self.step("check")

    def mine(self):
        return next((o for o in self.ctx.orders if o.cl_ord_id == self.cl), None)

    def step(self, tag):
        if self.done:
            return
        best = self.ctx.book.best(self.side)
        o = self.mine()
        if best is not None:
            rest = self.Q - self.filled
            if o is None and rest > 0 and self._open_qty(self.side) == 0:
                self.cl = self.ctx.submit(self.side, rest, price=best[0], tag="passive")
                self._note("passive", self.cl, rest, best[0])
            elif o is not None and o.status == "live" and not o.cancel_pending and o.replace_pending is None \
                    and o.price != best[0] and o.leaves > 0:
                self.cl = self.ctx.replace(o.cl_ord_id, best[0], o.leaves)
                self._note("reprice", self.cl, o.leaves, best[0])
        self.ctx.set_timer(self.check, "check")

    def finish(self):
        Execution.finish(self)
        self.ctx.set_timer(1_000_000, "cross")  # after the cancel is acknowledged

    def on_timer(self, t, tag):
        if tag == "cross":
            rest = self.Q - self.filled - self._open_qty(self.side)
            if rest > 0:
                self.take(rest, "deadline")
            elif self._open_qty(self.side) > 0:
                self.ctx.set_timer(1_000_000, "cross")
            return
        super().on_timer(t, tag)


class AvellanedaStoikov(_Base):
    """Market maker: `gamma` (1/tick), `k` (1/tick), `sigma` (ticks/√s, or None = estimated online from the local
    mid), rolling horizon `tau_s`; `q_max` lots of inventory per side; requotes every `requote_s` and after fills.
    Stops quoting and flattens with IOC orders at `end`."""

    name = "avellaneda_stoikov"

    def __init__(self, start, end, *, gamma=0.1, k=1.5, sigma=None, tau_s=60.0, lot=100, q_max=5,
                 requote_s=0.5, tick=TICK):
        self.start, self.end = int(start), int(end)
        self.g, self.k, self.sigma, self.tau = gamma, k, sigma, tau_s
        self.lot, self.qmax, self.requote, self.tick = lot, q_max, int(requote_s * NS), tick
        self.quotes = {"B": None, "S": None}
        self.var, self.last_mid, self.last_t = None, None, None
        self.active = False

    def on_start(self, ctx):
        super().on_start(ctx)
        ctx.set_timer(max(0, self.start - ctx.now_ns), "start")
        ctx.set_timer(max(0, self.end - ctx.now_ns), "end")

    def on_market_data(self, m):
        mid, t = self.ctx.book.mid(), self.ctx.now_ns
        if mid is None:
            return
        if self.last_mid is not None and t > self.last_t:
            dt = (t - self.last_t) / NS
            r2 = ((mid - self.last_mid) / self.tick) ** 2 / max(dt, 1e-3)
            w = min(1.0, dt / 60.0)
            self.var = r2 if self.var is None else (1 - w) * self.var + w * r2
        self.last_mid, self.last_t = mid, t

    def sig2(self):
        if self.sigma is not None:
            return self.sigma ** 2
        return 0.16 if self.var is None else min(max(self.var, 0.0025), 25.0)

    def on_execution_report(self, r):
        if r.kind == "fill" and self.active:
            self.quote()

    def on_timer(self, t, tag):
        if tag == "start":
            self.active = True
            self.quote()
        elif tag == "requote" and self.active:
            self.quote()
        elif tag == "end":
            self.active = False
            for o in self.ctx.orders:
                if not o.cancel_pending:
                    self.ctx.cancel(o.cl_ord_id)
            self.ctx.set_timer(1_000_000, "flatten")
        elif tag == "flatten":
            q = self.ctx.position.qty
            if q != 0 and not self._open_qty():
                side = "S" if q > 0 else "B"
                opp = self.ctx.book.best(_opp(side))
                if opp:
                    px = opp[0] + _sgn(side) * 2 * self.tick
                    cl = self.ctx.submit(side, abs(q), price=max(px, self.tick), tif="IOC", tag="flatten")
                    self._note("flatten", cl, abs(q), px)
            if q != 0:
                self.ctx.set_timer(100_000_000, "flatten")

    def quote(self):
        c = self.ctx
        if self.active:
            c.set_timer(self.requote, "requote")
        bid, ask = c.book.best("B"), c.book.best("S")
        if bid is None or ask is None:
            return
        s = (bid[0] + ask[0]) / 2 / self.tick
        q = c.position.qty / self.lot
        s2 = self.sig2()
        r = s - q * self.g * s2 * self.tau
        d = self.g * s2 * self.tau / 2 + math.log(1 + self.g / self.k) / self.g
        want = {"B": math.floor(r - d) * self.tick, "S": math.ceil(r + d) * self.tick}
        want["B"] = min(want["B"], ask[0] - self.tick)
        want["S"] = max(want["S"], bid[0] + self.tick)
        allow = {"B": q < self.qmax, "S": q > -self.qmax}
        for side in ("B", "S"):
            o = next((x for x in c.orders if x.cl_ord_id == self.quotes[side]), None)
            if not allow[side]:
                if o is not None and not o.cancel_pending:
                    c.cancel(o.cl_ord_id)
                continue
            if o is None:
                if self._open_qty(side) == 0:
                    cl = c.submit(side, self.lot, price=want[side], post_only=True, tag="quote")
                    self.quotes[side] = cl
                    self._note("quote", cl, self.lot, want[side])
            elif o.status == "live" and not o.cancel_pending and o.replace_pending is None and o.price != want[side]:
                cl = c.replace(o.cl_ord_id, want[side], o.leaves)
                self.quotes[side] = cl
                self._note("requote", cl, o.leaves, want[side])


class ImbalanceTaker(_Base):
    """Takes `lot` when the L1 imbalance exceeds `theta` in absolute value, holds `hold_s`, exits with IOC; one
    position at a time, `cooldown_s` between entries. Active in [start, end]."""

    name = "imbalance_taker"

    def __init__(self, start, end, *, theta=0.6, hold_s=5.0, cooldown_s=2.0, lot=100, tick=TICK):
        self.start, self.end = int(start), int(end)
        self.theta, self.hold, self.cool = theta, int(hold_s * NS), int(cooldown_s * NS)
        self.lot, self.tick = lot, tick
        self.next_ok = 0
        self.in_trade = False

    def on_start(self, ctx):
        super().on_start(ctx)
        self.next_ok = self.start

    def _signal(self):
        bid, ask = self.ctx.book.best("B"), self.ctx.book.best("S")
        if bid is None or ask is None or bid[1] + ask[1] == 0:
            return 0.0, bid, ask
        return (bid[1] - ask[1]) / (bid[1] + ask[1]), bid, ask

    def on_market_data(self, m):
        t = self.ctx.now_ns
        if self.in_trade or t < self.next_ok or t >= self.end or self._open_qty() or self.ctx.position.qty:
            return
        i, bid, ask = self._signal()
        if abs(i) < self.theta:
            return
        side = "B" if i > 0 else "S"
        px = ask[0] if side == "B" else bid[0]
        cl = self.ctx.submit(side, self.lot, price=px, tif="IOC", tag="entry")
        self._note("entry", cl, self.lot, px)
        self.in_trade = True
        self.ctx.set_timer(self.hold, "exit")

    def on_timer(self, t, tag):
        if tag != "exit":
            return
        q = self.ctx.position.qty
        if q != 0 and not self._open_qty():
            side = "S" if q > 0 else "B"
            opp = self.ctx.book.best(_opp(side))
            if opp is not None:
                px = opp[0] + _sgn(side) * 2 * self.tick
                cl = self.ctx.submit(side, abs(q), price=max(px, self.tick), tif="IOC", tag="exit")
                self._note("exit", cl, abs(q), px)
        if q != 0 or self._open_qty():
            self.ctx.set_timer(100_000_000, "exit")
        else:
            self.in_trade = False
            self.next_ok = self.ctx.now_ns + self.cool


REFERENCE = {c.name: c for c in (TWAP, VWAP, POV, PassiveThenAggressive, AlmgrenChriss, AvellanedaStoikov,
                                  ImbalanceTaker)}
EXECUTION = ("twap", "vwap", "pov", "passive_aggressive", "almgren_chriss")
