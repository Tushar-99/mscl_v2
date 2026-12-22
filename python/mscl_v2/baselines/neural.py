"""Neural order-flow baseline: an autoregressive recurrent event generator in closed loop with an order-level book, in the
line of Hultin et al. (2023) and Nagy et al. (2023). One event = (waiting time, type, distance from the same-side best, size),
sampled factor by factor from a 2-layer GRU that sees the past events and the book state before the event. Trained by maximum
likelihood on the same training days as the other models; nothing is fitted to the closed-loop moments.

  export SYM ERA         (mscl_v2 environment)  arrays per day
  train  SYM ERA FOLD    (torch environment)
  sim    SYM ERA FOLD    closed loop on the fold's test days, 2 seeds, 13 moments per run"""
import json, os, sys, time
from pathlib import Path
import numpy as np
from numba import njit

OUT = Path(os.environ.get("NNOUT", "baselines/neural"))
T0, T1 = 35_100_000_000_000, 56_700_000_000_000
FOLDS = {"A": (["2019-01-30", "2019-05-30", "2019-08-30", "2019-10-30", "2020-01-30", "2021-08-13"],
               ["2019-03-27", "2019-07-30", "2019-10-18", "2019-12-30", "2021-07-13"]),
         "C": (["2025-12-08", "2025-12-10", "2025-12-12", "2026-05-18"], ["2025-12-09", "2025-12-11", "2026-05-15", "2026-06-12"])}
NDT, NTY = 72, 6
DT_E = np.concatenate([[0, 1], np.unique(np.round(np.geomspace(300, 3e11, NDT - 2)))])[:NDT].astype(np.float64)  # lower edges, ns
OFF_E = np.unique(np.concatenate([-np.geomspace(21, 20000, 11).round()[::-1], np.arange(-20, 42), np.geomspace(45, 20000, 31).round()])).astype(np.int64)
SZ_E = np.unique(np.concatenate([[0, 1, 2, 3, 5, 8, 10, 11, 15, 20, 25, 30, 40, 50, 51, 65, 80, 99, 100, 101, 130, 160, 200, 201, 250, 300, 301, 400, 401,
                                  500, 501, 600, 700, 800, 1000, 1001, 1500, 2000, 3000, 5000, 10000, 20000]])).astype(np.int64)
NOF, NSZ, NF = len(OFF_E), len(SZ_E), 10


def buck(e, x):
    return np.clip(np.searchsorted(e, x, side="right") - 1, 0, len(e) - 1)


@njit(cache=True)
def feats(ts, bid, ask, qb, qa, db, da):
    """Book state before each event and the displacement of the mid from its 30-s and 10-min averages."""
    n = len(ts)
    X = np.zeros((n, 10), np.float32)
    a1 = a2 = last = 0.0
    for i in range(n):
        ok = bid[i] > 0 and ask[i] > 0
        m = (bid[i] + ask[i]) / 200.0 if ok else last
        if i == 0:
            a1 = a2 = last = m
        dt = (ts[i] - ts[i - 1]) * 1e-9 if i else 0.0
        a1 += (last - a1) * (1 - np.exp(-dt / 30.0))
        a2 += (last - a2) * (1 - np.exp(-dt / 600.0))
        row(X[i], bid[i], ask[i], qb[i], qa[i], db[i], da[i], ts[i], m, a1, a2, last)
        last = m
    return X


@njit(cache=True, inline="always")
def slog(x):
    return np.sign(x) * np.log1p(abs(x))


@njit(cache=True, inline="always")
def row(x, bid, ask, qb, qa, db, da, t, m, a1, a2, last):
    x[0] = np.log(max((ask - bid) / 100.0, 1.0)) if bid > 0 and ask > 0 else -1.0
    x[1], x[2], x[3], x[4] = np.log1p(qb) / 5, np.log1p(qa) / 5, np.log1p(db) / 7, np.log1p(da) / 7
    u = (t - 35100e9) / 21600e9
    x[5], x[6] = u, u * u
    x[7], x[8], x[9] = slog(m - last), slog(m - a1) / 2, slog(m - a2) / 3


