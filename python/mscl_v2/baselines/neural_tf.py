"""Stronger neural baseline (addendum part 2): a decoder-only transformer event generator, pretrained on the development stocks and
fine-tuned per stock-era and fold, in closed loop with the same order-level book as the recurrent baseline (neural.py).

Same event factorisation as neural.py: an event is (waiting time, type, distance from the same-side best, size), sampled factor by
factor; the network sees the previous events and the book state before the event. Differences: causal self-attention over the last
512 events (8 layers, width 512, 8 heads, linear distance bias so that a sliding window needs no position index), pretraining on all
days of the 24 development stocks (no sealed stock is ever read), fine-tuning on the fold's training days with early stopping.

  pretrain                      -> $NNOUT/tf/pre.pt
  unit SYM ERA FOLD             fine-tune, then simulate the fold's test days (2 seeds)   -> $NNOUT/tf/sim/SYM_ERA_FOLD.json
"""
import glob, json, math, os, sys, time
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).parent))
import neural as N
from neural import (OUT, T0, T1, FOLDS, NDT, NTY, NOF, NSZ, NF, DT_E, OFF_E, SZ_E, W, SG, buck, Books, step_all, opening, moments)

SIZES = {"s": {"d": 512, "layers": 8, "heads": 8, "ctx": 512, "e": 48}, "l": {"d": 768, "layers": 12, "heads": 12, "ctx": 512, "e": 64}}
CFG = dict(SIZES["s"])
TF = OUT / "tf"


