"""Transformer arm of the ranking study: the transformer event generator (`baselines/neural_tf.py`, the stronger
neural baseline of the paper) drives the same exchange engine, latency model and tactic code as every other arm, so
that only the order flow differs. The generator's flow enters through the external background (`ext.rs`): each
drawn event (wait, type, ticks from the same-side best, size) is applied with the semantics of the generator's own
book; every event of the tactic that reaches the book is fed back to the generator as a token (closed loop), and the
pending draw is discarded and drawn again.

Per Part A entry (`place.entries`), the run starts from the real book at the entry (displayed orders in time
priority, from the replay with `Simulation.book_orders`) and the generator's context is the last real events before
the entry (up to its 512-event window); the 30-s and 10-min mid averages start from their real values. Each run
draws its random numbers from a counter-based stream keyed by (seed, entry) and the event count, so tactics share
random numbers until their paths differ (common random numbers, as in the other arms). Sampling is by inverse CDF
of each factor's softmax with these numbers.

    python -m mscl_v2.rank.neural_arm snap SYM DAY OUT.npz        # CPU, needs the replay data and flow tables
    python -m mscl_v2.rank.neural_arm run SYM DAY SNAP.npz OUT.json [SLOTS] [SEEDS]   # GPU
"""

from __future__ import annotations

import json
import math
import os
import sys
import time
from pathlib import Path

import numpy as np

from . import place as P

NS = 1_000_000_000
MS = 1_000_000
ARM = os.environ.get("TFX_ARM", "tfx")


# ------------------------------------------------------------------------------------------------------- snapshot
def _ema_states(ts, bid, ask, idx):
    """Mid averages (30 s, 10 min) and the last mid after the first idx[k] events, as `neural.feats` builds them."""
    out = np.zeros((len(idx), 3))
    a1 = a2 = last = 0.0
    j = 0
    order = np.argsort(idx)
    for k in order:
        n = idx[k]
        while j < n:
            ok = bid[j] > 0 and ask[j] > 0
            m = (bid[j] + ask[j]) / 200.0 if ok else last
            if j == 0:
                a1 = a2 = last = m
            dt = (ts[j] - ts[j - 1]) * 1e-9 if j else 0.0
            a1 += (last - a1) * (1 - math.exp(-dt / 30.0))
            a2 += (last - a2) * (1 - math.exp(-dt / 600.0))
            last = m
            j += 1
        out[k] = (a1, a2, last)
    return out


def snap(sym, day, out):
    """Per entry: the displayed book (from the replay at the entry time), the number of exported real events before
    it (the generator's context ends there) and the mid averages after them."""
    from ..bench.tables import load_unit
    from ..exp.common import real_stem
    from ..baselines.neural import T0, T1
    ts_e = P.entries(sym, day)
    u = load_unit(real_stem(sym, day), parts=("flow",))
    f = u.flow
    w = np.isin(f["kind"], (1, 2, 4)) & (f["side"] != 0) & (f["ts"] >= T0) & (f["ts"] < T1)
    ts = np.asarray(f["ts"])[w].astype(np.int64)
    bid = np.nan_to_num(np.asarray(f["bid"], float)[w], nan=0.0)
    ask = np.nan_to_num(np.asarray(f["ask"], float)[w], nan=0.0)
    idx = np.searchsorted(ts, np.asarray(ts_e), side="left")
    ema = _ema_states(ts, bid, ask, idx)
    sim = P.base_sim("real", sym, day)
    books, starts = [], [0]
    for t_e in ts_e:
        sim.warm_advance(t_e)
        b = sim.book_orders()
        books += b
        starts.append(len(books))
    arr = np.asarray(books, dtype=np.int64).reshape(-1, 3)
    np.savez_compressed(out, entries=np.asarray(ts_e, np.int64), idx=idx.astype(np.int64), ema=ema, book=arr,
             starts=np.asarray(starts, np.int64))
    print(sym, day, "entries", len(ts_e), "orders", len(arr), flush=True)


