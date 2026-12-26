"""Diagnostics for the passive-fill bias (development stocks only; not part of the frozen ranking test).

`race`: at each Part A entry time, with no strategy, run each arm for H seconds and measure what a resting order at
the best would face, per side (B = the bid, as seen by a buy order resting there; S = the ask):
  first  'up' if the best first moves away from the opposite side (the order is left behind), 'down' if it is
         consumed (bid falls / ask rises), None if it does not move within H
  t      seconds to that first move
  q0     displayed size at the best at entry
  v_disp, v_hid   volume traded at the entry best (against displayed / hidden orders) before that first move
  mid_H  mid move over H in bp, signed so that + is away from the resting order (adverse for it)
and per run `mids`: the mid every second from 0 to H, in bp of the arrival mid.
    python -m mscl_v2.rank.diag race SYM DAY OUT PROCS [ARMS] [SEEDS]
"""
import json
import os
import sys
import time
from pathlib import Path

import numpy as np

from . import place as P

NS = 1_000_000_000
H = 60
# extra simulator arms for candidate fixes: RANK_EXTRA="name=tag,..." (model m3 with params data/flow/params/<tag>)
# (or "name=model:tag" for another model family, e.g. qr_hf=m1:m1_hf)
for _spec in filter(None, os.environ.get("RANK_EXTRA", "").split(",")):
    _name, _tag = _spec.split("=")
    P.ARMS[_name] = tuple(_tag.split(":")) if ":" in _tag else ("m3", _tag)


def race_child(sim, arm, t_e, eid, seed):
    sim.fork_start(t_e, seed, eid, arm != "real")
    sim.run_until(t_e + H * NS)
    b = sim.bbo_series()
    ts = np.asarray(b["ts"])
    j0 = int(np.searchsorted(ts, t_e, side="right") - 1)
    tr = sim.trade_series()
    tts, tpx, tq, th = (np.asarray(tr[k]) for k in ("ts", "price", "qty", "hidden"))
    out = {"arm": arm, "e": eid, "seed": seed}
    if j0 < 0:
        return out
    bid, ask = np.asarray(b["bid"], float), np.asarray(b["ask"], float)
    m0 = (bid[j0] + ask[j0]) / 2
    jH = int(np.searchsorted(ts, t_e + H * NS, side="right") - 1)
    mH = (bid[jH] + ask[jH]) / 2
    js = np.searchsorted(ts, t_e + np.arange(H + 1) * NS, side="right") - 1
    out["mids"] = [round(float(((bid[j] + ask[j]) / 2 - m0) / m0 * 1e4), 3) for j in js]
    out["half0"] = float((ask[j0] - bid[j0]) / m0 * 1e4 / 2)
    # life of best-price changes in [t_e, t_e + H]: improvements (a new level inside the spread) and retreats (the best
    # level cleared); "back" = the best returned to its old price within 1 s (flicker)
    w = np.nonzero((ts >= t_e) & (ts <= t_e + H * NS))[0]
    fl = {"imp": 0, "imp_back": 0, "ret": 0, "ret_back": 0}
    for px, sgn in ((bid, 1), (ask, -1)):
        for i in w:
            if i == 0 or px[i] == px[i - 1] or not np.isfinite(px[i]) or not np.isfinite(px[i - 1]):
                continue
            kind = "imp" if sgn * (px[i] - px[i - 1]) > 0 else "ret"
            fl[kind] += 1
            k = int(np.searchsorted(ts, ts[i] + NS, side="right"))
            seg = px[i + 1:k]
            if len(seg) and np.any(seg == px[i - 1]):
                fl[kind + "_back"] += 1
    out["flick"] = fl
    for side, px, q, sgn in (("B", bid, b["bid_qty"], 1), ("S", ask, b["ask_qty"], -1)):
        p0 = px[j0]
        after = np.nonzero((ts > t_e) & (px != p0))[0]
        k = int(after[0]) if len(after) else None
        t1 = ts[k] if k is not None else t_e + H * NS
        first = None if k is None else ("up" if sgn * (px[k] - p0) > 0 else "down")
        sel = (tts > t_e) & (tts <= t1) & (tpx == p0)
        out[side] = {"first": first, "t": (t1 - t_e) / NS, "q0": int(q[j0]),
                     "v_disp": int(tq[sel & ~th.astype(bool)].sum()), "v_hid": int(tq[sel & th.astype(bool)].sum()),
                     "mid_H": float(sgn * (mH - m0) / m0 * 1e4), "half": float((ask[j0] - bid[j0]) / m0 * 1e4 / 2)}
    return out


def race_day(sym, day, out, procs, arms=("real", "ours", "hqr", "qr", "pois"), seeds=(1, 2, 3, 4)):
    out = Path(out)
    ts = P.entries(sym, day)
    rows, crashed = [], 0
    t_wall = time.time()
    for arm in arms:
        sim = P.base_sim(arm, sym, day)
        running = {}

        def reap(block):
            nonlocal crashed
            if not running:
                return False
            pid, st = os.waitpid(-1, 0 if block else os.WNOHANG)
            if pid == 0:
                return False
            fd = running.pop(pid)
            data = b""
            while chunk := os.read(fd, 1 << 16):
                data += chunk
            os.close(fd)
            if os.WIFEXITED(st) and os.WEXITSTATUS(st) == 0 and data:
                rows.append(json.loads(data))
            else:
                crashed += 1
            return True

        for eid, t_e in enumerate(ts):
            sim.warm_advance(t_e)
            for seed in ((1,) if arm == "real" else seeds):
                while len(running) >= procs:
                    reap(True)
                r, w = os.pipe()
                pid = os.fork()
                if pid == 0:
                    code = 3
                    try:
                        os.close(r)
                        os.write(w, json.dumps(race_child(sim, arm, t_e, eid, seed), default=lambda x: None).encode())
                        code = 0
                    except BaseException as e:  # noqa: BLE001
                        try:
                            os.write(2, f"child {arm} {eid} {seed}: {e!r}\n".encode())
                        except OSError:
                            pass
                    finally:
                        os._exit(code)
                os.close(w)
                running[pid] = r
                while reap(False):
                    pass
        while running:
            reap(True)
        del sim
        print(f"{sym} {day} {arm}: rows {len(rows)} crashed {crashed} {time.time() - t_wall:.0f} s", flush=True)
    out.write_text(json.dumps({"sym": sym, "day": day, "H": H, "agent": P.AGENT, "rows": rows, "crashed": crashed}))


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[0] == "place":  # Part A runs (place.run_day) with the extra arms available
        P.run_day(a[1], a[2], a[3], int(a[4]), tuple(a[5].split(",")) if len(a) > 5 else tuple(P.ARMS),
                  tuple(int(s) for s in a[6].split(",")) if len(a) > 6 else (1, 2, 3, 4))
    elif a[0] == "race":
        race_day(a[1], a[2], a[3], int(a[4]), tuple(a[5].split(",")) if len(a) > 5 else ("real", "ours", "hqr", "qr", "pois"),
                 tuple(int(s) for s in a[6].split(",")) if len(a) > 6 else (1, 2, 3, 4))
    else:
        raise SystemExit(__doc__)
