"""Hybrid arm (third ranking study): our order-flow model supplies the limit orders and cancellations, the fine-tuned
transformer of the second study supplies the market orders, in one engine and one book. Each sees the other's
events: the transformer receives every event of our model and of the tactic as a token; our model sees the
transformer's market orders through the same engine events as any other trade (its self-excitation and reactions).

Why this split (development, runs/rank2/NOTES.md 2026-12-24): in the second study our model filled resting orders far
more often than the market (e.g. 0.56 of 30-s joins fully filled against 0.36 real) at about the right price given a
fill, while the transformer's fill rates were close to real. Fills of a resting order are made by market orders.

Our model: the adopted model of the second study (two-fold fits, `m3qdrktv_ja_hf`) with its market orders switched
off (`mo_off`: market-order base rate scaled to 0, market-order children of the self-excitation removed); everything
else, including the reaction of its limit orders and cancels to trades, is unchanged.

Market orders of the transformer: after each event the transformer gives the joint law of the next event (wait
bucket, type, offset, size). Its market orders are drawn from their cause-specific hazard: per wait bucket b, the
probability of a market order in b given no event before b is f_MO(b) / S(b), with f_MO(b) = P(b) P(type MO | b) and
S(b) = P(wait >= b); the first bucket is drawn by inversion and, with the remaining probability, no market order is
pending. The latent market order competes with our model's next event: whichever comes first happens, and after any
event the transformer draws again (competing risks; the same as the transformer alone if its other events were
drawn the same way). Side by P(type | b), then offset and size by the transformer's own heads.

Process layout. Our model's warm pass needs os.fork per run (`place.py`), which cannot follow CUDA initialisation:
  parent (GPU)  the transformer, one KV-cache slot per run (as `neural_arm.run`), one step for every slot per round;
  farm   (CPU)  forked before CUDA: one warm pass of the real day with our model (market orders off) and an external
                background; at each entry it forks one child per run into a free slot;
  child  (CPU)  one run: `fork_start`, the tactic, then the event loop of `neural_arm.run` for one slot, with the draw
                read from shared memory.
A round: the parent waits until no slot is with a child (state GO or CLAIMED), collects finished rows, prefills the
context of new runs (the real events before the entry, as `neural_arm`), steps every slot and wakes the children.

    python -m mscl_v2.rank.hybrid_arm run SYM DAY SNAP.npz OUT.json [SLOTS] [SEEDS] [ENTRY_STRIDE]
"""

from __future__ import annotations

import json
import mmap
import multiprocessing as mp
import os
import sys
import time
from pathlib import Path

import numpy as np

from . import place as P
from .neural_arm import NS, Gen, _fold_of, _token, feature_rows, uniforms

ARM = os.environ.get("HYB_ARM", "hyb")
# "mo": the transformer supplies market orders (first hybrid); "mocb": also cancellations at the same-side best
# (second hybrid, runs/rank2/NOTES.md 2026-12-24 15:26), our model's planned cancellation hazard at the best set to 0
MODE = os.environ.get("HYB_MODE", "mo")
TAG = os.environ.get("HYB_TAG", "m3qdrktv_ja_hf")
FREE, NEW, POSTED, GO, DONE, CLAIMED = 0, 1, 2, 3, 4, 5
ROWB = 4096


def mo_off(p, mode="mo"):
    """Our model's parameters with its market orders switched off (base rate x 0, market-order children removed);
    mode "mocb": also its planned cancellation hazard at the same-side best (cancel.best.planned) set to 0."""
    p = json.loads(json.dumps(p))
    if mode == "mocb":
        b = p["cancel"]["best"]
        b["planned"] = [[[0.0] * len(r) for r in side] for side in b["planned"]]
    p["scale"] = [1.0, 0.0]
    h = p.get("hawkes")
    if h:
        for c in (2, 3):  # children 2, 3 = market orders, buy and sell (m1.rs, Hawkes.alpha[child][parent][decay])
            h["alpha"][c] = [[0.0] * len(h["decays"]) for _ in h["alpha"][c]]
    p["agent_mkt_no_mkt_kids"] = True
    return p


def zlib_crc_hyb(sym, day):
    import zlib
    return zlib.crc32(f"{sym}|{day}|hyb".encode())