# ----------------------------------------------------------------------------------------------------- generator
def _mix(x):
    """SplitMix64 finaliser on uint64 arrays."""
    x = (x + np.uint64(0x9E3779B97F4A7C15))
    x = (x ^ (x >> np.uint64(30))) * np.uint64(0xBF58476D1CE4E5B9)
    x = (x ^ (x >> np.uint64(27))) * np.uint64(0x94D049BB133111EB)
    return x ^ (x >> np.uint64(31))


def uniforms(keys, steps, n=7):
    """(B, n) uniforms in (0, 1) from run keys and per-run event counters."""
    with np.errstate(over="ignore"):
        base = _mix(keys.astype(np.uint64) * np.uint64(0x100000001B3) + steps.astype(np.uint64))
        u = _mix(base[:, None] + np.arange(1, n + 1, dtype=np.uint64)[None] * np.uint64(0xD1B54A32D192ED03))
    return ((u >> np.uint64(11)).astype(np.float64) + 0.5) / float(1 << 53)


def _slog(x):
    return np.sign(x) * np.log1p(np.abs(x))


def feature_rows(S, t, av):
    """`neural.row` for many slots: S (n, 6) book states (bid, ask, qb, qa, db, da), t (n,) times, av (n, 3) mid
    averages and last mid (updated in place: the last mid becomes the current one)."""
    S = S.astype(np.float64)
    bid, ask, qb, qa, db, da = S.T
    both = (bid > 0) & (ask > 0)
    X = np.empty((len(S), 10), np.float32)
    X[:, 0] = np.where(both, np.log(np.maximum((ask - bid) / 100.0, 1.0)), -1.0)
    X[:, 1], X[:, 2], X[:, 3], X[:, 4] = np.log1p(qb) / 5, np.log1p(qa) / 5, np.log1p(db) / 7, np.log1p(da) / 7
    u = (t - 35100e9) / 21600e9
    X[:, 5], X[:, 6] = u, u * u
    last = av[:, 2]
    m = np.where(both, (bid + ask) / 200.0, last)
    X[:, 7], X[:, 8], X[:, 9] = _slog(m - last), _slog(m - av[:, 0]) / 2, _slog(m - av[:, 1]) / 3
    av[:, 2] = m
    return X