def net(c=CFG):
    import torch
    from torch import nn
    import torch.nn.functional as F
    d, H, L, e = c["d"], c["heads"], c["ctx"], c["e"]
    dh, f = d // H, int(8 * d / 3) // 64 * 64
    slopes = torch.tensor([2 ** (-8 * (h + 1) / H) for h in range(H)])

    class Block(nn.Module):
        def __init__(s):
            super().__init__()
            s.n1, s.n2 = nn.RMSNorm(d), nn.RMSNorm(d)
            s.qkv, s.o = nn.Linear(d, 3 * d, bias=False), nn.Linear(d, d, bias=False)
            s.w1, s.w3, s.w2 = nn.Linear(d, f, bias=False), nn.Linear(d, f, bias=False), nn.Linear(f, d, bias=False)

        def mlp(s, z):
            u = s.n2(z)
            return s.w2(F.silu(s.w1(u)) * s.w3(u))

        def forward(s, z, bias):  # whole window: bias (H, T, T) with -inf above the diagonal
            B, T, _ = z.shape
            q, k, v = s.qkv(s.n1(z)).view(B, T, 3, H, dh).permute(2, 0, 3, 1, 4)
            a = F.scaled_dot_product_attention(q, k, v, attn_mask=bias.to(q.dtype))
            z = z + s.o(a.transpose(1, 2).reshape(B, T, d))
            return z + s.mlp(z)

        def step(s, z, kc, vc, slot, bias):  # one new event per run; kc, vc (B, H, L, dh) ring buffers
            B = z.shape[0]
            q, k, v = s.qkv(s.n1(z)).view(B, 1, 3, H, dh).permute(2, 0, 3, 1, 4)
            kc.index_copy_(2, slot, k); vc.index_copy_(2, slot, v)
            a = F.scaled_dot_product_attention(q, kc, vc, attn_mask=bias.to(q.dtype))
            z = z + s.o(a.transpose(1, 2).reshape(B, 1, d))
            return z + s.mlp(z)

    class Net(nn.Module):
        def __init__(s):
            super().__init__()
            s.e = nn.ModuleList([nn.Embedding(n, e) for n in (NDT, NTY, NOF, NSZ)])
            s.inp = nn.Linear(4 * e + NF, d)
            s.blocks = nn.ModuleList([Block() for _ in range(c["layers"])])
            s.nf = nn.RMSNorm(d)
            s.ctx = nn.Sequential(nn.Linear(d + NF, d), nn.SiLU())
            s.heads = nn.ModuleList([nn.Sequential(nn.Linear(d + k * e, d // 2), nn.SiLU(), nn.Linear(d // 2, n)) for k, n in enumerate((NDT, NTY, NOF, NSZ))])
            s.register_buffer("slopes", slopes, persistent=False)

        def embed(s, prev, x):
            return s.inp(torch.cat([emb(prev[..., k]) for k, emb in enumerate(s.e)] + [x], -1))

        def forward(s, prev, x):  # (B, T, 4), (B, T, NF) -> context (B, T, d)
            T = prev.shape[1]
            i = torch.arange(T, device=prev.device)
            dist = (i[:, None] - i[None, :]).float()
            bias = torch.where(dist >= 0, -s.slopes[:, None, None] * dist, float("-inf"))
            z = s.embed(prev, x)
            for b in s.blocks:
                z = b(z, bias)
            return s.ctx(torch.cat([s.nf(z), x], -1))

        def logits(s, c, y):
            out = []
            for k, hd in enumerate(s.heads):
                out.append(hd(c))
                if k < 3:
                    c = torch.cat([c, s.e[k](y[..., k])], -1)
            return out
    return Net()


def nll(m, prev, x, y):
    import torch
    import torch.nn.functional as F
    c = m(prev, x)
    lg = m.logits(c, y)
    mk = (y[..., 1] < 4).float().flatten()
    ls = [F.cross_entropy(a.flatten(0, 1).float(), y[..., k].flatten(), reduction="none") for k, a in enumerate(lg)]
    ls[2] = ls[2] * mk
    return torch.stack([a.mean() for a in ls])


class Windows:
    """random windows of ctx+1 events inside contiguous segments; prev of the first position = the event before it"""
    def __init__(s, X, Y, seg_starts, seg_lens, L, rng):
        s.X, s.Y, s.L, s.rng = X, Y, L, rng
        ok = seg_lens > L + 1
        s.st, s.ln = seg_starts[ok], seg_lens[ok]
        s.w = (s.ln - L - 1) / (s.ln - L - 1).sum()

    def batch(s, B, dev):
        import torch
        g = s.rng.choice(len(s.st), B, p=s.w)
        a = s.st[g] + (s.rng.random(B) * (s.ln[g] - s.L - 1)).astype(np.int64)
        idx = a[:, None] + np.arange(s.L + 1)[None]
        y = s.Y[idx]
        x = s.X[idx[:, 1:]].astype(np.float32)
        return (torch.from_numpy(y[:, :-1].astype(np.int64)).to(dev, non_blocking=True), torch.from_numpy(x).to(dev, non_blocking=True),
                torch.from_numpy(y[:, 1:].astype(np.int64)).to(dev, non_blocking=True))


def fit(m, tr, va, steps, lr, B, dev, log, eval_every, patience, warm=200, cosine=True, val_batches=40, eval0=False):
    import torch
    opt = torch.optim.AdamW(m.parameters(), lr, betas=(0.9, 0.95), weight_decay=0.05)
    sched = lambda i: min(1, (i + 1) / warm) * (0.5 * (1 + math.cos(math.pi * min(i, steps) / steps)) * 0.9 + 0.1 if cosine else 1.0)
    vrng = np.random.default_rng(7); vb = []
    va.rng = vrng
    for _ in range(val_batches):
        vb.append(va.batch(32, dev))
    best, bad, hist, keep, t0 = 1e9, 0, [], None, time.time()
    if eval0:  # the starting weights (pretrained) are a candidate too: fine-tuning is kept only if it helps on validation
        m.eval()
        with torch.no_grad(), torch.autocast("cuda", dtype=torch.bfloat16):
            v = np.mean([nll(m, *b).float().cpu().numpy() for b in vb], 0)
        hist.append([0] + v.tolist()); best = float(v.sum()); keep = {k: a.detach().cpu().clone() for k, a in m.state_dict().items()}
        print(log, "step 0 val nll", round(best, 4), v.round(3), flush=True)
    for i in range(steps):
        for g in opt.param_groups:
            g["lr"] = lr * sched(i)
        m.train()
        p, x, y = tr.batch(B, dev)
        with torch.autocast("cuda", dtype=torch.bfloat16):
            l = nll(m, p, x, y)
        opt.zero_grad(set_to_none=True); l.sum().backward()
        torch.nn.utils.clip_grad_norm_(m.parameters(), 1.0); opt.step()
        if (i + 1) % eval_every == 0 or i == steps - 1:
            m.eval()
            with torch.no_grad(), torch.autocast("cuda", dtype=torch.bfloat16):
                v = np.mean([nll(m, *b).float().cpu().numpy() for b in vb], 0)
            hist.append([i + 1] + v.tolist())
            print(log, "step", i + 1, "train", float(l.sum()), "val nll", round(float(v.sum()), 4), v.round(3), f"{time.time() - t0:.0f}s", flush=True)
            if v.sum() < best - 1e-4:
                best, bad = float(v.sum()), 0; keep = {k: a.detach().cpu().clone() for k, a in m.state_dict().items()}
            else:
                bad += 1
                if bad >= patience:
                    break
    return keep, hist, best


def pretrain(size):
    import torch
    torch.manual_seed(0); dev = "cuda"
    CFG.clear(); CFG.update(SIZES[size])
    f = TF / f"pre_{size}.pt"
    if f.exists():
        return
    Xs, Ys, st, ln, vst, vln, n0 = [], [], [], [], [], [], 0
    for p in sorted(glob.glob(str(OUT / "pre" / "*.npz"))):
        z = np.load(p); X, Y, lens = z["X"], z["Y"], z["lens"]; o = n0 + np.r_[0, np.cumsum(lens)[:-1]]
        hold = (np.arange(len(lens)) % 32) == 31  # 2 of 64 blocks per day held out
        st += [o[~hold]]; ln += [lens[~hold]]; vst += [o[hold]]; vln += [lens[hold]]
        Xs.append(X); Ys.append(Y); n0 += len(Y)
        print("corpus", Path(p).stem, len(Y), flush=True)
    X, Y = np.concatenate(Xs), np.concatenate(Ys)
    rng = np.random.default_rng(0)
    tr = Windows(X, Y, np.concatenate(st), np.concatenate(ln), CFG["ctx"], rng)
    va = Windows(X, Y, np.concatenate(vst), np.concatenate(vln), CFG["ctx"], np.random.default_rng(1))
    m = net().to(dev)
    npar = sum(a.numel() for a in m.parameters()); print("parameters", npar, "events", len(Y), flush=True)
    steps = int(os.environ.get("PRE_STEPS", "12000"))
    keep, hist, best = fit(m, tr, va, steps, 6e-4 if size == "s" else 4e-4, 96, dev, f"pretrain {size}", 500, 4)
    f.parent.mkdir(parents=True, exist_ok=True)
    torch.save({"m": keep, "hist": hist, "params": npar, "events": int(len(Y)), "cfg": dict(CFG), "best": best}, f)


def select():
    """the size with the lower held-out pretraining loss (development stocks only) becomes the baseline"""
    import torch, shutil
    c = {k: torch.load(TF / f"pre_{k}.pt", weights_only=False) for k in SIZES if (TF / f"pre_{k}.pt").exists()}
    k = min(c, key=lambda k: c[k]["best"]); print("selected", k, {a: (b["best"], b["params"]) for a, b in c.items()}, flush=True)
    shutil.copy(TF / f"pre_{k}.pt", TF / "pre.tmp"); os.replace(TF / "pre.tmp", TF / "pre.pt")


def finetune(sym, era, fold):
    import torch
    torch.manual_seed(0); dev = "cuda"
    f = TF / "ckpt" / f"{sym}_{era}_{fold}.pt"
    if f.exists():
        return
    days = [d for d in FOLDS[era][fold] if (OUT / "data" / f"{sym}_{d}.npz").exists()]
    Xs, Ys, st, ln, vst, vln, n0, raws = [], [], [], [], [], [], 0, []
    for d in days:
        z, y = N.load(sym, d); n = len(y); c = int(n * .92)
        Xs.append(z["X"]); Ys.append(y.astype(np.uint8)); st.append(n0); ln.append(c); vst.append(n0 + c); vln.append(n - c); n0 += n
        raws.append((z["raw_sz"], z["raw_ty"]))
    X, Y = np.concatenate(Xs), np.concatenate(Ys)
    tr = Windows(X, Y, np.array(st), np.array(ln), CFG["ctx"], np.random.default_rng(0))
    va = Windows(X, Y, np.array(vst), np.array(vln), CFG["ctx"], np.random.default_rng(1))
    pre = torch.load(TF / "pre.pt", weights_only=False); CFG.clear(); CFG.update(pre["cfg"])
    m = net(CFG).to(dev); m.load_state_dict(pre["m"])
    keep, hist, best = fit(m, tr, va, int(os.environ.get("FT_STEPS", "4000")), 5e-5, 64, dev, f"{sym} {era} {fold}", 100, 6, warm=50, cosine=False, eval0=True)
    raw = [np.concatenate([r[0][r[1] // 2 == k] for r in raws]) for k in range(3)]
    q = np.zeros((3, NSZ, 256), np.int64)
    for k in range(3):
        b = buck(SZ_E, raw[k])
        for j in range(NSZ):
            v = raw[k][b == j]
            q[k, j] = np.quantile(v, np.linspace(0, 1, 256), method="nearest") if len(v) else SZ_E[j]
    f.parent.mkdir(parents=True, exist_ok=True)
    torch.save({"m": keep, "q": q, "hist": hist, "params": pre["params"], "n_train": int(len(Y)), "train_days": days, "pre_best": pre["hist"], "cfg": dict(CFG)}, f)


class Stepper:
    """one sampled event per run per call: ring-buffer attention over the last ctx events, captured as a CUDA graph"""
    def __init__(s, m, B, dev):
        import torch
        s.m, s.B, s.dev, L, H, d = m, B, dev, CFG["ctx"], CFG["heads"], CFG["d"]
        dh = d // H
        s.kc = [torch.zeros(B, H, L, dh, device=dev, dtype=torch.bfloat16) for _ in m.blocks]
        s.vc = [torch.zeros(B, H, L, dh, device=dev, dtype=torch.bfloat16) for _ in m.blocks]
        s.pos = torch.full((L,), -10 ** 9, dtype=torch.long, device=dev)  # absolute index of the event in each slot
        s.n = torch.zeros(1, dtype=torch.long, device=dev)
        s.prev = torch.zeros(B, 1, 4, dtype=torch.long, device=dev)
        s.x = torch.zeros(B, 1, NF, device=dev)
        s.y = torch.zeros(B, 4, dtype=torch.long, device=dev)
        s.graph = None

    def _step(s):
        import torch
        m, L = s.m, CFG["ctx"]
        slot = s.n % L
        s.pos.index_copy_(0, slot, s.n)
        age = (s.n - s.pos).float()
        bias = torch.where((age >= 0) & (age < L), -m.slopes[:, None] * age[None], float("-inf"))[None, :, None, :]
        with torch.autocast("cuda", dtype=torch.bfloat16):
            z = m.embed(s.prev, s.x)
            for b, kc, vc in zip(m.blocks, s.kc, s.vc):
                z = b.step(z, kc, vc, slot, bias)
            c = m.ctx(torch.cat([m.nf(z), s.x], -1))[:, 0]
            out = []
            for k, hd in enumerate(m.heads):
                lg = torch.log_softmax(hd(c).float(), -1)
                g = -torch.log(-torch.log(torch.rand_like(lg).clamp_(1e-12, 1 - 1e-7)))
                yk = (lg + g).argmax(-1); out.append(yk)
                if k < 3:
                    c = torch.cat([c, m.e[k](yk).to(c.dtype)], -1)
        s.y.copy_(torch.stack(out, 1)); s.prev.copy_(s.y[:, None]); s.n.add_(1)

    def __call__(s, X):
        import torch
        s.x.copy_(torch.from_numpy(X)[:, None], non_blocking=False)
        if s.graph is None:
            st = torch.cuda.Stream(); st.wait_stream(torch.cuda.current_stream())
            snap = [t.clone() for t in s.kc + s.vc] + [s.pos.clone(), s.n.clone(), s.prev.clone()]
            with torch.cuda.stream(st), torch.no_grad():
                for _ in range(3):
                    s._step()
            torch.cuda.current_stream().wait_stream(st)
            for t, v in zip(s.kc + s.vc + [s.pos, s.n, s.prev], snap):
                t.copy_(v)
            s.graph = torch.cuda.CUDAGraph()
            with torch.cuda.graph(s.graph), torch.no_grad():
                s._step()
        s.graph.replay()
        return s.y.cpu().numpy()


def sim(sym, era, fold, limit=None):
    import torch
    test = [d for d in FOLDS[era][1 - fold] if (OUT / "data" / f"{sym}_{d}.npz").exists()]
    ck = torch.load(TF / "ckpt" / f"{sym}_{era}_{fold}.pt", weights_only=False)
    CFG.clear(); CFG.update(ck["cfg"]); dev = "cuda"; m = net(CFG).to(dev); m.load_state_dict(ck["m"]); m.eval()
    torch.manual_seed(100 + fold); rng = np.random.default_rng(100 + fold)
    R = [(d, s) for d in test for s in (1, 2)]
    B = len(R); bk = Books(B); ref = np.zeros(B, np.int64); real_n = []
    X = np.zeros((B, NF), np.float32); av = np.zeros((B, 3)); t = np.full(B, T0, np.int64); act = np.ones(B, bool)
    for j, (d, _) in enumerate(R):
        z = np.load(OUT / "data" / f"{sym}_{d}.npz"); real_n.append(len(z["dt"]))
        b0, a0 = int(z["bid0"]) // 100, int(z["ask0"]) // 100
        ref[j] = (a0 + b0) // 2 - W // 2
        arr = lambda: (bk.qty[j], bk.head[j], bk.tail[j], bk.osz[j], bk.nx[j], bk.pv[j], bk.free[j], bk.nfree[j:j + 1])
        bk.best[j, 0], bk.best[j, 1] = b0 - ref[j], a0 - ref[j]
        opening(sym, d, arr(), ref[j], b0, a0)
        X[j] = z["X"][0]; av[j] = (a0 + b0) / 2 - ref[j]
    GB = np.zeros((B, SG), np.int64); GA = np.zeros((B, SG), np.int64); GQ = np.zeros((B, SG, 2), np.int64); gi = np.zeros(B, np.int64)
    cnt = np.zeros((B, 6), np.int64); sg = np.zeros((B, 4_000_000), np.int8); nsg = np.zeros(B, np.int64)
    OH = np.r_[OFF_E[1:], 40000]; DH = np.r_[DT_E[1:], 6e11]; q = ck["q"]
    cap = int(4 * max(real_n))
    stp = Stepper(m, B, dev); n = 0; tt = time.time(); K = 4096
    while act.any() and n < cap:
        if n % K == 0:
            U = rng.random((K, B, 3))
        yc = stp(X); u = U[n % K]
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
    if limit:
        print("test run", n, f"{1e3 * (time.time() - tt) / n:.3f} ms/step"); return
    f = TF / "sim" / f"{sym}_{era}_{fold}.json"; f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"runs": res, "ms_per_step": 1e3 * (time.time() - tt) / n, "val": ck["hist"], "params": ck["params"]}))
    print("done", sym, era, fold, n, f"{time.time() - tt:.0f}s", flush=True)


if __name__ == "__main__":
    a = sys.argv
    if a[1] == "pretrain":
        for k in a[2].split(","):
            pretrain(k)
        select()
    elif a[1] == "unit":
        while not (TF / "pre.pt").exists():
            time.sleep(60)
        finetune(a[2], a[3], int(a[4])); sim(a[2], a[3], int(a[4]))
    elif a[1] == "finetune":
        finetune(a[2], a[3], int(a[4]))
    elif a[1] == "sim":
        sim(a[2], a[3], int(a[4]), int(a[5]) if len(a) > 5 else None)
