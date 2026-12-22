"""M7 tests (`python/mscl_v2/exp/m7.py`, `m1::MktTake`; Stage 8 increment 8).

* PM7-1: template block from the real day (INTC 30 Dec 2019): one non-empty list per side and hit-queue bin, at most
  TAKE_MAX each, deterministic; the clear share falls with the queue.
* PM7-2: closed loop (skipped without the data and the `flow-sim` binary): the Stage 7 background with the real day's
  templates, simulated for one hour through the engine, reproduces the templates' law by bin: the share of market
  orders that take the whole displayed queue and the median r = visible executed / queue, from the simulated tables.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import numpy as np
import pytest

from mscl_v2.bench.tables import NS, T_0945, load_unit
from mscl_v2.exp import m7

ROOT = Path(__file__).resolve().parents[2]
REAL = ROOT / "data/flow/real/2019-12-30/INTC"
ITCH = ROOT / "data/nasdaq/itch/2019-12-30"
SIM = ROOT / "target/release/flow-sim"
PARAMS = ROOT / "data/flow/params/m3qdrx/INTC/loo_2019-12-30.json"


def _law(rows: np.ndarray, edges=m7.EDGES):
    """Per bin: (hits, share with r ≥ 1 at one level or more, median r capped at 1)."""
    b = np.searchsorted(np.asarray(edges), rows[:, 1], side="right")
    out = []
    for j in range(len(edges) + 1):
        r = rows[b == j]
        out.append((len(r), float(np.mean((r[:, 2] >= 1) & (r[:, 3] >= 1))) if len(r) else np.nan,
                    float(np.median(np.minimum(r[:, 2], 1))) if len(r) else np.nan))
    return out


def _real_rows():
    if not Path(f"{REAL}.flow.arrow").exists():
        pytest.skip("real flow table absent")
    return m7.take_rows(load_unit(REAL, parts=("flow",)).flow)


def test_pm7_1_template_block():
    rows = _real_rows()
    take, diag = m7.mkt_take(rows)
    take2, _ = m7.mkt_take(rows)
    assert take == take2
    assert take["edges"] == list(m7.EDGES)
    for k in range(2):
        assert len(take["tpl"][k]) == len(m7.EDGES) + 1
        assert all(0 < len(c) <= m7.TAKE_MAX for c in take["tpl"][k])
        cl = diag["clear_share"][k]
        assert cl[0] > 0.7 and cl[-2] < 0.15 and all(a >= b - 0.02 for a, b in zip(cl, cl[1:])), cl


def test_pm7_2_closed_loop_reproduces_templates(tmp_path):
    if not SIM.exists() or not (ITCH / "INTC.arrow").exists() or not PARAMS.exists():
        pytest.skip("flow-sim, ITCH data or parameters absent")
    rows = _real_rows()
    take, _ = m7.mkt_take(rows)
    p = json.loads(PARAMS.read_text())
    p["mkt_take"] = take
    pf = tmp_path / "p.json"
    pf.write_text(json.dumps(p))
    stem = tmp_path / "sim"
    subprocess.run([str(SIM), str(ITCH), "INTC", "--model", "m3", "--params", str(pf), "--from", "09:45", "--to",
                    "10:45", "--seed", "3", "--out", str(stem)], check=True, capture_output=True)
    sim = m7.take_rows(load_unit(stem, t0=T_0945, t1=T_0945 + 3600 * NS, parts=("flow",)).flow)
    # the templates' own law (what the generator draws from), bin by bin
    tpl = np.array([[k, (m7.EDGES[j - 1] if j else 1), *t] for k in range(2)
                    for j, c in enumerate(take["tpl"][k]) for t in c], float)
    checked = 0
    for (n, cl, med), (_, cl_t, med_t) in zip(_law(sim), _law(tpl)):
        if n < 150:
            continue
        checked += 1
        # binomial noise at n ≥ 150 is ≤ 0.04 sd; hidden liquidity and rounding add a little
        assert abs(cl - cl_t) < 0.1, (n, cl, cl_t)
        assert abs(med - med_t) < 0.12, (n, med, med_t)
    assert checked >= 4