class GenMO(Gen):
    """The transformer, drawing only market orders (cause-specific hazard, module docstring). The first output column
    is the wait bucket, or NDT when no market order is pending."""

    def __init__(self, ck, B, dev="cuda"):
        super().__init__(ck, B, dev)
        from ..baselines import neural as N
        self.ndt = N.NDT
        self.dt_ar = self.torch.arange(N.NDT, device=dev)
        # diagnostics: P(a market order is pending at all), P(it falls before 50 ms), P(next event is one) per slot
        self.b50 = int(np.searchsorted(N.DT_E, 5e7, side="right") - 1)
        self.s_pm = self.torch.zeros(B, 3, device=dev)
        self.mode = MODE
        self.ob0 = int(N.buck(N.OFF_E, 0))  # offset bucket of the same-side best
        self.cty = self.torch.tensor([2, 3], device=dev)
        self.tys = self.torch.tensor([2, 3, 4, 5], device=dev)

    def _step(self):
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
            nd = self.ndt
            p_dt = torch.softmax(m.heads[0](c).float(), -1)                                  # (B, NDT)
            eall = m.e[0](self.dt_ar).to(c.dtype)                                            # (NDT, e)
            c1 = torch.cat([c[:, None, :].expand(-1, nd, -1), eall[None].expand(B, -1, -1)], -1)
            p_ty = torch.softmax(m.heads[1](c1).float(), -1)                                 # (B, NDT, NTY)
            if self.mode == "mocb":  # owned: cancels at the best (types 2, 3 with offset bucket ob0) + market orders
                ec = m.e[1](self.cty).to(c.dtype)                                            # (2, e)
                c2 = torch.cat([c1[:, :, None, :].expand(-1, -1, 2, -1),
                                ec[None, None].expand(B, nd, -1, -1)], -1)                   # (B, NDT, 2, .)
                p_of0 = torch.softmax(m.heads[2](c2).float(), -1)[..., self.ob0]             # (B, NDT, 2)
                w = torch.stack([p_ty[..., 2] * p_of0[..., 0], p_ty[..., 3] * p_of0[..., 1],
                                 p_ty[..., 4], p_ty[..., 5]], -1)                            # (B, NDT, 4)
                f = p_dt * w.sum(-1)
            else:
                f = p_dt * (p_ty[..., 4] + p_ty[..., 5])
            S = torch.flip(torch.cumsum(torch.flip(p_dt, [-1]), -1), [-1]).clamp_min(1e-12)
            hz = (f / S).clamp(0.0, 1.0 - 1e-7)
            ls = torch.cumsum(torch.log1p(-hz), -1)
            before = torch.exp(torch.cat([torch.zeros_like(ls[:, :1]), ls[:, :-1]], -1))
            cdf = torch.cumsum(hz * before, -1).contiguous()
            self.s_pm.copy_(torch.stack([cdf[:, -1], cdf[:, self.b50], f.sum(-1)], 1))
            bk = torch.searchsorted(cdf, u[:, 0:1].float().contiguous())[:, 0]                # nd = none pending
            bc = bk.clamp(max=nd - 1)
            if self.mode == "mocb":
                cw = torch.cumsum(w[self.ar, bc], -1)                                        # (B, 4)
                k = torch.searchsorted(cw, (u[:, 1:2] * cw[:, -1:]).float().contiguous())[:, 0].clamp_(max=3)
                ty = self.tys[k].to(torch.long)
            else:
                p4, p5 = p_ty[self.ar, bc, 4], p_ty[self.ar, bc, 5]
                ty = torch.where(u[:, 1] * (p4 + p5) > p4, 5, 4).to(torch.long)
            c = torch.cat([c, m.e[0](bc).to(c.dtype)], -1)
            c = torch.cat([c, m.e[1](ty).to(c.dtype)], -1)
            p2 = torch.softmax(m.heads[2](c).float(), -1)
            cdf2 = torch.cumsum(p2, -1)
            of = torch.searchsorted(cdf2, (u[:, 2:3] * cdf2[:, -1:]).contiguous()).clamp_(max=p2.shape[-1] - 1)[:, 0]
            if self.mode == "mocb":
                of = torch.where(ty < 4, torch.full_like(of, self.ob0), of)  # a cancel at the best: offset bucket ob0
            c = torch.cat([c, m.e[2](of).to(c.dtype)], -1)
            p3 = torch.softmax(m.heads[3](c).float(), -1)
            cdf3 = torch.cumsum(p3, -1)
            sz = torch.searchsorted(cdf3, (u[:, 3:4] * cdf3[:, -1:]).contiguous()).clamp_(max=p3.shape[-1] - 1)[:, 0]
        self.s_y.copy_(torch.stack([bk, ty, of, sz], 1))
        self.n.add_(1)
        self.g.add_(1)


