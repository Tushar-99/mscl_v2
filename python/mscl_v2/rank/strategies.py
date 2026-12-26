"""The fixed set of execution strategies of the ranking study (`reports/ranking_protocol.md` §3).

One parent order: side "B" or "S", Q shares, window [start, end]. Every strategy finishes at `end`: it cancels what
rests and crosses the remainder with marketable IOC children (at most `through` ticks beyond the opposite best),
retried every 0.2 s while shares are left. Shares never executed are charged at the mid at `end` (opportunity cost,
`mscl_v2.execution.parent_metrics`).

Aggressive (marketable children only):
  immediate      the whole order at `start`, retried every second until done
  twap_6 / _30 / _180   TWAP on 6, 30 or 180 slices (5 min, 1 min, 10 s for 30 minutes)
  ac_3           Almgren-Chriss holdings with urgency kappa*T = 3 on 30 slices (front-loaded)
  pov_3          3 % of the volume printed by others, checked every second
Passive and hybrid (a resting slice, plus marketable catch-up):
  passive_end    the whole remainder rests at the same-side best, repriced; crossed at `end` (existing reference)
  hyb_join       a slice at the same-side best holding the linear schedule's shares up to 10 % of the window ahead;
                 when executed shares fall behind the schedule lagged by 3 min, the slice is cancelled and the
                 shortfall to that lagged schedule is crossed
  hyb_tight      as hyb_join with a slice of 2 % of the window ahead and a lag of 30 s
  hyb_behind     as hyb_join, one tick behind the best
  hyb_improve    as hyb_join, one tick inside the spread when the spread is at least two ticks
  hyb_imb        as hyb_join; when the L1 imbalance points against the order (signed imbalance > 0.5: a buy facing
                 a bid queue much larger than the ask queue), the slice's shares are crossed at once
  hyb_ac         as hyb_join on the Almgren-Chriss schedule with kappa*T = 3 (front-loaded)

The resting slice holds at least one lot and at most the shares left; it is repriced when the wanted price changes and topped up (a replace, losing priority) when its size falls
below half of the wanted size. Decisions use only the strategy's own delayed view (`Context`).
"""

from __future__ import annotations

import math

from ..strategies import NS, TICK, AlmgrenChriss, Execution, PassiveThenAggressive, POV, TWAP, _opp, _sgn

MS = 1_000_000


class _Finisher(Execution):
    """Cancel at `end`, then cross what is left once nothing rests, retried every 0.2 s."""

    def finish(self):
        Execution.finish(self)
        self.ctx.set_timer(MS, "cross")

    def on_timer(self, t, tag):
        if tag == "cross":
            rest = self.Q - self.filled - self._open_qty(self.side)
            if self._open_qty(self.side) == 0 and rest > 0:
                self.take(rest, "deadline")
            if self.filled < self.Q:
                self.ctx.set_timer(200 * MS if self._open_qty(self.side) == 0 else MS, "cross")
            return
        super().on_timer(t, tag)


class Immediate(_Finisher):
    name = "immediate"

    def begin(self):
        self.step("retry")

    def step(self, tag):
        if self.done:
            return
        if self._open_qty(self.side) == 0 and self.remaining() > 0:
            self.take(self.remaining(), "now")
        if self.filled < self.Q:
            self.ctx.set_timer(NS, "retry")


class FTWAP(_Finisher, TWAP):
    """TWAP whose deadline crossing is retried (the reference TWAP crosses once)."""

    def finish(self):
        _Finisher.finish(self)


class FAC(_Finisher, AlmgrenChriss):
    def finish(self):
        _Finisher.finish(self)


class FPOV(_Finisher, POV):
    def finish(self):
        _Finisher.finish(self)


class FPassiveEnd(_Finisher, PassiveThenAggressive):
    def finish(self):
        _Finisher.finish(self)

    def on_timer(self, t, tag):
        _Finisher.on_timer(self, t, tag)


