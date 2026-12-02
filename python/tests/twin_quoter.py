"""Python twin of `mscl_kernel::testkit::TwinQuoter` (crates/mscl-kernel/src/testkit.rs).

The logic must stay identical, statement for statement. A Rust run and a Python run then give bitwise-identical
simulation hashes, which checks the bindings end to end (test_bindings.py::test_twin_equivalence).
"""


def below(w: int, n: int) -> int:
    return (w * n) >> 64


class TwinQuoter:
    def __init__(self, center: int = 1_000_000, tick: int = 100):
        self.center = center
        self.tick = tick
        self.pending = []  # [cl, side, price, leaves]
        self.open = []

    def _word(self) -> int:
        return int(self.ctx.rng.bit_generator.random_raw())

    @staticmethod
    def _take(v, cl):
        for i, o in enumerate(v):
            if o[0] == cl:
                return v.pop(i)
        return None

    def on_start(self, ctx):
        self.ctx = ctx
        ctx.set_timer(1_000_000, "q")

    def on_trade(self, t):
        w = self._word()
        if below(w, 100) < 30:
            side = "B" if w >> 63 == 0 else "S"
            b = self.ctx.book.best("S" if side == "B" else "B")
            if b is not None:
                px, q = b
                qty = min(q, 300)
                cl = self.ctx.submit(side, qty, price=px, tif="IOC")
                self.pending.append([cl, side, px, qty])

    def on_timer(self, t_ns, tag):
        ctx = self.ctx
        w = self._word()
        side = "B" if w >> 63 == 0 else "S"
        a = w % 8
        if a <= 2:
            k = below(w, 5) - 1
            b = ctx.book.best(side) or ctx.book.best("S" if side == "B" else "B")
            r = b[0] if b is not None else self.center
            px = max(r - k * self.tick if side == "B" else r + k * self.tick, self.tick)
            qty = 1 + (w >> 8) % 300
            cl = ctx.submit(side, qty, price=px)
            self.pending.append([cl, side, px, qty])
        elif a == 3:
            if self.open:
                ctx.cancel(self.open[0][0])
        elif a == 4:
            if self.open:
                o = self.open[-1]
                qty = 1 + (w >> 16) % 300
                n = ctx.replace(o[0], o[2], qty)
                self.pending.append([n, o[1], o[2], qty])
        elif a == 5:
            if self.open:
                o = self.open[-1]
                ctx.modify_qty_down(o[0], o[3] // 2)
        elif a == 6:
            ctx.mass_cancel()
        else:
            qty = 1 + (w >> 8) % 100
            cl = ctx.submit(side, qty, type="MARKET")
            self.pending.append([cl, side, 0, qty])
        ctx.set_timer(100_000 + (w >> 20) % 2_000_000, "q")

    def on_execution_report(self, r):
        k = r.kind
        if k == "ack":
            o = self._take(self.pending, r.cl_ord_id)
            if o is not None:
                self.open.append(o)
        elif k == "fill":
            for i, o in enumerate(self.open):
                if o[0] == r.cl_ord_id:
                    if r.leaves == 0:
                        self.open.pop(i)
                    else:
                        o[3] = r.leaves
                    break
        elif k == "cancel_ack":
            for i, o in enumerate(self.open):
                if o[0] == r.cl_ord_id:
                    if r.qty >= o[3]:
                        self.open.pop(i)
                    else:
                        o[3] -= r.qty
                    break
        elif k in ("expired", "reject"):
            self._take(self.open, r.cl_ord_id)
            self._take(self.pending, r.cl_ord_id)
        elif k == "replace_ack":
            self._take(self.open, r.cl_ord_id)
            o = self._take(self.pending, r.new_cl_ord_id)
            if o is not None:
                self.open.append(o)
        elif k == "cancel_reject" and r.new_cl_ord_id is not None:
            self._take(self.pending, r.new_cl_ord_id)