# ------------------------------------------------------------------------------------------------------------ export
def export(sym, era):
    sys.path.insert(0, "python")
    from mscl_v2.bench.tables import load_unit
    from mscl_v2.exp.common import real_stem
    from mscl_v2.exp.m1_screen import days_with_tables
    from mscl_v2.exp import confirm as C
    for d in days_with_tables(sym, era):
        p = OUT / "data" / f"{sym}_{d}.npz"
        po = OUT / "data" / f"open_{sym}_{d}.npz"
        if not po.exists():
            o = load_unit(real_stem(sym, d), parts=("orders",), orders_alive=True).orders
            k = np.flatnonzero((o["birth"] < T0) & (o["end_ts"] > T0)); k = k[np.argsort(o["birth"][k], kind="stable")]
            po.parent.mkdir(parents=True, exist_ok=True)
            np.savez(po, side=(o["side"][k] < 0).astype(np.int64), price=o["price"][k] // 100, qty=o["qty"][k].astype(np.int64))
        if p.exists():
            continue
        u = load_unit(real_stem(sym, d), parts=("flow", "grid"))
        f, g = u.flow, u.grid
        assert (u.t0, u.t1) == (T0, T1)
        w = np.isin(f["kind"], (1, 2, 4)) & (f["side"] != 0) & (f["ts"] >= T0) & (f["ts"] < T1)
        f = {k: np.asarray(f[k])[w] for k in ("ts", "kind", "side", "price", "qty", "vis_qty", "bid", "ask", "qb", "qa", "db", "da")}
        bid, ask = np.nan_to_num(f["bid"], nan=0.0), np.nan_to_num(f["ask"], nan=0.0)
        own = np.where(f["side"] > 0, bid, ask)
        off = np.where(own > 0, np.where(f["side"] > 0, bid - f["price"], f["price"] - ask) / 100.0, 0.0)
        ty = {1: 0, 2: 2, 4: 4}
        typ = np.vectorize(ty.get)(f["kind"]) + (f["side"] < 0)
        sz = np.where(f["kind"] == 4, f["vis_qty"], f["qty"]).astype(np.int64)
        X = feats(f["ts"].astype(np.int64), bid, ask, f["qb"].astype(float), f["qa"].astype(float), f["db"].astype(float), f["da"].astype(float))
        dt = np.diff(f["ts"].astype(np.int64), prepend=T0)
        p.parent.mkdir(parents=True, exist_ok=True)
        np.savez(p, X=X, dt=buck(DT_E, dt).astype(np.uint8), ty=typ.astype(np.uint8), of=np.where(f["kind"] == 4, 0, buck(OFF_E, off)).astype(np.uint8),
                 sz=buck(SZ_E, sz).astype(np.uint8), raw_sz=sz[::17], raw_ty=typ[::17].astype(np.uint8), bid0=g["bid"][0], ask0=g["ask"][0],
                 vb=np.array([g[f"vb{i}"][0] for i in range(20)]).astype(np.int64), va=np.array([g[f"va{i}"][0] for i in range(20)]).astype(np.int64),
                 real=C.real_mom(sym, d))
        print(sym, d, len(dt), flush=True)


# ------------------------------------------------------------------------------------------------------------ model
def net(h=512, layers=2):
    import torch
    from torch import nn

    class Net(nn.Module):
        def __init__(s):
            super().__init__()
            e = 48
            s.e = nn.ModuleList([nn.Embedding(n, e) for n in (NDT, NTY, NOF, NSZ)])  # shared by input and conditioning
            s.inp = nn.Sequential(nn.Linear(4 * e + NF, h), nn.SiLU())
            s.gru = nn.GRU(h, h, layers, batch_first=True)
            s.ctx = nn.Sequential(nn.Linear(h + NF, h), nn.SiLU())
            s.heads = nn.ModuleList([nn.Sequential(nn.Linear(h + k * e, h // 2), nn.SiLU(), nn.Linear(h // 2, n)) for k, n in enumerate((NDT, NTY, NOF, NSZ))])

        def enc(s, prev, x, st=None):
            z = s.inp(torch.cat([emb(prev[..., k]) for k, emb in enumerate(s.e)] + [x], -1))
            o, st = s.gru(z, st)
            return s.ctx(torch.cat([o, x], -1)), st

        def logits(s, c, y):
            out = []
            for k, hd in enumerate(s.heads):
                out.append(hd(c))
                if k < 3:
                    c = torch.cat([c, s.e[k](y[..., k])], -1)
            return out
    return Net()


def load(sym, d):
    z = np.load(OUT / "data" / f"{sym}_{d}.npz")
    return z, np.stack([z["dt"], z["ty"], z["of"], z["sz"]], 1)


def train(sym, era, fold):
    import torch
    import torch.nn.functional as F
    torch.manual_seed(0)
    days = FOLDS[era][fold]
    f = OUT / "ckpt" / f"{sym}_{era}_{fold}.pt"
    if f.exists():
        return
    D = [load(sym, d) for d in days if (OUT / "data" / f"{sym}_{d}.npz").exists()]
    L, B = 512, 192
    streams_x, streams_y, vx, vy = [], [], [], []
    for z, y in D:  # the last 8 % of every training day = validation for early stopping
        n = len(y)
        c = int(n * .92)
        streams_x.append(z["X"][:c]); streams_y.append(y[:c]); vx.append(z["X"][c:]); vy.append(y[c:])
    X = np.concatenate(streams_x); Y = np.concatenate(streams_y); VX = np.concatenate(vx); VY = np.concatenate(vy)
    dev = "cuda"
    def lay(X, Y, B):
        n = (len(Y) - 1) // B
        x = torch.from_numpy(X[: n * B].reshape(B, n, NF)).to(dev); y = torch.from_numpy(Y[: n * B].reshape(B, n, 4)).to(dev)
        p = torch.cat([torch.zeros_like(y[:, :1]), y[:, :-1]], 1)
        return x, p, y
    tx, tp, ty = lay(X, Y, B)
    wx, wp, wy = lay(VX, VY, 64)
    m = net().to(dev)
    opt = torch.optim.AdamW(m.parameters(), 1e-3, weight_decay=1e-3)
    n_seg = tx.shape[1] // L
    E = int(os.environ.get("EPOCHS", "14"))
    sch = torch.optim.lr_scheduler.OneCycleLR(opt, 2e-3, total_steps=E * n_seg, pct_start=.05)
    def loss(x, p, y, st):
        x, p, y = x.float(), p.long(), y.long()
        c, st = m.enc(p, x, st)
        lg = m.logits(c, y)
        mk = (y[..., 1] < 4).float()
        ls = [F.cross_entropy(a.flatten(0, 1), y[..., k].flatten(), reduction="none") for k, a in enumerate(lg)]
        ls[2] = ls[2] * mk.flatten()
        return torch.stack([a.mean() for a in ls]), st
    best, hist, bad = 1e9, [], 0
    t0 = time.time()
    for ep in range(E):
        m.train(); st = None; tot = 0
        roll = int(torch.randint(0, L, (1,)))
        for i in range(n_seg - 1):
            s = slice(roll + i * L, roll + (i + 1) * L)
            with torch.autocast("cuda", dtype=torch.bfloat16):
                l, st = loss(tx[:, s], tp[:, s], ty[:, s], st)
            opt.zero_grad(set_to_none=True); l.sum().backward()
            torch.nn.utils.clip_grad_norm_(m.parameters(), 1.0); opt.step(); sch.step()
            st = st.detach(); tot += float(l.sum().detach()) if i % 50 == 0 else 0
        m.eval(); v = []; st = None
        with torch.no_grad(), torch.autocast("cuda", dtype=torch.bfloat16):
            for i in range(max(wx.shape[1] // L, 1)):
                l, st = loss(wx[:, i * L:(i + 1) * L], wp[:, i * L:(i + 1) * L], wy[:, i * L:(i + 1) * L], st); v.append(l.float().cpu().numpy())
        v = np.mean(v, 0); hist.append(v.tolist())
        print(sym, era, fold, "epoch", ep, "val nll", v.sum().round(4), v.round(3), f"{time.time() - t0:.0f}s", flush=True)
        if v.sum() < best - 1e-4:
            best, bad = v.sum(), 0; keep = {k: a.detach().cpu().clone() for k, a in m.state_dict().items()}
        else:
            bad += 1
            if bad >= 3:
                break
    f.parent.mkdir(parents=True, exist_ok=True)
    raw = [np.concatenate([z["raw_sz"][z["raw_ty"] // 2 == k] for z, _ in D]) for k in range(3)]
    q = np.zeros((3, NSZ, 256), np.int64)  # empirical sizes inside each size bin, by event class
    for k in range(3):
        b = buck(SZ_E, raw[k])
        for j in range(NSZ):
            v = raw[k][b == j]
            q[k, j] = np.quantile(v, np.linspace(0, 1, 256), method="nearest") if len(v) else SZ_E[j]
    torch.save({"m": keep, "q": q, "hist": hist, "n_train": int(len(Y)), "params": sum(a.numel() for a in keep.values()), "train_days": days}, f)


# ------------------------------------------------------------------------------------------------------------ book
# order-level book per run on a dense price array: each level is a FIFO list of orders in a pool
W, POOL, SG = 60000, 1 << 20, 216000  # price levels around the open (ticks), orders, 100-ms grid


@njit(cache=True)
def near(qty, best, side, n):
    s = 0
    for k in range(n):
        p = best - k if side == 0 else best + k
        if 0 <= p < W:
            s += qty[side, p]
    return s


@njit(cache=True)
def nxt(qty, p, side):
    while 0 <= p < W and qty[side, p] <= 0:
        p += -1 if side == 0 else 1
    return p


class Books:
    def __init__(s, B):
        s.qty = np.zeros((B, 2, W), np.int64); s.head = np.full((B, 2, W), -1, np.int32); s.tail = np.full((B, 2, W), -1, np.int32)
        s.osz = np.zeros((B, POOL), np.int32); s.nx = np.full((B, POOL), -1, np.int32); s.pv = np.full((B, POOL), -1, np.int32)
        s.free = np.tile(np.arange(POOL - 1, -1, -1, dtype=np.int32), (B, 1)); s.nfree = np.full(B, POOL, np.int64)
        s.best = np.zeros((B, 2), np.int64)


@njit(cache=True)
def push(qty, head, tail, osz, nx, pv, free, nfree, side, p, q):
    if nfree[0] <= 0 or q <= 0:
        return
    nfree[0] -= 1
    i = free[nfree[0]]
    osz[i] = q; nx[i] = -1; pv[i] = tail[side, p]
    if tail[side, p] >= 0:
        nx[tail[side, p]] = i
    else:
        head[side, p] = i
    tail[side, p] = i; qty[side, p] += q


@njit(cache=True)
def drop(qty, head, tail, osz, nx, pv, free, nfree, side, p, i):
    if pv[i] >= 0: nx[pv[i]] = nx[i]
    else: head[side, p] = nx[i]
    if nx[i] >= 0: pv[nx[i]] = pv[i]
    else: tail[side, p] = pv[i]
    qty[side, p] -= osz[i]
    free[nfree[0]] = i; nfree[0] += 1


@njit(cache=True)
def apply(qty, head, tail, osz, nx, pv, free, nfree, best, ty, off, size, hi_off, tol):
    """One event. Returns 1 if it happened (a cancel needs a resting order inside its distance bin)."""
    side = ty & 1; cls = ty >> 1; opp = 1 - side
    b, a = best[0], best[1]
    if cls == 0:
        own = best[side]
        p = own - off if side == 0 else own + off
        if side == 0 and a < W: p = min(p, a - 1)
        if side == 1 and b >= 0: p = max(p, b + 1)
        if p < 0 or p >= W: return 0
        push(qty, head, tail, osz, nx, pv, free, nfree, side, p, size)
        if (side == 0 and p > b) or (side == 1 and p < a): best[side] = p
        return 1
    if cls == 1:
        own = best[side]
        if own < 0 or own >= W: return 0
        p = -1
        for k in range(off, hi_off):  # first non-empty level from the sampled distance to the end of its bin
            x = own - k if side == 0 else own + k
            if 0 <= x < W and qty[side, x] > 0:
                p = x; break
        if p < 0:
            return 0
        # the resting order of the closest size, newest first; a size of the same bin is the same order (full cancel), otherwise
        # the cancel conserves volume: a larger order is reduced, a smaller one removed and the rest taken from the next
        r = size
        while r > 0 and head[side, p] >= 0:
            i = tail[side, p]; bi = i; bd = 1 << 40; c = 0
            while i >= 0 and c < 200:
                e = abs(osz[i] - r)
                if e < bd: bd = e; bi = i
                if e == 0: break
                i = pv[i]; c += 1
            x = osz[bi]
            if x <= r or (tol and np.searchsorted(SZ_E, x, side="right") == np.searchsorted(SZ_E, r, side="right")):
                drop(qty, head, tail, osz, nx, pv, free, nfree, side, p, bi); r = 0 if tol and x >= 0.5 * r else r - x
            else:
                osz[bi] -= r; qty[side, p] -= r; r = 0
        if qty[side, p] <= 0 and p == best[side]: best[side] = nxt(qty, p, side)
        return 1
    # market order (side 0 = buy): hits the opposite side
    p = best[opp]; r = size
    while r > 0 and 0 <= p < W:
        while r > 0 and head[opp, p] >= 0:
            i = head[opp, p]
            if osz[i] <= r:
                r -= osz[i]; drop(qty, head, tail, osz, nx, pv, free, nfree, opp, p, i)
            else:
                osz[i] -= r; qty[opp, p] -= r; r = 0
        if qty[opp, p] <= 0: p = nxt(qty, p, opp)
    best[opp] = p
    return 1


@njit(cache=True)
def step_all(qty, head, tail, osz, nx, pv, free, nfree, best, t, act, dt, ty, off, hi_off, size, ref, GB, GA, GQ, gi, cnt, sg, nsg, av, X, t1, tol=True):
    for j in range(len(t)):
        if not act[j]: continue
        t2 = t[j] + dt[j]
        b, a = best[j, 0], best[j, 1]
        ok = b >= 0 and a < W
        while gi[j] < GB.shape[1] and 35100000000000 + gi[j] * 100000000 < min(t2, t1):
            if ok:
                GB[j, gi[j]] = b + ref[j]; GA[j, gi[j]] = a + ref[j]; GQ[j, gi[j], 0] = qty[j, 0, b]; GQ[j, gi[j], 1] = qty[j, 1, a]
            gi[j] += 1
        if t2 >= t1:
            act[j] = False; continue
        done = apply(qty[j], head[j], tail[j], osz[j], nx[j], pv[j], free[j], nfree[j:j + 1], best[j], ty[j], off[j], size[j], hi_off[j], tol)
        if done:
            cnt[j, ty[j]] += 1
            if ty[j] >= 4 and nsg[j] < sg.shape[1]:
                sg[j, nsg[j]] = 1 if ty[j] == 4 else -1; nsg[j] += 1
        d = dt[j] * 1e-9; last = av[j, 2]
        t[j] = t2
        b, a = best[j, 0], best[j, 1]
        bo, ao = b >= 0, a < W
        m = (b + a) / 2.0 if bo and ao else last
        # the next row's features hold the state before the next event; its averages are advanced when the wait is known: the
        # wait is one event (milliseconds), so the averages are advanced here with the elapsed wait
        av[j, 0] += (last - av[j, 0]) * (1 - np.exp(-d / 30.0)); av[j, 1] += (last - av[j, 1]) * (1 - np.exp(-d / 600.0))
        row(X[j], float(b + ref[j]) * 100 if bo else 0.0, float(a + ref[j]) * 100 if ao else 0.0, qty[j, 0, b] if bo else 0, qty[j, 1, a] if ao else 0,
            near(qty[j], b, 0, NEAR) if bo else 0, near(qty[j], a, 1, NEAR) if ao else 0, t[j], m, av[j, 0], av[j, 1], last)
        av[j, 2] = m


NEAR = 5


def opening(sym, d, arr, ref, b0, a0):
    """Fill a book with the real orders resting at 09:45, in time priority."""
    z = np.load(OUT / "data" / f"open_{sym}_{d}.npz")
    for side, p, q in zip(z["side"], z["price"], z["qty"]):
        if (side == 0 and p <= b0 or side == 1 and p >= a0) and 0 <= p - ref < W:
            push(*arr, int(side), int(p - ref), int(q))


def moments(gb, ga, gq, cnt, sg):
    secs = (T1 - T0) / 1e9
    two = (gb > 0) & (ga > 0)
    b, a = gb[two] * 100.0, ga[two] * 100.0
    mid = (a + b) / 2
    s = sg.astype(float) - sg.mean() if len(sg) else np.zeros(1)
    c = [float((s[k:] * s[:-k]).mean() / (s * s).mean()) if len(s) > k + 1 and s.any() else 0.0 for k in (1, 10)]
    lr = np.diff(np.log(mid[::600]))
    return np.array([np.log((cnt[k] + 1) / secs) for k in range(6)] + [np.log1p(np.median(gq[two, 0])), np.log1p(np.median(gq[two, 1])),
                    float(np.mean((a - b) / 100.0))] + c + [np.log((np.sum(np.diff(mid) != 0) + 1) / (secs / 60)), np.log(np.sum(lr * lr) + 1e-12)])


def sim(sym, era, fold, limit=None):
    import torch
    test = [d for d in FOLDS[era][1 - fold] if (OUT / "data" / f"{sym}_{d}.npz").exists()]
    ck = torch.load(OUT / "ckpt" / f"{sym}_{era}_{fold}.pt", weights_only=False)
    dev = "cuda"; m = net().to(dev); m.load_state_dict(ck["m"]); m.eval()
    torch.manual_seed(100 + fold); rng = np.random.default_rng(100 + fold)
    R = [(d, s) for d in test for s in (1, 2)]
    B = len(R); bk = Books(B); ref = np.zeros(B, np.int64); real_n = []
    X = np.zeros((B, NF), np.float32); av = np.zeros((B, 3)); t = np.full(B, T0, np.int64); act = np.ones(B, bool)
    for j, (d, _) in enumerate(R):
        z = np.load(OUT / "data" / f"{sym}_{d}.npz"); real_n.append(len(z["dt"]))
        b0, a0 = int(z["bid0"]) // 100, int(z["ask0"]) // 100
        ref[j] = (a0 + b0) // 2 - W // 2
        arr = lambda: (bk.qty[j], bk.head[j], bk.tail[j], bk.osz[j], bk.nx[j], bk.pv[j], bk.free[j], bk.nfree[j:j + 1])
        for side, v, p0, sg_ in ((0, z["vb"], b0, -1), (1, z["va"], a0, 1)):
            bk.best[j, side] = p0 - ref[j]
        opening(sym, d, arr(), ref[j], b0, a0)
        X[j] = z["X"][0]; av[j] = (a0 + b0) / 2 - ref[j]
    GB = np.zeros((B, SG), np.int64); GA = np.zeros((B, SG), np.int64); GQ = np.zeros((B, SG, 2), np.int64); gi = np.zeros(B, np.int64)
    cnt = np.zeros((B, 6), np.int64); sg = np.zeros((B, 4_000_000), np.int8); nsg = np.zeros(B, np.int64)
    OH = np.r_[OFF_E[1:], 40000]; DH = np.r_[DT_E[1:], 6e11]; q = ck["q"]
    cap = int(4 * max(real_n))  # a run with more than four times the real number of events is stopped and reported
    prev = torch.zeros((B, 1, 4), dtype=torch.long, device=dev); st = None; n = 0; tt = time.time()

    @torch.no_grad()
    def one(prev, x, st, g):
        c, st = m.enc(prev, x, st)
        c = c[:, 0]; out = []
        for k, hd in enumerate(m.heads):
            y = (torch.log_softmax(hd(c), -1) + g[k]).argmax(-1)
            out.append(y)
            if k < 3:
                c = torch.cat([c, m.e[k](y)], -1)
        return torch.stack(out, 1), st
    K = 4096
    while act.any() and n < cap:
        if n % K == 0:
            G = [-torch.log(-torch.log(torch.rand((K, B, s), device=dev).clamp_(1e-12, 1 - 1e-7))) for s in (NDT, NTY, NOF, NSZ)]
            U = rng.random((K, B, 3))
        i = n % K
        y, st = one(prev, torch.from_numpy(X).to(dev)[:, None], st, [g[i] for g in G])
        prev = y[:, None]; yc = y.cpu().numpy(); u = U[i]
        lo, hi = DT_E[yc[:, 0]], DH[yc[:, 0]]
        dt = np.where(yc[:, 0] == 0, 0, np.where(yc[:, 0] == 1, 1 + u[:, 0] * 299, lo * (hi / np.maximum(lo, 1)) ** u[:, 0])).astype(np.int64)
        ol, oh = OFF_E[yc[:, 2]], OH[yc[:, 2]]
        off = ol + (u[:, 1] * (oh - ol)).astype(np.int64)
        can = (yc[:, 1] >> 1) == 1
        off = np.where(can, np.maximum(ol, 0), off)
        size = q[yc[:, 1] >> 1, yc[:, 3], (u[:, 2] * 256).astype(int)]
        step_all(bk.qty, bk.head, bk.tail, bk.osz, bk.nx, bk.pv, bk.free, bk.nfree, bk.best, t, act, dt, yc[:, 1], off, oh, size, ref, GB, GA, GQ, gi, cnt, sg, nsg, av, X, T1)
        n += 1
        if n % 200000 == 0 or n == 3000:
            print(sym, era, fold, n, f"{time.time() - tt:.0f}s", "clock h", ((t - T0) / 3.6e12).round(2).tolist(), "spread", (bk.best[:, 1] - bk.best[:, 0]).tolist(), flush=True)
        if limit and n >= limit:
            break
    res = []
    for j, (d, s) in enumerate(R):
        k = gi[j]
        res.append({"day": d, "seed": s, "complete": bool(not act[j]), "hours": float((t[j] - T0) / 3.6e12), "events": int(cnt[j].sum()),
                    "m": moments(GB[j, :k], GA[j, :k], GQ[j, :k], cnt[j], sg[j, :nsg[j]]).tolist() if k > 1300 else None})
    f = OUT / "sim" / f"{sym}_{era}_{fold}.json"; f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"runs": res, "ms_per_step": 1e3 * (time.time() - tt) / n, "val": ck["hist"], "params": ck["params"]}))
    print("done", sym, era, fold, n, f"{time.time() - tt:.0f}s", flush=True)


if __name__ == "__main__":
    a = sys.argv
    if a[1] == "export":
        for u in a[2].split(","):
            export(*u.split("/"))
    elif a[1] == "train" and a[2].startswith("SIM-"):  # a simulation queued behind the training units of a running job
        y = a[2][4:]
        while not (OUT / "ckpt" / f"{y}_{a[3]}_{a[4]}.pt").exists():
            time.sleep(30)
        time.sleep(5)
        sim(y, a[3], int(a[4]))
    elif a[1] == "train" and a[2].startswith("SEAL-"):  # sealed stocks: wait for the exported days, train, simulate
        y = a[2][5:]
        ready = OUT / "ready" / f"{y}_{a[3]}"  # holds the number of days of the stock-era
        while not ready.exists():
            time.sleep(30)
        have = [d for x in FOLDS[a[3]] for d in x if (OUT / "data" / f"{y}_{d}.npz").exists() and (OUT / "data" / f"open_{y}_{d}.npz").exists()]
        assert len(have) == int(ready.read_text()), (y, a[3], len(have), ready.read_text())
        train(y, a[3], int(a[4]))
        sim(y, a[3], int(a[4]))
    elif a[1] == "train":
        train(a[2], a[3], int(a[4]))
    elif a[1] == "sim":
        sim(a[2], a[3], int(a[4]), int(a[5]) if len(a) > 5 else None)