class Hybrid(_Finisher):
    """A resting slice at the wanted price; marketable catch-up to the linear schedule lagged by `lag_s`."""

    name = "hybrid"

    def __init__(self, side, qty, start, end, *, place="join", lag_s=180.0, ahead=0.1, check_s=1.0, imb=None,
                 kappa_T=0.0, **kw):
        super().__init__(side, qty, start, end, **kw)
        assert place in ("join", "behind", "improve")
        self.place, self.lag, self.ahead = place, int(lag_s * NS), ahead
        self.check, self.imb, self.kT = int(check_s * NS), imb, kappa_T
        self.cl = None

    def F(self, t) -> float:
        u = min(1.0, max(0.0, (t - self.start) / (self.end - self.start)))
        if self.kT <= 0:
            return u
        return 1.0 - math.sinh(self.kT * (1 - u)) / math.sinh(self.kT)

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
        t = self.ctx.now_ns
        if tag == "check":  # the regular clock; "recheck" is the one-off check after a cancel
            self.ctx.set_timer(self.check, "check")
        o = self.mine()
        live = o is not None and o.is_open and o.leaves > 0
        T = self.end - self.start
        target = self.Q * (self.F(t + self.ahead * T) if self.adverse() else self.F(t - self.lag))
        behind = int(round(target)) - self.filled
        if behind > 0 and behind >= min(self.lot, self.Q - self.filled):
            if live:
                if not o.cancel_pending:
                    self.ctx.cancel(o.cl_ord_id)
                self.ctx.set_timer(MS, "recheck")  # cross once the cancel is acknowledged
                return
            if self._open_qty(self.side) == 0:
                self.take(behind, "catchup")
            return
        if self._open_qty(self.side) > 0 and not live:
            return  # a child in flight
        px = self.price()
        if px is None:
            return
        want = int(round(self.Q * self.F(t + self.ahead * T))) - self.filled
        rest = self.Q - self.filled
        want = min(rest, max(want, min(self.lot, rest)))
        if want <= 0:
            return
        if not live:
            if self._open_qty(self.side) == 0:
                self.cl = self.ctx.submit(self.side, want, price=px, tag="passive")
                self._note("passive", self.cl, want, px)
        elif o.status == "live" and not o.cancel_pending and o.replace_pending is None:
            if o.price != px or 2 * o.leaves < want:
                q = max(o.leaves, want) if o.price != px else want
                self.cl = self.ctx.replace(o.cl_ord_id, px, min(q, rest))
                self._note("reprice", self.cl, min(q, rest), px)


def _hyb(**kw):
    return lambda side, qty, start, end: Hybrid(side, qty, start, end, **kw)


# name -> constructor (side, qty, start, end); the order is the protocol's
STRATEGIES = {
    "immediate": lambda side, qty, start, end: Immediate(side, qty, start, end),
    "twap_6": lambda side, qty, start, end: FTWAP(side, qty, start, end, slices=6),
    "twap_30": lambda side, qty, start, end: FTWAP(side, qty, start, end, slices=30),
    "twap_180": lambda side, qty, start, end: FTWAP(side, qty, start, end, slices=180),
    "ac_3": lambda side, qty, start, end: FAC(side, qty, start, end, slices=30, kappa_T=3.0),
    "pov_3": lambda side, qty, start, end: FPOV(side, qty, start, end, rho=0.03),
    "passive_end": lambda side, qty, start, end: FPassiveEnd(side, qty, start, end),
    "hyb_join": _hyb(),
    "hyb_tight": _hyb(lag_s=30.0, ahead=0.02),
    "hyb_behind": _hyb(place="behind"),
    "hyb_improve": _hyb(place="improve"),
    "hyb_imb": _hyb(imb=0.5),
    "hyb_ac": _hyb(kappa_T=3.0),
}
AGGRESSIVE = ("immediate", "twap_6", "twap_30", "twap_180", "ac_3", "pov_3")
