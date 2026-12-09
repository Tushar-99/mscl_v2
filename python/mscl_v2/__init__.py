"""MSCL v2: limit-order-book simulator for pre-deployment strategy testing.

The compiled core (`mscl_v2._core`, Rust via PyO3) provides:
* `Simulation`: engine, event kernel, market-data publisher, strategies, background and scripts;
* `Context`, `BookView`: what a strategy holds (local time, its delivered view of the market, actions, RNG);
* `MarketData`, `TradePrint`, `ExecReport`: delivered messages;
* `Position`, `Order`: snapshots of a strategy's account (`ctx.position`, `ctx.orders`; Stage 8).

Units: prices are integers in 1e-4 currency units (`PRICE_SCALE`); times are integer ns since midnight, exchange
clock. A strategy is any object with some of the callbacks in `Strategy`; see `strategy_interface.md`.

The pure-Python reference matching engine (differential testing) lives in `mscl_v2.ref_engine`.
"""

from __future__ import annotations

from typing import Protocol

try:
    from ._core import (  # noqa: F401
        PRICE_SCALE,
        BookView,
        Context,
        ExecReport,
        MarketData,
        Order,
        Position,
        Simulation,
        TradePrint,
        __version__,
    )
except ImportError as e:  # the reference engine works without the compiled core
    _core_error = e
    PRICE_SCALE = 10_000

NS_PER_S = 1_000_000_000
OPEN_NS = 34_200 * NS_PER_S  # 09:30
CLOSE_NS = 57_600 * NS_PER_S  # 16:00


def price(dollars: float) -> int:
    """Currency amount → integer price units (rounded to the nearest unit)."""
    return round(dollars * PRICE_SCALE)


def dollars(p: int) -> float:
    """Integer price units → currency amount."""
    return p / PRICE_SCALE


class Strategy(Protocol):
    """Callbacks a strategy may define (all optional; `on_packet` only with `add_strategy(..., batch=True)`).

    Keep the `Context` passed to `on_start`; it is the only handle on the simulation. Actions are valid only inside
    callbacks and reach the exchange after the strategy's computation delay and entry latency.
    """

    def on_start(self, ctx: Context) -> None: ...
    def on_market_data(self, msg: MarketData) -> None: ...
    def on_trade(self, msg: TradePrint) -> None: ...
    def on_execution_report(self, rpt: ExecReport) -> None: ...
    def on_timer(self, t_ns: int, tag: str) -> None: ...
    def on_session(self, state: str) -> None: ...
    def on_packet(self, msgs: list[MarketData]) -> None: ...
    def on_end(self) -> None: ...
