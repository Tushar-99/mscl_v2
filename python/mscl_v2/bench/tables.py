"""Loading the flow observer's tables (`crates/mscl-flow`, written by `flow-extract` for real days and `flow-sim`
for simulations). Real and simulated units are loaded and windowed by the same code.

A *unit* is one stock-day window (design D-D, `benchmark_design.md` §2): the flow rows, order lifetimes and grid
samples whose time lies in [t0, t1), plus the run summary (`<stem>.flow.json`).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pyarrow.ipc as ipc

NS = 1_000_000_000
T_0945 = 35_100 * NS
T_1545 = 56_700 * NS
TICK = 100  # $0.01 in 1e-4 price units (all development stocks trade above $1)

ADD, CANCEL, PCANCEL, MKT, SESSION = 1, 2, 3, 4, 5
END_CENSORED, END_CANCEL, END_EXEC, END_REPLACE = 0, 1, 2, 3


def _read(path: Path, cols: list[str] | None = None) -> dict[str, np.ndarray]:
    """Arrow IPC file → dict of numpy arrays (nullable integer columns become float with NaN)."""
    with ipc.open_file(path) as f:
        t = f.read_all()
    out = {}
    for name in cols or t.schema.names:
        c = t.column(name)
        if c.null_count:
            out[name] = c.to_numpy(zero_copy_only=False).astype(float)
        else:
            out[name] = c.to_numpy()
    return out


@dataclass
class Unit:
    """One stock-day window of flow tables."""

    stem: Path
    t0: int
    t1: int
    summary: dict
    flow: dict[str, np.ndarray]
    orders: dict[str, np.ndarray]
    grid: dict[str, np.ndarray]

    @property
    def secs(self) -> float:
        return (self.t1 - self.t0) / NS


def load_unit(
    stem: str | Path,
    t0: int = T_0945,
    t1: int = T_1545,
    parts=("flow", "orders", "grid"),
    flow_cols=None,
    orders_alive: bool = False,
) -> Unit:
    """`flow_cols`: read only these flow columns (plus `ts`). Orders are those born in [t0, t1); with `orders_alive`,
    every order with a known birth alive at some time in [t0, t1) (born before t1, ending after t0)."""
    stem = Path(stem)
    summary = json.loads(Path(f"{stem}.flow.json").read_text())
    data = {}
    for part in ("flow", "orders", "grid"):
        if part not in parts:
            data[part] = {}
            continue
        cols = None
        if part == "flow" and flow_cols is not None:
            cols = sorted(set(flow_cols) | {"ts"})
        d = _read(Path(f"{stem}.{part}.arrow"), cols)
        key = "birth" if part == "orders" else "ts"
        t = d[key]
        if part == "orders" and orders_alive:
            keep = np.isfinite(t) & (t < t1) & (d["end_ts"] > t0)
        else:
            keep = (t >= t0) & (t < t1)  # NaN births (orders resting at the start) are dropped
        data[part] = {k: v[keep] for k, v in d.items()}
    return Unit(stem, t0, t1, summary, data["flow"], data["orders"], data["grid"])