# ------------------------------------------------------------------------------------------------- shared memory
class Shm:
    """Per-slot arrays on anonymous shared memory (inherited by the farm and its children through fork)."""

    def __init__(self, B, nf):
        spec = [("st", np.int32, (B,)), ("pid", np.int64, (B,)), ("eid", np.int64, (B,)), ("key", np.uint64, (B,)),
                ("prev", np.int64, (B, 4)), ("x", np.float32, (B, nf)), ("y", np.int64, (B, 4)),
                ("u", np.float64, (B, 7)), ("pm", np.float64, (B, 3)), ("rowlen", np.int64, (B,)), ("row", np.uint8, (B, ROWB)),
                ("flag", np.int64, (4,))]
        size = sum(int(np.prod(s)) * np.dtype(t).itemsize for _, t, s in spec) + 64 * len(spec)
        self.mm = mmap.mmap(-1, size)
        off = 0
        for name, t, s in spec:
            n = int(np.prod(s)) * np.dtype(t).itemsize
            setattr(self, name, np.frombuffer(self.mm, dtype=t, count=int(np.prod(s)), offset=off).reshape(s))
            off += (n + 63) // 64 * 64
        self.st[:] = FREE


# ---------------------------------------------------------------------------------------------------------- child
def child(sim, j, job, D, sh, sem):
    from .. import execution as X
    N = D["N"]
    eid, name, side, seed = job
    t_e = int(D["ents"][eid])
    sim.fork_start(t_e, seed, eid, True)
    if name == "none":  # no tactic: the market alone for 2 min (calibration of the market-order rate)
        t1 = t_end = t_e + 120 * NS
    else:
        _, tau, kw = P.TACTICS[name]
        t1 = t_e + int(tau * NS)
        strat = P.Place(side, P.Q, t_e, t1, **kw)
        owner = sim.add_strategy(strat, P.LATENCY, P.SUB, risk=P.risk())
        t_end = t1 + 2 * NS
    tl = t_e
    av = D["ema"][eid:eid + 1].astype(np.float64).copy()
    S = np.asarray(sim.ext_state(), np.int64)[None]
    x = feature_rows(S, np.array([float(tl)]), av)[0]
    sh.x[j] = x
    sh.eid[j] = eid
    sh.key[j] = np.uint64((seed * 1_000_003 + eid * 7919 + D["crc"]) & ((1 << 63) - 1))
    sh.st[j] = NEW
    sem.acquire()
    cap = max(2000, int(4 * D["rate"] * (t_end - t_e) / NS))
    dbg = os.environ.get("HYB_DEBUG")
    DBG = open(f"{dbg}_{eid}_{name}_{side}_{seed}.txt", "w", buffering=1) if dbg else None
    k = nmo = nint = nskip = 0
    ncb = ncb_skip = ncb_f = 0  # cancels at the best: the transformer's own (and not applied), our model's
    ob0 = int(N.buck(N.OFF_E, 0))
    queue = []
    capped = False
    DT_E, DH, qz, nd = N.DT_E, D["DH"], D["qz"], N.NDT
    while True:
        y = sh.y[j].copy()
        u = sh.u[j].copy()
        prev_in = sh.prev[j].copy()
        k += 1
        if k > cap:  # event cap: drain to the end with our model's flow only
            capped = True
            while sim.ext_advance(t_end + 1, 4, 0, 1, 1, t_end)[0] != 2:
                pass
            break
        newt = tl
        if queue:  # a token waiting to be fed: the draw is not used
            prev = queue.pop(0)[1]
        else:
            dtb, ty, _, szb = (int(v) for v in y)
            acc = D["accept"] if ty >= 4 else D["accept_c"]
            if dtb >= nd or u[5] >= acc:  # no owned event pending (or thinned): run until the next event
                t_ev, size = t_end + 1, 1
            else:
                lo, hi = float(DT_E[dtb]), float(DH[dtb])
                dt = 0 if dtb == 0 else (1 + u[4] * 299 if dtb == 1 else lo * (hi / max(lo, 1.0)) ** u[4])
                t_ev = tl + int(dt)
                size = int(qz[2 if ty >= 4 else 1, szb, int(u[6] * 256)])
            st, applied, toks = sim.ext_advance(int(t_ev), int(ty), 0, 1, max(size, 1), t_end)
            if DBG is not None:
                pm = sh.pm[j]
                DBG.write(f"{k} {dtb} {ty} {t_ev - tl} {st} {len(toks)} {toks[0][1] if toks else -1} "
                          f"{sim.now_ns - tl} {pm[0]:.4f} {pm[1]:.4f} {pm[2]:.4f} {int(prev_in[0])} {int(prev_in[1])}\n")
            if st == 2:
                break
            if st == 0:
                if ty >= 4:
                    nmo += 1
                    nskip += not applied
                else:
                    ncb += 1
                    ncb_skip += not applied
                newt = t_ev
                prev = y.copy()
                if ty >= 4:
                    prev[2] = 0  # market-order tokens carry offset bucket 0, as in the training data (`_token`)
                for t_tok, tty, toff, tsz in toks:
                    queue.append((t_tok, _token(N, 0, tty, toff, tsz)))
                ncb_f += sum(1 for tk in toks if tk[1] in (2, 3) and tk[2] == 0)
            else:
                nint += 1
                ncb_f += sum(1 for tk in toks if tk[1] in (2, 3) and tk[2] == 0)
                newt = toks[0][0]
                prev = _token(N, toks[0][0] - tl, *toks[0][1:])
                for t_tok, tty, toff, tsz in toks[1:]:
                    queue.append((t_tok, _token(N, 0, tty, toff, tsz)))
            S = np.asarray(sim.ext_state(), np.int64)[None]
        d = (newt - tl) * 1e-9
        last = av[0, 2]
        av[0, 0] += (last - av[0, 0]) * (1 - np.exp(-d / 30.0))
        av[0, 1] += (last - av[0, 1]) * (1 - np.exp(-d / 600.0))
        tl = newt
        sh.x[j] = feature_rows(S, np.array([float(tl)]), av)[0]
        sh.prev[j] = prev
        sh.st[j] = POSTED
        sem.acquire()
    if name == "none":
        sim.finish()
        row = {"arm": ARM, "e": eid, "t_e": t_e, "tac": name, "side": side, "seed": seed, "events": k, "mo": nmo,
               "interrupts": nint, "mo_skipped": nskip, "capped": capped, "horizon_s": (t_end - t_e) / NS,
               "accept": D["accept"]}
        if MODE == "mocb":
            row.update({"cb": ncb, "cb_skipped": ncb_skip, "cb_ours": ncb_f, "accept_c": D["accept_c"]})
        b = json.dumps(row).encode()
        sh.row[j, :len(b)] = np.frombuffer(b, np.uint8)
        sh.rowlen[j] = len(b)
        sh.st[j] = DONE
        return
    sim.finish()
    mkt = X.Market.of(sim)
    fills = sim.fills(owner)
    pm = X.parent_metrics(fills, side, P.Q, t_e, t1, mkt, None)
    bb = sim.bbo_series()
    jj = int(np.searchsorted(np.asarray(bb["ts"]), t_e, side="right") - 1)
    bid, ask = (bb["bid"][jj], bb["ask"][jj]) if jj >= 0 else (None, None)
    ex = sum(f["qty"] for f in fills if f["side"] == side)
    mk = sum(f["qty"] for f in fills if f["side"] == side and f["liquidity"] == "add")
    tf = [f["t"] for f in fills if f["side"] == side]
    row = {"arm": ARM, "e": eid, "t_e": t_e, "tac": name, "side": side, "seed": seed,
           "is": pm["is_exec_bps"] + pm["is_opportunity_bps"], "completion": pm["completion"],
           "maker": mk / ex if ex else None, "t_fill": (max(tf) - t_e) / NS if tf else None,
           "m0": pm["arrival_mid"], "spread0": None if bid is None or ask is None else ask - bid,
           "qb": bb["bid_qty"][jj] if jj >= 0 else None, "qa": bb["ask_qty"][jj] if jj >= 0 else None,
           "wrong_side": sum(f["qty"] for f in fills if f["side"] != side),
           "position": sim.account(owner)["position"], "events": k, "mo": nmo, "interrupts": nint,
           "mo_skipped": nskip, "capped": capped}
    if MODE == "mocb":
        row.update({"cb": ncb, "cb_skipped": ncb_skip, "cb_ours": ncb_f})
    b = json.dumps(row, default=lambda v: None).encode()
    assert len(b) <= ROWB, len(b)
    sh.row[j, :len(b)] = np.frombuffer(b, np.uint8)
    sh.rowlen[j] = len(b)
    sh.st[j] = DONE


