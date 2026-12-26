import os, time, sys, numpy as np, torch
sys.path.insert(0, "/home/s24124/mscl_v2/python")
os.environ.setdefault("NNOUT", "/home/s24124/mscl_v2/data/neural")
from mscl_v2.rank import neural_arm as A
from mscl_v2.baselines.neural_tf import TF
ck = torch.load(TF / "ckpt" / "AMAT_A_0.pt", weights_only=False, map_location="cpu")
B = int(sys.argv[1]) if len(sys.argv) > 1 else 256
G = A.Gen(ck, B)
G.n[:] = 600
G.pos[:] = torch.arange(512, device="cuda")[None] + 88
prev = np.zeros((B, 4), np.int64); x = np.zeros((B, 10), np.float32); u = np.random.rand(B, 4)
for mode in ("0", "1"):
    os.environ["TFX_GRAPH"] = mode
    G.step(prev, x, u); torch.cuda.synchronize()
    t = time.time()
    for _ in range(50):
        G.step(prev, x, u)
    torch.cuda.synchronize()
    print("graph", mode, "B", B, f"{(time.time() - t) / 50 * 1e3:.2f} ms/step", flush=True)
# component timing (eager)
m = G.m; F = torch.nn.functional
with torch.no_grad(), torch.autocast("cuda", dtype=torch.bfloat16):
    q = torch.randn(B, 12, 1, 64, device="cuda", dtype=torch.bfloat16)
    bias = torch.zeros(B, 12, 1, 512, device="cuda", dtype=torch.bfloat16)
    for name, fn in [("sdpa+mask", lambda: F.scaled_dot_product_attention(q, G.kc[0], G.vc[0], attn_mask=bias)),
                     ("sdpa nomask", lambda: F.scaled_dot_product_attention(q, G.kc[0], G.vc[0])),
                     ("manual", lambda: torch.softmax((q @ G.kc[0].transpose(-1, -2)).float() * 0.125 + bias.float(), -1).to(q.dtype) @ G.vc[0]),
                     ("index_put", lambda: G.kc[0].__setitem__((G.ar, slice(None), G.n % 512), q[:, :, 0]))]:
        fn(); torch.cuda.synchronize(); t = time.time()
        for _ in range(100):
            fn()
        torch.cuda.synchronize()
        print(f"{name:12s} {(time.time() - t) / 100 * 1e3:.3f} ms per layer-call", flush=True)
    z = torch.randn(B, 1, 768, device="cuda", dtype=torch.bfloat16)
    b = m.blocks[0]
    for name, fn in [("mlp", lambda: b.mlp(z)), ("qkv", lambda: b.qkv(b.n1(z)))]:
        fn(); torch.cuda.synchronize(); t = time.time()
        for _ in range(100):
            fn()
        torch.cuda.synchronize()
        print(f"{name:12s} {(time.time() - t) / 100 * 1e3:.3f} ms per layer-call", flush=True)
