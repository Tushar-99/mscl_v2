"""Pure-Python reference matching engine (the oracle of differential tests, `software_architecture.md` §10).

Written from `matching_engine_specification.md` and the event contract below, not from the Rust code. It favours
clarity over speed: plain dicts and lists, linear scans. Given the same profile and the same JSONL stream of timed
inbound messages it must emit exactly the same outbound envelopes as the Rust engine (`mscl-run`).

Event contract (shared with the Rust engine):
  new order  -> Reject | Ack, then per match [MdExecute|MdHiddenTrade, Fill(resting), Fill(aggressor),
                optional reserve-refresh MdAdd], then MdAdd (rests) | Expired (IOC / market remainder / no liquidity)
  cancel / expiry -> private report first, then MdDelete (or MdReduce for a partial cancel)
  replace    -> MdDelete(old, if it was displayed), ReplaceAck, then matching / resting of the new order (no Ack)
Priority: price, then class (ELO-displayed, displayed, non-displayed), then entry sequence.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field

SEED_ID_BASE = 1 << 62
BACKGROUND_OWNER = 0
ELO, DISP, HIDDEN = 0, 1, 2          # priority classes in rank order


@dataclass
class Profile:
    tick_table: list            # [(min_price, tick), ...] sorted
    max_order_qty: int
    market_collar_bps: int
    post_only_slide: bool
    stp_mode: str               # CancelNewest | CancelOldest | CancelBoth
    track_done_ids_for_background: bool
    start_open: bool

    @staticmethod
    def from_json(path: str) -> "Profile":
        d = json.load(open(path))
        return Profile([(b["min_price"], b["tick"]) for b in d["tick_table"]], d["max_order_qty"],
                       d["market_collar_bps"], d["post_only_slide"], d["stp_mode"],
                       d["track_done_ids_for_background"], d["start_open"])

    def tick_at(self, p):
        t = self.tick_table[0][1]
        for lo, tick in self.tick_table:
            if p >= lo:
                t = tick
            else:
                break
        return t

    def on_grid(self, p):
        return p > 0 and p % self.tick_at(p) == 0

    def floor_to_tick(self, x):
        if x <= 0:
            return self.tick_table[0][1]
        return x - x % self.tick_at(x)

    def ceil_to_tick(self, x):
        if x <= 0:
            return self.tick_table[0][1]
        t = self.tick_at(x)
        c = x if x % t == 0 else x + t - x % t
        return c if self.on_grid(c) else self.ceil_to_tick(c + 1)


@dataclass
class Order:
    id: int
    owner: int
    side: str
    price: int
    disp: int
    hidden: int
    refresh: int
    cls: int
    entry: int
    stp: object

    def total(self):
        return self.disp + self.hidden


@dataclass
class RefEngine:
    profile: Profile
    orders: dict = field(default_factory=dict)          # id -> Order (live)
    levels: dict = field(default_factory=lambda: {"Buy": {}, "Sell": {}})   # side -> price -> [ [ids] x 3 ]
    done: dict = field(default_factory=dict)            # finished id -> owner
    session: str = "Continuous"
    band_lo: object = None
    band_hi: object = None
    seq: int = 0
    trade: int = 0
    entry: int = 0
    ts: int = 0
    out: list = field(default_factory=list)

    def __post_init__(self):
        self.session = "Continuous" if self.profile.start_open else "Closed"

    # ------------------------------------------------------------------ book helpers
    @staticmethod
    def opp(side):
        return "Sell" if side == "Buy" else "Buy"

    @staticmethod
    def crosses(side, limit, p):
        return p <= limit if side == "Buy" else p >= limit

    def best(self, side):
        lv = self.levels[side]
        if not lv:
            return None
        return max(lv) if side == "Buy" else min(lv)

    def prices_from_best(self, side):
        return sorted(self.levels[side], reverse=(side == "Buy"))

    def head(self, side, price):
        for q in self.levels[side][price]:
            if q:
                return q[0]
        return None

    def executable(self, side, limit):
        o = self.opp(side)
        tot = 0
        for p in self.prices_from_best(o):
            if not self.crosses(side, limit, p):
                break
            for q in self.levels[o][p]:
                tot += sum(self.orders[i].total() for i in q)
        return tot

    def insert(self, o: Order):
        lv = self.levels[o.side].setdefault(o.price, [[], [], []])
        lv[o.cls].append(o.id)
        self.orders[o.id] = o

    def remove(self, oid) -> Order:
        o = self.orders.pop(oid)
        lv = self.levels[o.side][o.price]
        lv[o.cls].remove(oid)
        if not any(lv):
            del self.levels[o.side][o.price]
        return o

    def sorted_ids(self, pred):
        return [o.id for o in sorted((o for o in self.orders.values() if pred(o)), key=lambda o: (o.entry, o.id))]

    # ------------------------------------------------------------------ events
    def emit(self, **ev):
        self.seq += 1
        self.out.append({"ts": self.ts, "seq": self.seq, "ev": ev})

    def next_entry(self):
        self.entry += 1
        return self.entry

    def mark_done(self, oid, owner):
        if owner != BACKGROUND_OWNER or self.profile.track_done_ids_for_background:
            self.done[oid] = owner

    def in_use(self, oid):
        return oid >= SEED_ID_BASE or oid in self.orders or oid in self.done

    def reject(self, oid, owner, reason):
        self.emit(kind="Reject", id=oid, owner=owner, reason=reason)

    def band_violation(self, side, p):
        if side == "Buy":
            return self.band_hi is not None and p > self.band_hi
        return self.band_lo is not None and p < self.band_lo

    def limit_price_error(self, side, p):
        if p is None or p <= 0:
            return "InvalidPrice"
        if not self.profile.on_grid(p):
            return "Tick"
        if self.band_violation(side, p):
            return "PriceBand"
        return None

    def market_limit(self, side, b):
        pr = self.profile
        delta = b * pr.market_collar_bps // 10000
        if side == "Buy":
            lim = pr.floor_to_tick(b + delta)
            if self.band_hi is not None:
                lim = min(lim, pr.floor_to_tick(self.band_hi))
        else:
            lim = pr.ceil_to_tick(b - delta)
            if self.band_lo is not None:
                lim = max(lim, pr.ceil_to_tick(self.band_lo))
        return lim

    # ------------------------------------------------------------------ public entry point
    def process(self, ts, msg) -> list:
        self.out = []
        self.ts = ts
        t = msg["type"]
        if t == "New":
            self.on_new(msg)
        elif t == "Cancel":
            self.on_cancel(msg["owner"], msg["id"])
        elif t == "ModifyQtyDown":
            self.on_modify(msg["owner"], msg["id"], msg["qty"])
        elif t == "Replace":
            self.on_replace(msg["owner"], msg["id"], msg["new_id"], msg["price"], msg["qty"])
        elif t == "MassCancel":
            for oid in self.sorted_ids(lambda o: o.owner == msg["owner"] and msg["side"] in (None, o.side)):
                self.cancel_id(oid)
        elif t == "Session":
            self.on_session(msg["cmd"])
        elif t == "SetBand":
            self.band_lo, self.band_hi = msg["lo"], msg["hi"]
        else:
            raise ValueError(t)
        return self.out

    def on_new(self, m):
        oid, owner, side, qty = m["id"], m["owner"], m["side"], m["qty"]
        if self.in_use(oid):
            return self.reject(oid, owner, "DuplicateId")
        if self.session != "Continuous":
            return self.reject(oid, owner, "Session")
        if qty == 0:
            return self.reject(oid, owner, "Size")
        if qty > self.profile.max_order_qty:
            return self.reject(oid, owner, "MaxSize")
        disp = m.get("display")
        if disp is not None and (disp == 0 or disp > qty):
            return self.reject(oid, owner, "Size")
        best_opp = self.best(self.opp(side))
        market = m.get("ord_type", "Limit") == "Market"
        if market:
            limit = None if best_opp is None else self.market_limit(side, best_opp)
        else:
            err = self.limit_price_error(side, m.get("price"))
            if err:
                return self.reject(oid, owner, err)
            limit = m["price"]
        if not market and m.get("post_only") and best_opp is not None and self.crosses(side, limit, best_opp):
            if not self.profile.post_only_slide:
                return self.reject(oid, owner, "PostOnlyWouldTake")
            slid = (self.profile.floor_to_tick(best_opp - 1) if side == "Buy"
                    else self.profile.ceil_to_tick(best_opp + 1))
            if self.crosses(side, slid, best_opp):
                return self.reject(oid, owner, "PostOnlyWouldTake")
            limit = slid
        tif = m.get("tif", "Day")
        if tif == "Fok":
            avail = 0 if limit is None else self.executable(side, limit)
            if avail < qty:
                return self.reject(oid, owner, "FokUnfillable")
        self.emit(kind="Ack", id=oid, owner=owner)
        if limit is None:
            self.emit(kind="Expired", id=oid, owner=owner, qty=qty, reason="NoLiquidity")
            self.mark_done(oid, owner)
            return
        rem, stopped = self.match(oid, owner, side, limit, qty, m.get("stp"))
        if stopped or rem == 0:
            self.mark_done(oid, owner)
            return
        if market:
            self.emit(kind="Expired", id=oid, owner=owner, qty=rem, reason="MarketRemainder")
            self.mark_done(oid, owner)
            return
        if tif != "Day":
            self.emit(kind="Expired", id=oid, owner=owner, qty=rem, reason="Ioc")
            self.mark_done(oid, owner)
            return
        cls = HIDDEN if m.get("non_displayed") else (ELO if m.get("elo") else DISP)
        reserve = disp if (disp is not None and disp < qty) else None
        self.rest(oid, owner, side, limit, rem, reserve, cls, m.get("stp"))

    def rest(self, oid, owner, side, price, rem, reserve, cls, stp):
        if cls == HIDDEN:
            d, h, r = 0, rem, 0
        elif reserve is not None:
            d = min(reserve, rem)
            d, h, r = d, rem - d, reserve
        else:
            d, h, r = rem, 0, 0
        self.insert(Order(oid, owner, side, price, d, h, r, cls, self.next_entry(), stp))
        if d > 0:
            self.emit(kind="MdAdd", id=oid, side=side, price=price, qty=d)

    def match(self, aid, aowner, side, limit, rem, astp):
        """Returns (remaining, stopped_by_stp)."""
        o = self.opp(side)
        while rem > 0:
            px = self.best(o)
            if px is None or not self.crosses(side, limit, px):
                break
            while rem > 0 and px in self.levels[o]:
                rid = self.head(o, px)
                r = self.orders[rid]
                if astp is not None and astp == r.stp:
                    mode = self.profile.stp_mode
                    if mode == "CancelOldest":
                        self.expire_resting(rid, "Stp")
                        continue
                    if mode == "CancelBoth":
                        self.expire_resting(rid, "Stp")
                    self.emit(kind="Expired", id=aid, owner=aowner, qty=rem, reason="Stp")
                    return 0, True
                displayed = r.cls != HIDDEN
                avail = r.disp if displayed else r.hidden
                q = min(rem, avail)
                self.trade += 1
                d0, h0 = r.disp, r.hidden
                if displayed:
                    self.emit(kind="MdExecute", id=rid, side=o, price=px, qty=q, trade=self.trade)
                    r.disp -= q
                else:
                    self.emit(kind="MdHiddenTrade", side=o, price=px, qty=q, trade=self.trade)
                    r.hidden -= q
                leaves = r.total()
                self.emit(kind="Fill", id=rid, owner=r.owner, trade=self.trade, price=px, qty=q, leaves=leaves,
                          liq="Add" if displayed else "HiddenAdd")
                rem -= q
                self.emit(kind="Fill", id=aid, owner=aowner, trade=self.trade, price=px, qty=q, leaves=rem,
                          liq="Remove")
                if leaves == 0:
                    self.remove(rid)
                    self.mark_done(rid, r.owner)
                elif displayed and d0 == q and h0 > 0:
                    amt = min(r.refresh, r.hidden)
                    r.hidden -= amt
                    r.disp += amt
                    q_list = self.levels[o][px][r.cls]
                    q_list.remove(rid)
                    q_list.append(rid)
                    r.entry = self.next_entry()
                    self.emit(kind="MdAdd", id=rid, side=o, price=px, qty=amt)
        return rem, False

    def expire_resting(self, oid, reason):
        r = self.remove(oid)
        self.emit(kind="Expired", id=r.id, owner=r.owner, qty=r.total(), reason=reason)
        if r.disp > 0:
            self.emit(kind="MdDelete", id=r.id, side=r.side, price=r.price)
        self.mark_done(r.id, r.owner)

    def owned(self, owner, oid):
        o = self.orders.get(oid)
        if o is not None:
            return (oid, None) if o.owner == owner else (None, "Unknown")
        return None, ("TooLate" if self.done.get(oid) == owner else "Unknown")

    def cancel_id(self, oid):
        r = self.remove(oid)
        self.emit(kind="CancelAck", id=r.id, owner=r.owner, qty=r.total())
        if r.disp > 0:
            self.emit(kind="MdDelete", id=r.id, side=r.side, price=r.price)
        self.mark_done(r.id, r.owner)

    def on_cancel(self, owner, oid):
        ok, why = self.owned(owner, oid)
        if ok is None:
            return self.emit(kind="CancelReject", id=oid, owner=owner, reason=why)
        self.cancel_id(oid)

    def on_modify(self, owner, oid, qty):
        ok, why = self.owned(owner, oid)
        if ok is None:
            return self.emit(kind="CancelReject", id=oid, owner=owner, reason=why)
        if qty == 0:
            return self.cancel_id(oid)
        r = self.orders[oid]
        total = r.total()
        if qty >= total:
            return self.emit(kind="CancelReject", id=oid, owner=owner, reason="InvalidQty")
        cut = total - qty
        h = min(r.hidden, cut)
        d = cut - h
        r.hidden -= h
        r.disp -= d
        self.emit(kind="CancelAck", id=oid, owner=owner, qty=cut)
        if d > 0:
            self.emit(kind="MdReduce", id=oid, side=r.side, price=r.price, qty=d)

    def on_replace(self, owner, oid, new_id, price, qty):
        ok, why = self.owned(owner, oid)
        if ok is None:
            return self.emit(kind="CancelReject", id=oid, owner=owner, reason=why)
        if self.in_use(new_id):
            return self.reject(new_id, owner, "DuplicateId")
        if self.session != "Continuous":
            return self.reject(new_id, owner, "Session")
        if qty == 0:
            return self.reject(new_id, owner, "Size")
        if qty > self.profile.max_order_qty:
            return self.reject(new_id, owner, "MaxSize")
        side = self.orders[oid].side
        err = self.limit_price_error(side, price)
        if err:
            return self.reject(new_id, owner, err)
        old = self.remove(oid)
        if old.disp > 0:
            self.emit(kind="MdDelete", id=old.id, side=old.side, price=old.price)
        self.mark_done(old.id, owner)
        self.emit(kind="ReplaceAck", id=oid, new_id=new_id, owner=owner)
        rem, stopped = self.match(new_id, owner, side, price, qty, old.stp)
        if stopped or rem == 0:
            self.mark_done(new_id, owner)
            return
        reserve = old.refresh if 0 < old.refresh < qty else None
        self.rest(new_id, owner, side, price, rem, reserve, old.cls, old.stp)

    def on_session(self, cmd):
        s = self.session
        if s == "Closed" and cmd == "Open":
            nxt = "Continuous"
        elif s == "Continuous" and cmd == "Halt":
            nxt = "Halted"
        elif s == "Halted" and cmd == "Resume":
            nxt = "Continuous"
        elif s in ("Continuous", "Halted") and cmd == "Close":
            for oid in self.sorted_ids(lambda o: True):
                self.expire_resting(oid, "SessionClose")
            nxt = "Closed"
        else:
            return
        self.session = nxt
        self.emit(kind="MdSession", state=nxt)


def run_jsonl(profile_path: str, stream_lines):
    """Yield output envelopes (dicts) for a JSONL stream of {"ts":..., "msg": {...}}."""
    eng = RefEngine(Profile.from_json(profile_path))
    for line in stream_lines:
        if not line.strip():
            continue
        m = json.loads(line)
        yield from eng.process(m["ts"], m["msg"])


if __name__ == "__main__":
    import sys
    prof = sys.argv[1] if len(sys.argv) > 1 else "configs/profiles/nasdaq_equity.json"
    for env in run_jsonl(prof, sys.stdin):
        sys.stdout.write(json.dumps(env, separators=(",", ":")) + "\n")
