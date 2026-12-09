"""Execution metrics (`strategy_testing.md` §4.1, `mathematical_models.md` §11; Stage 8 increment 4).

Evaluation uses the true public mid (the publisher's BBO at engine time, `Simulation(record_bbo=True)`), never the
strategy's delayed view: m_t is the mid of the last BBO at or before t, undefined while a side is empty.

* `Market`: the BBO step function and the trade prints of one run.
* `parent_metrics`: one parent order (IS with opportunity cost and fees, VWAP slippage, completion, child slippage).
* `fill_metrics`: per fill: effective spread, realised spread and markouts at the horizons (in bps of the mid).
* `order_metrics`: rejection rate by reason, cancellation rate, too-late cancels, fill probability of resting
  orders (Kaplan–Meier, censored at cancel or end).
* `mm_metrics`: market making: P&L, spread capture, adverse selection, fees, inventory path.
* `accounting_series`: position, cash and marked P&L on a time grid (run record).
"""

from __future__ import annotations

import numpy as np

HORIZONS = (0.1, 1.0, 10.0, 60.0)
NS = 1_000_000_000


class Market:
    def __init__(self, bbo: dict, trades: dict | None = None):
        self.t = np.asarray(bbo["ts"], dtype=np.int64)
        bid = np.array([np.nan if x is None else x for x in bbo["bid"]], dtype=float)
        ask = np.array([np.nan if x is None else x for x in bbo["ask"]], dtype=float)
        self.mid_v = (bid + ask) / 2
        self.bid, self.ask = bid, ask
        tr = trades or {"ts": [], "price": [], "qty": []}
        self.tr_t = np.asarray(tr["ts"], dtype=np.int64)
        self.tr_p = np.asarray(tr["price"], dtype=float)
        self.tr_q = np.asarray(tr["qty"], dtype=float)

    @classmethod
    def of(cls, sim):
        return cls(sim.bbo_series(), sim.trade_series())

    def mid(self, t):
        """Mid at time(s) t (NaN before the first BBO or while a side is empty)."""
        t = np.asarray(t, dtype=np.int64)
        i = np.searchsorted(self.t, t, side="right") - 1
        out = np.where(i >= 0, self.mid_v[np.clip(i, 0, None)], np.nan)
        return out

    def vwap(self, t0, t1, exclude=None):
        """Volume-weighted price of the prints in [t0, t1]; `exclude`: (prices, qtys) of own fills to remove once."""
        w = (self.tr_t >= t0) & (self.tr_t <= t1)
        v, pv = self.tr_q[w].sum(), (self.tr_p[w] * self.tr_q[w]).sum()
        if exclude is not None:
            p, q = exclude
            v, pv = v - np.sum(q), pv - np.sum(np.asarray(p) * np.asarray(q))
        return pv / v if v > 0 else np.nan


def _fills_in(fills, cls=None, tags=None):
    return [f for f in fills if (cls is None or f["cl_ord_id"] in cls)]


def parent_metrics(fills, side: str, Q: int, t_d: int, t_end: int, mkt: Market, decisions=None) -> dict:
    """One parent order. `fills`: `Simulation.fills(owner)` (all its fills, ε-signed by side); `decisions`: the
    strategy's records (child decision times), for slippage vs the mid at each child's decision."""
    eps = 1 if side == "B" else -1
    f = [x for x in fills if x["side"] == side]
    q = np.array([x["qty"] for x in f], dtype=float)
    p = np.array([x["price"] for x in f], dtype=float)
    fee = float(sum(x["fee"] for x in f))
    m0 = float(mkt.mid(t_d))
    mT = float(mkt.mid(t_end))
    ex = q.sum()
    out = {"side": side, "Q": Q, "executed": ex, "completion": ex / Q if Q else np.nan, "arrival_mid": m0,
           "end_mid": mT, "n_fills": len(f), "fees": fee}
    if ex > 0:
        pbar = float((p * q).sum() / ex)
        out["avg_price"] = pbar
        is_exec = eps * (pbar - m0) / m0 * 1e4 * ex / Q
    else:
        out["avg_price"] = np.nan
        is_exec = 0.0
    opp = eps * (mT - m0) / m0 * 1e4 * (Q - ex) / Q
    fee_bps = fee / (m0 * Q) * 1e4 if Q else 0.0
    out["is_bps"] = is_exec + opp + fee_bps
    out["is_exec_bps"], out["is_opportunity_bps"], out["is_fee_bps"] = is_exec, opp, fee_bps
    vw = mkt.vwap(t_d, t_end, exclude=(p, q))
    out["market_vwap"] = vw
    out["vwap_slippage_bps"] = eps * (out["avg_price"] - vw) / vw * 1e4 if ex > 0 and np.isfinite(vw) else np.nan
    if decisions:
        dec = {d["cl"]: d for d in decisions if d.get("cl") is not None}
        sl = []
        for x in f:
            d = dec.get(x["cl_ord_id"])
            if d is not None:
                md = float(mkt.mid(d["t"]))
                if np.isfinite(md):
                    sl.append(eps * (x["price"] - md) / md * 1e4 * x["qty"])
        out["child_slippage_bps"] = float(np.sum(sl) / ex) if ex > 0 and sl else np.nan
    return out