# ----------------------------------------------------------------------------------------------------------- farm
def farm(sym, day, p_off, jobs, D, sh, sems):
    from .._core import Simulation
    from ..exp.common import DATA
    from .. import execution  # noqa: F401 - imported once here, not in every child
    N = D["N"]
    sim = Simulation(seed=0, run=0, start_ns=0, record_bbo=True)
    sim.add_itch_replay(str(DATA / "nasdaq" / "itch" / day / f"{sym}.arrow"), None, None)
    sim.add_flow_background("m3", json.dumps(p_off), 0)
    sim.add_external_background([int(e) for e in N.SZ_E])
    kids = {}
    by_e = {}
    for job in jobs:
        by_e.setdefault(job[0], []).append(job)

    def reap(block=False):
        while kids:
            pid, stt = os.waitpid(-1, 0 if block else os.WNOHANG)
            if pid == 0:
                return
            kids.pop(pid, None)
            if not block:
                continue
            return

    for eid in sorted(by_e):
        sim.warm_advance(int(D["ents"][eid]))
        for job in by_e[eid]:
            while True:
                reap()
                free = np.flatnonzero(sh.st == FREE)
                if len(free):
                    j = int(free[0])
                    break
                time.sleep(0.001)
            sh.st[j] = CLAIMED
            pid = os.fork()
            if pid == 0:
                code = 3
                try:
                    child(sim, j, job, D, sh, sems[j])
                    code = 0
                except BaseException as e:  # noqa: BLE001 - the parent counts it as a crash
                    try:
                        os.write(2, f"child {sym} {day} {job}: {e!r}\n".encode())
                    except OSError:
                        pass
                    sh.rowlen[j] = -1
                    sh.st[j] = DONE
                finally:
                    os._exit(code)
            sh.pid[j] = pid
            kids[pid] = j
    sh.flag[0] = 1
    while kids:
        reap(True)