class Gen:
    """The fine-tuned transformer with one ring-buffer KV cache per slot (each slot has its own position)."""

    def __init__(self, ck, B, dev="cuda"):
        import torch
        from ..baselines import neural_tf as T
        T.CFG.clear(); T.CFG.update(ck["cfg"])
        self.T, self.torch, self.dev, self.B = T, torch, dev, B
        m = T.net(T.CFG).to(dev)
        m.load_state_dict(ck["m"])
        m.eval()
        self.m = m
        c = T.CFG
        self.L, self.H, self.d = c["ctx"], c["heads"], c["d"]
        dh = self.d // self.H
        z = lambda: torch.zeros(B, self.H, self.L, dh, device=dev, dtype=torch.bfloat16)
        self.kc = [z() for _ in m.blocks]
        self.vc = [z() for _ in m.blocks]
        self.pos = torch.full((B, self.L), -10 ** 9, dtype=torch.long, device=dev)
        self.n = torch.zeros(B, dtype=torch.long, device=dev)
        self.ar = torch.arange(B, device=dev)
        self.ctx_cache = {}
        # global ring (TFX_RING=global, the default): every slot writes the same ring position each step; a slot's
        # history is the last lim = g - s[j] steps (its context was placed at virtual steps s[j] .. s[j] + T - 1)
        self.ring = os.environ.get("TFX_RING", "global")
        self.g = torch.zeros(1, dtype=torch.long, device=dev)
        self.gh = 0
        self.s = torch.zeros(B, dtype=torch.long, device=dev)
        self.pidx = torch.arange(self.L, device=dev)

    def _kv(self, blk, z):
        T = z.shape[1]
        q, k, v = blk.qkv(blk.n1(z)).view(1, T, 3, self.H, self.d // self.H).permute(2, 0, 3, 1, 4)
        return q, k, v

    def prefill_entry(self, key, prev, x):
        """KV of a real context window (prev (T, 4) tokens of the events before each position, x (T, NF) features)."""
        torch, m, F = self.torch, self.m, __import__("torch.nn.functional", fromlist=["x"])
        if key in self.ctx_cache:
            return self.ctx_cache[key]
        T = prev.shape[0]
        if T == 0:
            self.ctx_cache[key] = (None, None, 0)
            return self.ctx_cache[key]
        pv = torch.from_numpy(prev.astype(np.int64))[None].to(self.dev)
        xx = torch.from_numpy(x.astype(np.float32))[None].to(self.dev)
        i = torch.arange(T, device=self.dev)
        dist = (i[:, None] - i[None, :]).float()
        bias = torch.where(dist >= 0, -m.slopes[:, None, None] * dist, float("-inf"))
        ks, vs = [], []
        with torch.no_grad(), torch.autocast("cpu" if str(self.dev) == "cpu" else "cuda", dtype=torch.bfloat16):
            z = m.embed(pv, xx)
            for b in m.blocks:
                q, k, v = self._kv(b, z)
                a = F.scaled_dot_product_attention(q, k, v, attn_mask=bias.to(q.dtype))
                z = z + b.o(a.transpose(1, 2).reshape(1, T, self.d))
                z = z + b.mlp(z)
                ks.append(k[0].to(torch.bfloat16)); vs.append(v[0].to(torch.bfloat16))
        self.ctx_cache[key] = (ks, vs, T)
        return self.ctx_cache[key]

    def load_slot(self, j, kv):
        ks, vs, T = kv
        if self.ring == "global":
            self.s[j] = self.gh - T
            if T:
                ix = (self.gh - T + torch_arange(self.torch, T, self.dev)) % self.L
                for l in range(len(self.kc)):
                    self.kc[l][j][:, ix] = ks[l]
                    self.vc[l][j][:, ix] = vs[l]
            return
        self.pos[j] = -10 ** 9
        self.n[j] = T
        for c in self.kc + self.vc:
            c[j].zero_()
        if T:
            for l in range(len(self.kc)):
                self.kc[l][j, :, :T] = ks[l]
                self.vc[l][j, :, :T] = vs[l]
            self.pos[j, :T] = torch_arange(self.torch, T, self.dev)

    def _alloc_io(self):
        torch = self.torch
        self.s_prev = torch.zeros(self.B, 1, 4, dtype=torch.long, device=self.dev)
        self.s_x = torch.zeros(self.B, 1, self.T.NF if hasattr(self.T, "NF") else 10, device=self.dev)
        self.s_u = torch.zeros(self.B, 4, device=self.dev)
        self.s_y = torch.zeros(self.B, 4, dtype=torch.long, device=self.dev)

    def _step(self):
        """One event per slot from the static buffers s_prev, s_x, s_u into s_y (capturable as a CUDA graph)."""
        torch, m, L = self.torch, self.m, self.L
        F = __import__("torch.nn.functional", fromlist=["x"])
        prev, x, u = self.s_prev, self.s_x, self.s_u
        glob = self.ring == "global"
        if glob:
            r = self.g % L
            age_p = (self.g - self.pidx) % L
            lim = self.g - self.s
            bias = torch.where((age_p[None, :] <= lim[:, None])[:, None, :],
                               -m.slopes[None, :, None] * age_p[None, None, :].float(), float("-inf"))[:, :, None, :]
        else:
            slot = self.n % L
            self.pos[self.ar, slot] = self.n
            age = (self.n[:, None] - self.pos).float()
            bias = torch.where(((age >= 0) & (age < L))[:, None, :], -m.slopes[None, :, None] * age[:, None, :],
                               float("-inf"))[:, :, None, :]
        with torch.no_grad(), torch.autocast("cpu" if str(self.dev) == "cpu" else "cuda", dtype=torch.bfloat16):
            z = m.embed(prev, x)
            B, d, H = self.B, self.d, self.H
            dh = d // H
            for b, kc, vc in zip(m.blocks, self.kc, self.vc):
                q, k, v = b.qkv(b.n1(z)).view(B, 1, 3, H, dh).permute(2, 0, 3, 1, 4)
                if glob:
                    kc.index_copy_(2, r, k.to(kc.dtype))
                    vc.index_copy_(2, r, v.to(vc.dtype))
                else:
                    kc[self.ar, :, slot] = k[:, :, 0].to(kc.dtype)
                    vc[self.ar, :, slot] = v[:, :, 0].to(vc.dtype)
                a = F.scaled_dot_product_attention(q, kc, vc, attn_mask=bias.to(q.dtype))
                z = z + b.o(a.transpose(1, 2).reshape(B, 1, d))
                z = z + b.mlp(z)
            c = m.ctx(torch.cat([m.nf(z), x], -1))[:, 0]
            out = []
            for k, hd in enumerate(m.heads):
                p = torch.softmax(hd(c).float(), -1)
                cdf = torch.cumsum(p, -1)
                yk = torch.searchsorted(cdf, (u[:, k:k + 1] * cdf[:, -1:]).contiguous()).clamp_(max=p.shape[-1] - 1)[:, 0]
                out.append(yk)
                if k < 3:
                    c = torch.cat([c, m.e[k](yk).to(c.dtype)], -1)
        self.s_y.copy_(torch.stack(out, 1))
        self.n.add_(1)
        self.g.add_(1)

    def step(self, prev, x, u):
        """prev (B, 4) int, x (B, NF), u (B, 4) uniforms -> sampled (B, 4) buckets; every slot advances by one."""
        torch = self.torch
        if not hasattr(self, "s_prev"):
            self._alloc_io()
            self.graph = None
        self.s_prev.copy_(torch.from_numpy(prev.astype(np.int64))[:, None])
        self.s_x.copy_(torch.from_numpy(x.astype(np.float32))[:, None])
        self.s_u.copy_(torch.from_numpy(u.astype(np.float32)))
        self.gh += 1
        if os.environ.get("TFX_GRAPH", "1") != "1":
            self._step()
            return self.s_y.cpu().numpy()
        if self.graph is None:
            snap = [t.clone() for t in self.kc + self.vc] + [self.pos.clone(), self.n.clone(), self.g.clone()]
            st = torch.cuda.Stream()
            st.wait_stream(torch.cuda.current_stream())
            with torch.cuda.stream(st):
                for _ in range(3):
                    self._step()
            torch.cuda.current_stream().wait_stream(st)
            for t, v in zip(self.kc + self.vc + [self.pos, self.n, self.g], snap):
                t.copy_(v)
            self.graph = torch.cuda.CUDAGraph()
            with torch.cuda.graph(self.graph):
                self._step()
            for t, v in zip(self.kc + self.vc + [self.pos, self.n, self.g], snap):
                t.copy_(v)
            del snap
            torch.cuda.empty_cache()
        self.graph.replay()
        return self.s_y.cpu().numpy()


def torch_arange(torch, T, dev):
    return torch.arange(T, device=dev)


# ----------------------------------------------------------------------------------------------------------- runs
class Run:
    __slots__ = ("sim", "owner", "eid", "t_e", "name", "side", "seed", "t1", "t_end", "t_last", "prev", "queue",
                 "av", "key", "k", "x", "done", "cap", "capped")


def _fold_of(day, era):
    from ..baselines.neural import FOLDS
    return 0 if day in FOLDS[era][1] else 1  # fold f is fitted on FOLDS[era][f] and tested on the other days


def run(sym, day, snap_path, out, slots=512, seeds=(1, 2, 3, 4)):
    import torch
    from ..baselines import neural as N
    from ..baselines.neural_tf import TF
    from ..exp.common import era_of
    from .._core import Simulation
    from .. import execution as X
    era = era_of(day)
    fold = _fold_of(day, era)
    ck = torch.load(TF / "ckpt" / f"{sym}_{era}_{fold}.pt", weights_only=False, map_location="cpu")
    qz = ck["q"]
    G = Gen(ck, slots)
    z = np.load(N.OUT / "data" / f"{sym}_{day}.npz")
    tokens = np.stack([z["dt"], z["ty"], z["of"], z["sz"]], 1).astype(np.int64)
    Xr = z["X"]
    rate = len(tokens) / 21600.0  # real events per second over the day (09:45-15:45)
    s = np.load(snap_path)
    ents, idx, ema, book, starts = s["entries"], s["idx"], s["ema"], s["book"], s["starts"]
    OH = np.r_[N.OFF_E[1:], 40000]
    DH = np.r_[N.DT_E[1:], 6e11]
    # NA_STRIDE = k: every k-th entry only, original entry numbers (third test, 8-run rule, runs/rank2/NOTES.md
    # 2026-12-25 10:56); default 1 = every entry, as before
    stride = int(os.environ.get("NA_STRIDE", "1"))
    jobs = [(eid, name, side, seed) for eid in range(0, len(ents), stride) for name in P.TACTICS for side in ("B", "S")
            for seed in seeds]
    jobs.reverse()
    runs = [None] * slots
    rows, t0w, nsteps, nev = [], time.time(), 0, 0
    nint = ntok = nskip = ncap = 0
    prev = np.zeros((slots, 4), np.int64)
    xin = np.zeros((slots, N.NF), np.float32)
    keys = np.zeros(slots, np.uint64)
    ks = np.zeros(slots, np.int64)
    pending_ctx = {}
    script_text = {}
    tl = np.zeros(slots, np.int64)
    av = np.zeros((slots, 3))
    S = np.zeros((slots, 6), np.int64)

    def context(eid):
        n = int(idx[eid])
        a = max(0, n - G.L + 1)
        # position i holds (token of event i-1, features before event i): positions a..n-1 need tokens a-1..n-2
        pv = np.zeros((n - a, 4), np.int64)
        if n - a:
            src = np.arange(a, n) - 1
            ok = src >= 0
            pv[ok] = tokens[src[ok]]
        return pv, Xr[a:n], (tokens[n - 1] if n else np.zeros(4, np.int64))

    def start(j, job):
        eid, name, side, seed = job
        _, tau, kw = P.TACTICS[name]
        t_e = int(ents[eid])
        sim = Simulation(seed=seed, run=eid, start_ns=t_e - 2 * MS, record_bbo=True, first_order_id=10_000_000)
        sim.add_external_background([int(e) for e in N.SZ_E])
        if eid not in script_text:
            a, b = int(starts[eid]), int(starts[eid + 1])
            script_text.clear()
            script_text[eid] = json.dumps([{"ts": t_e - MS, "msg": {"type": "New", "id": i + 1, "owner": 0,
                                                                     "side": "Buy" if sd == 0 else "Sell",
                                                                     "price": int(px), "qty": int(q), "tif": "Day"}}
                                           for i, (sd, px, q) in enumerate(book[a:b])])
        sim.add_script(script_text[eid])
        t1 = t_e + int(tau * NS)
        strat = P.Place(side, P.Q, t_e, t1, **kw)
        owner = sim.add_strategy(strat, P.LATENCY, P.SUB, risk=P.risk())
        sim.run_until(t_e - 1)
        r = Run()
        r.sim, r.owner, r.eid, r.t_e, r.name, r.side, r.seed, r.t1 = sim, owner, eid, t_e, name, side, seed, t1
        r.t_end = t1 + 2 * NS
        r.queue = []
        tl[j] = t_e
        av[j] = ema[eid]
        r.key = np.uint64((seed * 1_000_003 + eid * 7919 + zlib_crc(sym, day)) & ((1 << 63) - 1))
        r.k = 0
        r.done = False
        # as in the paper's closed-loop transformer runs: at most 4 x the real number of events (here at the day's
        # mean real rate over the run's horizon, at least 2000); a run that reaches it continues without background
        # flow to its end and is flagged (the generator can lock into sub-microsecond loops)
        r.cap = max(2000, int(4 * rate * (r.t_end - t_e) / NS))
        r.capped = False
        if eid not in pending_ctx:
            pv, xx, last_tok = context(eid)
            pending_ctx[eid] = (G.prefill_entry(eid, pv, xx), last_tok)
        kv, last_tok = pending_ctx[eid]
        G.load_slot(j, kv)
        prev[j] = last_tok
        S[j] = sim.ext_state()
        xin[j] = feature_rows(S[j:j + 1], tl[j:j + 1], av[j:j + 1])[0]
        keys[j] = r.key
        ks[j] = 0
        runs[j] = r

    def finish(j):
        r = runs[j]
        sim = r.sim
        sim.finish()
        mkt = X.Market.of(sim)
        fills = sim.fills(r.owner)
        pm = X.parent_metrics(fills, r.side, P.Q, r.t_e, r.t1, mkt, None)
        bb = sim.bbo_series()
        jj = int(np.searchsorted(np.asarray(bb["ts"]), r.t_e, side="right") - 1)
        bid, ask = (bb["bid"][jj], bb["ask"][jj]) if jj >= 0 else (None, None)
        ex = sum(x["qty"] for x in fills if x["side"] == r.side)
        mk = sum(x["qty"] for x in fills if x["side"] == r.side and x["liquidity"] == "add")
        tf = [x["t"] for x in fills if x["side"] == r.side]
        rows.append({"arm": ARM, "e": r.eid, "t_e": r.t_e, "tac": r.name, "side": r.side, "seed": r.seed,
                     "is": pm["is_exec_bps"] + pm["is_opportunity_bps"], "completion": pm["completion"],
                     "maker": mk / ex if ex else None, "t_fill": (max(tf) - r.t_e) / NS if tf else None,
                     "m0": pm["arrival_mid"], "spread0": None if bid is None or ask is None else ask - bid,
                     "qb": bb["bid_qty"][jj] if jj >= 0 else None, "qa": bb["ask_qty"][jj] if jj >= 0 else None,
                     "wrong_side": sum(x["qty"] for x in fills if x["side"] != r.side),
                     "position": sim.account(r.owner)["position"], "events": int(r.k), "capped": r.capped})
        runs[j] = None
        # drop the context cache of entries with no run left
        if not any(x is not None and x.eid == r.eid for x in runs) and not any(jb[0] == r.eid for jb in jobs[-slots:]):
            pending_ctx.pop(r.eid, None)
            G.ctx_cache.pop(r.eid, None)

    for j in range(slots):
        if jobs:
            start(j, jobs.pop())
    newt = np.zeros(slots, np.int64)
    while any(r is not None for r in runs):
        u = uniforms(keys, ks)
        y = G.step(prev, xin, u[:, :4])
        nsteps += 1
        ks += 1
        dtb, ty, ofb, szb = y[:, 0], y[:, 1], y[:, 2], y[:, 3]
        lo, hi = N.DT_E[dtb], DH[dtb]
        dt = np.where(dtb == 0, 0, np.where(dtb == 1, 1 + u[:, 4] * 299, lo * (hi / np.maximum(lo, 1)) ** u[:, 4])).astype(np.int64)
        ol, oh = N.OFF_E[ofb], OH[ofb]
        cls = ty >> 1
        off_lo = np.where(cls == 1, np.maximum(ol, 0), ol + (u[:, 5] * (oh - ol)).astype(np.int64))
        off_hi = np.where(cls == 1, oh, off_lo + 1)
        size = qz[cls, szb, (u[:, 6] * 256).astype(np.int64)]
        t_ev = tl + dt
        upd = np.zeros(slots, bool)
        newt[:] = tl
        for j in range(slots):
            r = runs[j]
            if r is None:
                continue
            r.k += 1
            if r.k > r.cap:  # event cap: drain to the end without background flow
                r.capped = True
                ncap += 1
                while r.sim.ext_advance(r.t_end + 1, 0, 0, 1, 0, r.t_end)[0] != 2:
                    pass
                finish(j)
                if jobs:
                    start(j, jobs.pop())
                continue
            if r.queue:  # a token of the tactic waiting to be fed: the draw is not used
                prev[j] = r.queue.pop(0)[1]
                upd[j] = True
                continue
            st, applied, toks = r.sim.ext_advance(int(t_ev[j]), int(ty[j]), int(off_lo[j]), int(off_hi[j]), int(size[j]), r.t_end)
            nev += 1
            if st == 2:
                finish(j)
                if jobs:
                    start(j, jobs.pop())
                continue
            upd[j] = True
            if st == 0:
                nskip += not applied
                newt[j] = t_ev[j]
                prev[j] = y[j]
                for t_tok, tty, toff, tsz in toks:  # tactic events in the same instant (rare)
                    r.queue.append((t_tok, _token(N, 0, tty, toff, tsz)))
                    ntok += 1
            else:
                nint += 1
                ntok += len(toks)
                newt[j] = toks[0][0]
                prev[j] = _token(N, toks[0][0] - tl[j], *toks[0][1:])
                for t_tok, tty, toff, tsz in toks[1:]:
                    r.queue.append((t_tok, _token(N, 0, tty, toff, tsz)))
            S[j] = r.sim.ext_state()
        if upd.any():
            k = np.flatnonzero(upd)
            d = (newt[k] - tl[k]) * 1e-9
            last = av[k, 2]
            av[k, 0] += (last - av[k, 0]) * (1 - np.exp(-d / 30.0))
            av[k, 1] += (last - av[k, 1]) * (1 - np.exp(-d / 600.0))
            tl[k] = newt[k]
            a_k = av[k]
            xin[k] = feature_rows(S[k], tl[k].astype(np.float64), a_k)
            av[k] = a_k
        if nsteps % 500 == 0 and Path(f"{out}.stop").exists():  # clean exit on request (never kill an MPS client)
            print("stop file found, exiting", flush=True)
            sys.exit(3)
        if nsteps % 2000 == 0:
            act = sum(r is not None for r in runs)
            print(f"{sym} {day} steps {nsteps} events {nev} interrupts {nint} tokens {ntok} skipped {nskip} capped {ncap} rows {len(rows)} active {act} left {len(jobs)} "
                  f"{time.time() - t0w:.0f}s", flush=True)
    res = {"sym": sym, "day": day, "q": P.Q, "entries": [int(x) for x in ents], "agent": "tfx", "arms": [ARM],
           "seeds": list(seeds), "stride": stride, "rows": rows, "crashed": 0, "wall_s": time.time() - t0w, "steps": nsteps,
           "events": nev, "interrupts": nint, "tokens": ntok, "skipped": nskip, "capped": ncap, "ckpt": f"{sym}_{era}_{fold}"}
    tmp = Path(out).with_suffix(".tmp")
    tmp.write_text(json.dumps(res, default=lambda x: None))
    tmp.replace(out)
    print("done", sym, day, len(rows), f"{time.time() - t0w:.0f}s", flush=True)


def _token(N, dt_ns, ty, off, size):
    dtb = int(N.buck(N.DT_E, max(int(dt_ns), 0)))
    ofb = 0 if ty >= 4 else int(N.buck(N.OFF_E, float(off)))
    return np.array([dtb, int(ty), ofb, int(N.buck(N.SZ_E, int(size)))], np.int64)


def zlib_crc(sym, day):
    import zlib
    return zlib.crc32(f"{sym}|{day}|tfx".encode())


def main(argv):
    if argv[0] == "snap":
        snap(argv[1], argv[2], argv[3])
    elif argv[0] == "run":
        slots = int(argv[5]) if len(argv) > 5 else 512
        seeds = tuple(int(x) for x in argv[6].split(",")) if len(argv) > 6 else (1, 2, 3, 4)
        run(argv[1], argv[2], argv[3], argv[4], slots, seeds)
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