def fill_metrics(fills, mkt: Market, horizons=HORIZONS) -> dict:
    """Per-fill effective spread 2ε(P − m_t), realised spread 2ε(P − m_{t+h}) and markout ε(m_{t+h} − P), in bps of
    m_t, quantity-weighted means; by liquidity flag as well."""
    if not fills:
        return {"n": 0}
    eps = np.array([1 if x["side"] == "B" else -1 for x in fills], dtype=float)
    p = np.array([x["price"] for x in fills], dtype=float)
    q = np.array([x["qty"] for x in fills], dtype=float)
    t = np.array([x["engine_ts"] for x in fills], dtype=np.int64)
    liq = np.array([x["liquidity"] for x in fills])
    m = mkt.mid(t)
    out = {"n": len(fills), "qty": float(q.sum())}

    def wmean(v, w):
        ok = np.isfinite(v)
        return float(np.sum(v[ok] * w[ok]) / np.sum(w[ok])) if ok.any() else np.nan

    eff = 2 * eps * (p - m) / m * 1e4
    out["effective_spread_bps"] = wmean(eff, q)
    for h in horizons:
        mh = mkt.mid(t + int(h * NS))
        out[f"markout_{h:g}s_bps"] = wmean(eps * (mh - p) / m * 1e4, q)
        out[f"realised_spread_{h:g}s_bps"] = wmean(2 * eps * (p - mh) / m * 1e4, q)
    for flag in ("add", "remove", "hidden_add"):
        w = liq == flag
        if w.any():
            out[f"{flag}_qty"] = float(q[w].sum())
            out[f"{flag}_effective_spread_bps"] = wmean(eff[w], q[w])
    return out


def km_fill_probability(durations, filled, horizons):
    """Kaplan–Meier P(T₁ ≤ h): `durations` to first fill (filled) or to censoring (not filled), in seconds."""
    d = np.asarray(durations, float)
    e = np.asarray(filled, bool)
    order = np.argsort(d, kind="stable")
    d, e = d[order], e[order]
    s, n = 1.0, len(d)
    times, surv = [], []
    i = 0
    while i < len(d):
        j = i
        while j < len(d) and d[j] == d[i]:
            j += 1
        k = e[i:j].sum()
        if k:
            s *= 1 - k / n
        times.append(d[i])
        surv.append(s)
        n -= j - i
        i = j
    times, surv = np.array(times), np.array(surv)
    out = {}
    for h in horizons:
        w = times <= h
        out[h] = float(1 - (surv[w][-1] if w.any() else 1.0))
    return out


RESTING_TAGS = ("passive", "quote")


