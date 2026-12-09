"""Reference strategies, smoke scenarios and execution metrics (RS-1…RS-9, reports/stage8_increment4.md).

The metric functions are checked on synthetic fills against values worked out by hand; the strategies run end to end
in M2 (replay) and M3 (closed loop with the Stage 7 agents) on a real day, and through the six adverse smoke
scenarios, with the accounting identity audited after each run.
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest

import mscl_v2 as m
from mscl_v2 import execution as X
from mscl_v2 import reference, smoke
from mscl_v2.strategies import EXECUTION, REFERENCE

ROOT = Path(__file__).resolve().parents[2]
DAY = ROOT / "data/nasdaq/itch/2019-12-30"
SYM = "INTC"
PARAMS = ROOT / "data/flow/params/m3qdrx/INTC/loo_2019-12-30.json"
NS = X.NS
HAVE_DAY = (DAY / f"{SYM}.arrow").exists() and PARAMS.exists()


def mkt(bbo, trades=None):
    ts = [t for t, _, _ in bbo]
    return X.Market({"ts": ts, "bid": [b for _, b, _ in bbo], "ask": [a for _, _, a in bbo],
                     "bid_qty": [100] * len(ts), "ask_qty": [100] * len(ts)}, trades)


def fill(t, side, px, qty, cl=1, liq="remove", fee=0.0):
    return {"t": t, "engine_ts": t, "cl_ord_id": cl, "trade_id": 0, "side": side, "price": px, "qty": qty,
            "liquidity": liq, "fee": fee}


# --- metric unit tests ----------------------------------------------------------------------------------------------

def test_rs1_mid_is_a_right_continuous_step_function_and_undefined_on_an_empty_side():
    k = mkt([(10, 990_000, 1_010_000), (20, None, 1_010_000), (30, 1_000_000, 1_020_000)])
    got = k.mid([5, 10, 15, 20, 29, 30, 99])
    assert np.isnan(got[0]) and got[1] == got[2] == 1_000_000
    assert np.isnan(got[3]) and np.isnan(got[4])
    assert got[5] == got[6] == 1_010_000


def test_rs2_implementation_shortfall_by_hand():
    # buy 300 at a 100.00 arrival mid: 200 filled at 100.01 (fee 0.30 $ = 3000 price units... in price units × qty)
    k = mkt([(0, 999_900, 1_000_100), (50, 1_000_900, 1_001_100)],
            {"ts": [5, 6, 7], "price": [1_000_100, 1_000_100, 1_000_500], "qty": [100, 100, 200]})
    f = [fill(5, "B", 1_000_100, 100, cl=1, fee=200.0), fill(6, "B", 1_000_100, 100, cl=2, fee=200.0)]
    r = X.parent_metrics(f, "B", 300, 0, 60, k)
    assert r["executed"] == 200 and r["completion"] == pytest.approx(2 / 3)
    # executed part: (100.01 − 100.00) / 100.00 = 1 bp, weighted by 2/3
    assert r["is_exec_bps"] == pytest.approx(1.0 * 2 / 3)
    # unexecuted third pays the move to the end mid (100.10): 10 bp × 1/3
    assert r["is_opportunity_bps"] == pytest.approx(10.0 / 3)
    # fees 400 price units on a 300 × 1_000_000 notional
    assert r["is_fee_bps"] == pytest.approx(400 / (1_000_000 * 300) * 1e4)
    assert r["is_bps"] == pytest.approx(r["is_exec_bps"] + r["is_opportunity_bps"] + r["is_fee_bps"])
    # market VWAP excludes own fills: only the 200 at 100.05 remain
    assert r["market_vwap"] == pytest.approx(1_000_500)
    assert r["vwap_slippage_bps"] == pytest.approx((1_000_100 - 1_000_500) / 1_000_500 * 1e4)
    # a sell mirrors the sign
    s = X.parent_metrics([fill(5, "S", 999_900, 300)], "S", 300, 0, 60, k)
    assert s["is_bps"] == pytest.approx(1.0) and s["completion"] == 1.0


def test_rs3_effective_and_realised_spread_and_markouts_by_hand():
    # mid 100.00 then 100.02 from t = 1 s on; buy at the ask 100.01 at t = 0.5 s
    k = mkt([(0, 999_900, 1_000_100), (NS, 1_000_100, 1_000_300)])
    r = X.fill_metrics([fill(NS // 2, "B", 1_000_100, 100)], k, horizons=(0.1, 1.0))
    assert r["effective_spread_bps"] == pytest.approx(2.0)
    assert r["markout_0.1s_bps"] == pytest.approx(-1.0)  # mid unchanged: −half spread
    assert r["markout_1s_bps"] == pytest.approx(1.0)     # mid 100.02 at 1.5 s
    assert r["realised_spread_1s_bps"] == pytest.approx(-2.0)
    assert r["remove_qty"] == 100.0


def test_rs4_kaplan_meier_matches_the_empirical_cdf_without_censoring_and_a_hand_case_with_it():
    d = [0.5, 1.5, 2.5, 3.5]
    got = X.km_fill_probability(d, [True] * 4, (1, 2, 3, 4))
    assert got == {1: 0.25, 2: 0.5, 3: 0.75, 4: 1.0}
    # 1 fill at 1, censored at 2, fills at 3 and 3, censored at 5: S(1)=4/5, S(3)=4/5 × (1 − 2/3)
    got = X.km_fill_probability([1, 2, 3, 3, 5], [True, False, True, True, False], (0.5, 1, 2.9, 3, 10))
    assert got[0.5] == 0.0 and got[1] == pytest.approx(0.2) and got[2.9] == pytest.approx(0.2)
    assert got[3] == pytest.approx(1 - 0.8 / 3) and got[10] == pytest.approx(1 - 0.8 / 3)


def test_rs5_market_making_pnl_decomposition_and_accounting_series_agree():
    k = mkt([(0, 999_900, 1_000_100), (5 * NS, 1_000_900, 1_001_100)])
    f = [fill(NS, "B", 999_900, 200, cl=1, liq="add", fee=-40.0),
         fill(2 * NS, "S", 1_000_100, 100, cl=2, liq="add", fee=-20.0)]
    r = X.mm_metrics(f, k, t_end=10 * NS, h_adverse=10.0)
    # captured 1 tick (100 units) a side × 300 shares; mid moved +10 ticks for the inventory after the fills
    assert r["spread_capture"] == pytest.approx(100 * 300)
    assert r["adverse_selection"] == pytest.approx(1_000 * 200 - 1_000 * 100)
    assert r["final_inventory"] == 100 and r["max_abs_inventory"] == 200
    cash = -200 * 999_900 + 100 * 1_000_100
    assert r["pnl"] == pytest.approx(cash + 100 * 1_001_000 + 60.0)
    assert r["pnl"] == pytest.approx(r["spread_capture"] + r["adverse_selection"] + r["inventory_mark"] - r["fees"])
    acc = X.accounting_series(f, k, 0, 10 * NS)
    assert list(acc["position"][:4]) == [0, 200, 100, 100]
    assert acc["pnl"][-1] == pytest.approx(r["pnl"])
    assert acc["cash"][2] == pytest.approx(cash + 60.0)


def test_rs6_order_metrics_counts_rejections_and_chains_replacements(tmp_path):
    from types import SimpleNamespace as O
    orders = [O(cl_ord_id=1, status="replaced", reason=None, replaces=None, tag="passive", sent_ns=0),
              O(cl_ord_id=2, status="filled", reason=None, replaces=1, tag="passive", sent_ns=NS),
              O(cl_ord_id=3, status="cancelled", reason=None, replaces=None, tag="passive", sent_ns=0),
              O(cl_ord_id=4, status="rejected", reason="PostOnlyWouldTake", replaces=None, tag="passive", sent_ns=0),
              O(cl_ord_id=5, status="filled", reason=None, replaces=None, tag="child", sent_ns=0)]
    f = [fill(3 * NS, "B", 1, 100, cl=2), fill(NS, "B", 1, 100, cl=5)]
    r = X.order_metrics(orders, f, t_end=10 * NS, horizons=(1, 3, 10))
    assert r["rejects"] == {"rejected:PostOnlyWouldTake": 1} and r["reject_rate"] == pytest.approx(0.2)
    assert r["n_limit_orders"] == 2  # chain 1→2 and order 3; the rejected and the child are not resting orders
    # chain 1→2 filled 3 s after its first sending; order 3 censored at 10 s
    assert r["fill_probability"] == {"1s": 0.0, "3s": 0.5, "10s": 0.5}
    X.write_accounting(tmp_path / "a.arrow", {"t": np.arange(3), "pnl": np.zeros(3)})
    pa = pytest.importorskip("pyarrow")
    import pyarrow.ipc as ipc
    assert ipc.open_file(str(tmp_path / "a.arrow")).read_all().num_rows == 3
    assert pa is not None


# --- the recorder ---------------------------------------------------------------------------------------------------

def test_rs7_bbo_and_trade_series_are_consistent_and_off_by_default():
    sim = m.Simulation(seed=5, record_bbo=True)
    sim.add_noise_background(1000, m.price(100))
    sim.run_for(30 * NS)
    b, tr = sim.bbo_series(), sim.trade_series()
    t = np.asarray(b["ts"])
    assert len(t) > 100 and len(tr["ts"]) > 10 and np.all(np.diff(t) >= 0)
    both = [(x, y) for x, y in zip(b["bid"], b["ask"]) if x is not None and y is not None]
    assert all(x < y for x, y in both)  # never locked or crossed
    k = X.Market(b, tr)
    # the first print of each batch is at or inside the BBO just before it; later prints of the batch walk the book
    # monotonically (a sweep)
    batches = {}
    for ts, px in zip(tr["ts"], tr["price"]):
        batches.setdefault(ts, []).append(px)
    checked = 0
    for ts, pxs in batches.items():
        d = np.diff(pxs)
        assert np.all(d >= 0) or np.all(d <= 0)
        i = np.searchsorted(k.t, ts, side="left") - 1
        if i >= 0 and np.isfinite(k.bid[i]) and np.isfinite(k.ask[i]):
            assert k.bid[i] <= pxs[0] <= k.ask[i]
            checked += 1
    assert checked > 10
    plain = m.Simulation(seed=5)
    plain.add_noise_background(1000, m.price(100))
    plain.run_for(NS)
    with pytest.raises(RuntimeError, match="record_bbo"):
        plain.bbo_series()
    with pytest.raises(RuntimeError, match="record_bbo"):
        plain.trade_series()


# --- end to end -----------------------------------------------------------------------------------------------------

def test_rs8_smoke_scenarios_pass_for_every_reference_strategy():
    res = smoke.run_all(seed=1)
    assert len(res) == len(REFERENCE) * len(smoke.SCENARIOS)
    bad = [(r["strategy"], r["scenario"], r.get("error"), r["checks"]) for r in res if not r["pass"]]
    assert not bad, bad
    by = {(r["strategy"], r["scenario"]): r["order_outcomes"] for r in res}
    # each adverse condition is actually met: band and session rejects, binding risk limits
    assert any(k.startswith("rejected:PriceBand") for k in by[("twap", "band_rejects")])
    assert any(k.startswith("rejected:Session") for k in by[("twap", "halt_resume")])
    assert any(k.startswith("risk_rejected") for k in by[("twap", "tight_risk")])
    assert any(k.startswith("risk_rejected") for k in by[("avellaneda_stoikov", "tight_risk")])


@pytest.mark.skipif(not HAVE_DAY, reason="needs the development day 2019-12-30 and its M3 parameters")
@pytest.mark.parametrize("mode", ["m2", "m3"])
@pytest.mark.parametrize("name", list(REFERENCE))
def test_rs9_reference_strategies_end_to_end_on_a_real_day(name, mode):
    from mscl_v2.exp import abm_calib as ab
    agents = ab.agents_config(ab.X0, 1.5, "labc") if mode == "m3" else None
    r = reference.run_one(name, mode, DAY, SYM, "10:00", "10:03", seed=3, params=PARAMS, agents=agents,
                          strategy_kw={"qty": 5_000} if name in EXECUTION else None)
    assert r["audit_account"] is True
    assert r["account"]["killed"] is False
    assert r["decisions"] > 0
    if name in EXECUTION:
        p = r["parent"]
        assert 0 <= p["executed"] <= 5_000 and math.isfinite(p["arrival_mid"]) and math.isfinite(p["is_bps"])
        if name != "pov":  # POV caps participation and may leave a remainder at the deadline
            assert p["completion"] > 0.5
        assert r["accounting"]["final_position"] == p["executed"]
    else:
        assert abs(r["accounting"]["final_position"]) <= 5 * 100 + 100