# ------------------------------------------------------------------------------------------------------------ run
def run(sym, day, snap_path, out, slots=256, seeds=(1, 2), stride=1):
    from ..baselines import neural as N
    from ..baselines.neural_tf import TF
    from ..exp.common import DATA, era_of
    import torch
    era = era_of(day)
    fold = _fold_of(day, era)
    ck = torch.load(TF / "ckpt" / f"{sym}_{era}_{fold}.pt", weights_only=False, map_location="cpu")
    z = np.load(N.OUT / "data" / f"{sym}_{day}.npz")
    tokens = np.stack([z["dt"], z["ty"], z["of"], z["sz"]], 1).astype(np.int64)
    Xr = z["X"]
    s = np.load(snap_path)
    ents, idx, ema = s["entries"], s["idx"], s["ema"]
    D = {"N": N, "ents": ents, "ema": ema, "rate": len(tokens) / 21600.0, "crc": zlib_crc_hyb(sym, day),
         "DH": np.r_[N.DT_E[1:], 6e11], "qz": np.asarray(ck["q"]), "accept": float(os.environ.get("HYB_ACCEPT", "1")),
         "accept_c": float(os.environ.get("HYB_ACCEPT_C", "1"))}
    p = json.loads((DATA / "flow" / "params" / TAG / sym / f"loo_{day}.json").read_text())
    p_off = mo_off(p, MODE)
    tacs = os.environ.get("HYB_TACTICS", ",".join(P.TACTICS)).split(",")
    if tacs == ["none"]:
        jobs = [(eid, "none", "B", seed) for eid in range(0, len(ents), stride) for seed in seeds]
    else:
        jobs = [(eid, name, side, seed) for eid in range(0, len(ents), stride) for name in P.TACTICS if name in tacs
                for side in ("B", "S") for seed in seeds]
    sh = Shm(slots, N.NF)
    ctx = mp.get_context("fork")
    sems = [ctx.Semaphore(0) for _ in range(slots)]
    fpid = os.fork()  # before CUDA is initialised
    if fpid == 0:
        code = 3
        try:
            farm(sym, day, p_off, jobs, D, sh, sems)
            code = 0
        except BaseException as e:  # noqa: BLE001
            os.write(2, f"farm {sym} {day}: {e!r}\n".encode())
            sh.flag[1] = 1
        finally:
            os._exit(code)
    G = GenMO(ck, slots, dev=os.environ.get("HYB_DEV", "cuda"))
    del ck

    def context(eid):
        n = int(idx[eid])
        a = max(0, n - G.L + 1)
        pv = np.zeros((n - a, 4), np.int64)
        if n - a:
            src = np.arange(a, n) - 1
            ok = src >= 0
            pv[ok] = tokens[src[ok]]
        return pv, Xr[a:n], (tokens[n - 1] if n else np.zeros(4, np.int64))

    keys = np.zeros(slots, np.uint64)
    ks = np.zeros(slots, np.int64)
    rows, crashed, rounds = [], 0, 0
    t0w = time.time()
    t_last_log = t0w
    while True:
        t_w = time.time()
        while True:
            busy = np.flatnonzero((sh.st == GO) | (sh.st == CLAIMED))
            if not len(busy):
                break
            time.sleep(0.0003)
            if time.time() - t_w > 30:  # a child that died without reporting: count it as crashed
                for j in busy:
                    pid = int(sh.pid[j])
                    if pid > 0:
                        try:
                            os.kill(pid, 0)
                        except ProcessLookupError:
                            sh.rowlen[j] = -1
                            sh.st[j] = DONE
                t_w = time.time()
            if sh.flag[1]:
                raise RuntimeError("farm failed")
        for j in np.flatnonzero(sh.st == DONE):
            n = int(sh.rowlen[j])
            if n > 0:
                rows.append(json.loads(sh.row[j, :n].tobytes()))
            else:
                crashed += 1
            sh.pid[j] = 0
            sh.st[j] = FREE
        new = np.flatnonzero(sh.st == NEW)
        post = np.flatnonzero(sh.st == POSTED)
        if not len(new) and not len(post):
            if sh.flag[0] and (sh.st == FREE).all():
                break
            if sh.flag[1]:
                raise RuntimeError("farm failed")
            time.sleep(0.001)
            continue
        for j in new:
            eid = int(sh.eid[j])
            if eid not in G.ctx_cache:
                pv, xx, _ = context(eid)
                G.prefill_entry(eid, pv, xx)
                for old in [e for e in G.ctx_cache if e < eid - 2]:
                    G.ctx_cache.pop(old, None)
            G.load_slot(j, G.ctx_cache[eid])
            sh.prev[j] = context(eid)[2] if int(idx[eid]) else np.zeros(4, np.int64)
            keys[j] = sh.key[j]
            ks[j] = 0
        act = np.concatenate([new, post])
        u = uniforms(keys, ks)
        y = G.step(sh.prev.copy(), sh.x.copy(), u[:, :4])
        rounds += 1
        ks[act] += 1
        sh.y[act] = y[act]
        sh.u[act] = u[act]
        sh.pm[act] = G.s_pm.float().cpu().numpy()[act]
        sh.st[act] = GO
        for j in act:
            sems[j].release()
        if time.time() - t_last_log > 60:
            t_last_log = time.time()
            print(f"{sym} {day} rounds {rounds} rows {len(rows)} crashed {crashed} active {len(act)} "
                  f"{time.time() - t0w:.0f}s", flush=True)
    os.waitpid(fpid, 0)
    res = {"sym": sym, "day": day, "q": P.Q, "entries": [int(x) for x in ents], "agent": "hyb", "arms": [ARM],
           "seeds": list(seeds), "stride": stride, "rows": rows, "crashed": crashed, "wall_s": time.time() - t0w,
           "rounds": rounds, "ckpt": f"{sym}_{era}_{fold}", "params": TAG, "accept": D["accept"],
           "real_mo_per_s": float(np.isin(tokens[:, 1], (4, 5)).sum() / 21600.0), "real_ev_per_s": D["rate"],
           "mode": MODE, "accept_c": D["accept_c"],
           "real_cb_per_s": float((np.isin(tokens[:, 1], (2, 3)) & (tokens[:, 2] == int(N.buck(N.OFF_E, 0)))).sum() / 21600.0)}
    tmp = Path(out).with_suffix(".tmp")
    tmp.write_text(json.dumps(res, default=lambda v: None))
    tmp.replace(out)
    print("done", sym, day, len(rows), "crashed", crashed, f"{time.time() - t0w:.0f}s", flush=True)


def main(argv):
    if argv[0] == "run":
        slots = int(argv[5]) if len(argv) > 5 else 256
        seeds = tuple(int(x) for x in argv[6].split(",")) if len(argv) > 6 else (1, 2)
        stride = int(argv[7]) if len(argv) > 7 else 1
        run(argv[1], argv[2], argv[3], argv[4], slots, seeds, stride)
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