def order_metrics(orders, fills, t_end: int, horizons=HORIZONS, resting_tags=RESTING_TAGS) -> dict:
    """`orders`: `Simulation.orders(owner)`; `fills`: `Simulation.fills(owner)`. Fill probability is computed for
    resting orders, recognised by their tag (`submit(tag=…)`; replacements inherit it)."""
    n = len(orders)
    out = {"orders": n}
    if not n:
        return out
    st = {}
    for o in orders:
        st[o.status] = st.get(o.status, 0) + 1
    out["status"] = st
    rej = {}
    for o in orders:
        if o.status in ("rejected", "risk_rejected"):
            key = f"{o.status}:{o.reason}"
            rej[key] = rej.get(key, 0) + 1
    out["rejects"] = rej
    out["reject_rate"] = sum(rej.values()) / n
    out["cancel_rate"] = st.get("cancelled", 0) / n
    first = {}
    for f in fills:
        first.setdefault(f["cl_ord_id"], f["t"])
    # resting orders: a chain of replacements counts as one order, from the first sending to its first fill; chains
    # without a fill are censored at t_end (cancel times are not in the order record, so this is a lower bound on
    # the fill probability of cancelled chains)
    by_cl = {o.cl_ord_id: o for o in orders}

    def root(o):
        while o.replaces is not None and o.replaces in by_cl:
            o = by_cl[o.replaces]
        return o

    chains = {}
    for o in orders:
        if o.tag in resting_tags and o.status not in ("rejected", "risk_rejected"):
            chains.setdefault(root(o).cl_ord_id, []).append(o)
    dur, ev = [], []
    for r, members in chains.items():
        t_send = by_cl[r].sent_ns
        fills_t = [first[o.cl_ord_id] for o in members if o.cl_ord_id in first]
        if fills_t:
            dur.append((min(fills_t) - t_send) / NS)
            ev.append(True)
        else:
            dur.append((t_end - t_send) / NS)
            ev.append(False)
    if dur:
        out["fill_probability"] = {f"{h:g}s": v for h, v in km_fill_probability(dur, ev, horizons).items()}
        out["n_limit_orders"] = len(dur)
    return out


def mm_metrics(fills, mkt: Market, t_end: int, h_adverse: float = 10.0) -> dict:
    """Market making P&L = spread capture + adverse selection (mid move to h) + inventory mark after h − fees."""
    if not fills:
        return {"n": 0, "pnl": 0.0}
    eps = np.array([1 if x["side"] == "B" else -1 for x in fills], dtype=float)
    p = np.array([x["price"] for x in fills], dtype=float)
    q = np.array([x["qty"] for x in fills], dtype=float)
    t = np.array([x["engine_ts"] for x in fills], dtype=np.int64)
    fee = float(sum(x["fee"] for x in fills))
    m = mkt.mid(t)
    mh = mkt.mid(np.minimum(t + int(h_adverse * NS), t_end))
    mT = float(mkt.mid(t_end))
    inv = np.cumsum(eps * q)
    cash = -np.sum(eps * q * p)
    pnl = cash + inv[-1] * mT - fee
    capture = float(np.nansum(eps * (m - p) * q))
    adverse = float(np.nansum(eps * (mh - m) * q))
    return {"n": len(fills), "pnl": float(pnl), "spread_capture": capture, "adverse_selection": adverse,
            "inventory_mark": float(pnl + fee - capture - adverse), "fees": fee, "final_inventory": float(inv[-1]),
            "max_abs_inventory": float(np.max(np.abs(inv))), "volume": float(q.sum())}


def accounting_series(fills, mkt: Market, t0: int, t1: int, step_ns: int = NS) -> dict:
    """Position, cash (price units) and marked P&L on a grid t0, t0 + step, …, t1 (run record)."""
    grid = np.arange(t0, t1 + 1, step_ns, dtype=np.int64)
    ft = np.array([x["engine_ts"] for x in fills], dtype=np.int64)
    dq = np.array([(1 if x["side"] == "B" else -1) * x["qty"] for x in fills], dtype=float)
    dc = np.array([-(1 if x["side"] == "B" else -1) * x["qty"] * x["price"] - x["fee"] for x in fills], dtype=float)
    k = np.searchsorted(ft, grid, side="right")
    pos = np.concatenate([[0.0], np.cumsum(dq)])[k]
    cash = np.concatenate([[0.0], np.cumsum(dc)])[k]
    mid = mkt.mid(grid)
    return {"t": grid, "position": pos, "cash": cash, "pnl": cash + pos * mid}


def write_accounting(path, series: dict) -> None:
    import pyarrow as pa
    import pyarrow.ipc as ipc
    tbl = pa.table({k: pa.array(np.asarray(v)) for k, v in series.items()})
    with ipc.new_file(str(path), tbl.schema) as w:
        w.write_table(tbl)
