"""Pretraining corpus for the transformer baseline: the event arrays of neural.export, for every day of the development stocks,
kept as 64 evenly spaced blocks of 4096 events per day (float16 features) so that the corpus fits in the shared quota.
Sealed stocks are never read.   nn_pre.py SYM  ->  $NNOUT/pre/SYM.npz"""
import os, sys
from pathlib import Path
import numpy as np
sys.path.insert(0, "python"); sys.path.insert(0, str(Path(__file__).parent))
import neural as N
from mscl_v2.bench.tables import load_unit
from mscl_v2.exp.common import real_stem
from mscl_v2.exp.m1_screen import days_with_tables
from mscl_v2.exp import confirm as C
SEALED = {"CSX", "EBAY", "EXC", "MDLZ", "GILD", "MNST", "FAST", "XEL", "AMAT", "ADI", "TXN", "AMGN", "PAYX", "ROST", "MAR", "MCHP",
          "IDXX", "ISRG", "REGN", "VRTX", "INTU", "LRCX", "KLAC", "ORLY", "BKNG"}
NB, BL = 64, 4096


def day_arrays(sym, d):
    u = load_unit(real_stem(sym, d), parts=("flow",)); f = u.flow
    w = np.isin(f["kind"], (1, 2, 4)) & (f["side"] != 0) & (f["ts"] >= N.T0) & (f["ts"] < N.T1)
    f = {k: np.asarray(f[k])[w] for k in ("ts", "kind", "side", "price", "qty", "vis_qty", "bid", "ask", "qb", "qa", "db", "da")}
    bid, ask = np.nan_to_num(f["bid"], nan=0.0), np.nan_to_num(f["ask"], nan=0.0)
    own = np.where(f["side"] > 0, bid, ask)
    off = np.where(own > 0, np.where(f["side"] > 0, bid - f["price"], f["price"] - ask) / 100.0, 0.0)
    typ = np.vectorize({1: 0, 2: 2, 4: 4}.get)(f["kind"]) + (f["side"] < 0)
    sz = np.where(f["kind"] == 4, f["vis_qty"], f["qty"]).astype(np.int64)
    X = N.feats(f["ts"].astype(np.int64), bid, ask, f["qb"].astype(float), f["qa"].astype(float), f["db"].astype(float), f["da"].astype(float))
    dt = np.diff(f["ts"].astype(np.int64), prepend=N.T0)
    Y = np.stack([N.buck(N.DT_E, dt), typ, np.where(f["kind"] == 4, 0, N.buck(N.OFF_E, off)), N.buck(N.SZ_E, sz)], 1).astype(np.uint8)
    return X, Y


if __name__ == "__main__":
    s0 = sys.argv[1]; assert s0 not in SEALED
    out = Path(os.environ["NNOUT"]) / "pre" / f"{s0}.npz"; out.parent.mkdir(parents=True, exist_ok=True)
    XS, YS, DAY = [], [], []
    for s, e in C.stock_eras([s0]):
        for d in days_with_tables(s, e):
            if d == "2025-11-28": continue
            X, Y = day_arrays(s, d); n = len(Y)
            st = np.linspace(0, max(n - BL, 0), NB).astype(int) if n > BL else [0]
            for a in st:
                XS.append(X[a:a + BL].astype(np.float16)); YS.append(Y[a:a + BL]); DAY.append(f"{s}_{d}")
            print(s, d, n, flush=True)
    np.savez_compressed(out, X=np.concatenate(XS), Y=np.concatenate(YS), lens=np.array([len(y) for y in YS]), day=np.array(DAY))
    print("task done", s0, sum(len(y) for y in YS))
