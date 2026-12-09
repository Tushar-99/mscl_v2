"""Gymnasium adapter (`strategy_interface.md` §9; Stage 8 increment 5).

`MSCLEnv` wraps one simulation run per episode. A step advances the kernel to the next decision time (a fixed clock
of `decision_s`); the agent acts through the strategy `Context` only, so the information firewall of increment 2 holds
for learned policies as for any strategy.

**Splits (C-01).** Episodes are drawn from `Splits(train=…, tune=…, test=…)`: lists of (symbol, date) with a window of
start times. Construction checks that the splits use disjoint dates and that every test date is later than every
train and tune date (the confirmation block comes last). The environment has a phase that only moves forward,
`train` → `tune` → `test`: test resets are refused until `begin("test")`, after which train and tune resets are refused.
A reset samples (symbol, date, start time, parameter draw, seed) from the split with the environment's generator, so
`reset(seed=s)` reproduces the episode.

**Mechanics.** The simulation object belongs to the thread that creates it (PyO3 `unsendable`), and `Context` actions
are valid only inside a callback. Each episode therefore runs in a worker thread that owns its simulation; a bridge
strategy's timer callback hands the observation to `step` and waits for the action, which it applies through the
`Context`. Only one thread runs at a time (hand-over through queues), so episodes are deterministic.

Pieces supplied by the user (defaults in this module): `make_sim(spec)` builds the simulation (background installed;
`closed_loop_factory`, `replay_factory`, `noise_factory`), `features(ctx, t_frac)` the observation, `act(ctx, action)`
the action mapping, `reward(prev, now)` the reward from two `State`s (`pnl_change`, `shortfall_change`).
"""

from __future__ import annotations

import queue
import threading
from dataclasses import dataclass, field
from typing import Any, Callable

import gymnasium as gym
import numpy as np

NS = 1_000_000_000
PHASES = ("train", "tune", "test")


# ------------------------------------------------------------------------------------------------------------------
# splits


@dataclass(frozen=True)
class Split:
    """Episodes of one split: (symbol, date) pairs, start times uniform in [start_from, start_to] (ns since midnight),
    and the parameter draws to sample from (None = the point estimate)."""

    days: tuple
    start_from: int = 34_200 * NS + 15 * 60 * NS
    start_to: int = 57_600 * NS - 30 * 60 * NS
    draws: tuple = (None,)

    def __post_init__(self):
        object.__setattr__(self, "days", tuple(tuple(d) for d in self.days))
        if not self.days:
            raise ValueError("a split needs at least one (symbol, date)")
        if self.start_to < self.start_from:
            raise ValueError("start_to before start_from")


@dataclass(frozen=True)
class Splits:
    train: Split
    test: Split
    tune: Split | None = None

    def __post_init__(self):
        sets = {n: {d for _, d in s.days} for n, s in self.items()}
        names = list(sets)
        for i, a in enumerate(names):
            for b in names[i + 1:]:
                common = sets[a] & sets[b]
                if common:
                    raise ValueError(f"C-01: splits {a} and {b} share dates {sorted(common)}")
        before = set().union(*(sets[n] for n in names if n != "test"))
        if before and min(sets["test"]) <= max(before):
            raise ValueError(f"C-01: every test date must be later than the train / tune dates "
                             f"(test from {min(sets['test'])}, others to {max(before)})")

    def items(self):
        return [(n, s) for n, s in (("train", self.train), ("tune", self.tune), ("test", self.test)) if s is not None]

    def get(self, name: str) -> Split:
        s = dict(self.items()).get(name)
        if s is None:
            raise KeyError(f"no {name!r} split")
        return s


@dataclass(frozen=True)
class EpisodeSpec:
    split: str
    symbol: str
    date: str
    start_ns: int
    end_ns: int
    draw: Any
    seed: int


# ------------------------------------------------------------------------------------------------------------------
# state, rewards, features, actions


@dataclass
class State:
    """What a reward sees at a decision time (local information only)."""

    t: int
    mid: float | None
    position: int
    cash: float
    fees: float
    extra: dict = field(default_factory=dict)

    @property
    def marked(self) -> float:
        return self.cash + (self.position * self.mid if self.mid is not None else 0.0)


def pnl_change(prev: State, now: State) -> float:
    """Change of the marked-to-mid P&L, in dollars (prices are in 1e-4 $)."""
    return (now.marked - prev.marked) / 1e4


def shortfall_change(arrival_mid: Callable[[], float | None]):
    """Execution reward: minus the change of implementation shortfall against the arrival mid m0, in dollars. The
    shortfall so far is Σ ε (P − m0) q + fees = −cash − position · m0 for either side."""

    def r(prev: State, now: State) -> float:
        m0 = arrival_mid()
        if m0 is None:
            return 0.0
        cost = lambda s: -s.cash - s.position * m0  # noqa: E731
        return -(cost(now) - cost(prev)) / 1e4

    return r


def l1_features(ctx, t_frac: float) -> np.ndarray:
    """[spread (ticks), L1 imbalance, position (lots), open orders, time fraction]; zeros while a side is empty."""
    b, a = ctx.book.best("B"), ctx.book.best("S")
    spread = (a[0] - b[0]) / 100.0 if b and a else 0.0
    imb = (b[1] - a[1]) / (b[1] + a[1]) if b and a and (b[1] + a[1]) > 0 else 0.0
    pos = ctx.position.qty / 100.0
    return np.array([spread, imb, pos, float(len(ctx.orders)), t_frac], dtype=np.float32)


L1_SPACE = gym.spaces.Box(low=np.array([0, -1, -1e4, 0, 0], dtype=np.float32),
                          high=np.array([1e4, 1, 1e4, 1e4, 1], dtype=np.float32), dtype=np.float32)


def taker_actions(lot: int = 100, through_ticks: int = 1):
    """Discrete(3): 0 hold, 1 buy one lot, 2 sell one lot (marketable IOC limited `through_ticks` past the best)."""

    def act(ctx, a):
        a = int(a)
        if a == 0:
            return
        side = "B" if a == 1 else "S"
        opp = ctx.book.best("S" if side == "B" else "B")
        if opp is None:
            return
        px = opp[0] + (through_ticks * 100 if side == "B" else -through_ticks * 100)
        ctx.submit(side, lot, price=max(px, 100), tif="IOC", tag="rl")

    return gym.spaces.Discrete(3), act


# ------------------------------------------------------------------------------------------------------------------
# simulation factories


def noise_factory(rate_per_s: int = 1000, center: int = 1_000_000):
    """Synthetic Poisson background (tests and quick experiments)."""
    from ._core import Simulation

    def make(spec: EpisodeSpec):
        sim = Simulation(seed=spec.seed, run=0, start_ns=spec.start_ns - NS)
        sim.add_noise_background(rate_per_s, center)
        return sim

    return make


def closed_loop_factory(day_root, params: Callable[[str, str, Any], Any], agents: Callable[[str, str, Any], Any] | None
                        = None, model: str = "m3"):
    """M3 / M4 from the real book at the episode start (`scenario.closed_loop`); `params(sym, date, draw)` and
    `agents(sym, date, draw)` give the calibration for a day (for example its leave-one-out fit)."""
    from pathlib import Path

    from . import scenario

    def make(spec: EpisodeSpec):
        a = agents(spec.symbol, spec.date, spec.draw) if agents else None
        return scenario.closed_loop(Path(day_root) / spec.date, spec.symbol, model=model,
                                    params=params(spec.symbol, spec.date, spec.draw), t0=spec.start_ns,
                                    seed=spec.seed, agents=a)

    return make


def replay_factory(day_root):
    """M2 replay with injection from the episode start."""
    from pathlib import Path

    from . import scenario

    def make(spec: EpisodeSpec):
        return scenario.replay(Path(day_root) / spec.date, spec.symbol, warm_until=spec.start_ns,
                               end=spec.end_ns + 5 * NS, seed=spec.seed)

    return make


# ------------------------------------------------------------------------------------------------------------------
# the environment


class _Stop(Exception):
    pass


_STOP = object()


class _Bridge:
    """The strategy inside the simulation: at each decision time it posts the observation and applies the action."""

    def __init__(self, env: MSCLEnv, spec: EpisodeSpec, q_obs, q_act):
        self.env, self.spec, self.q_obs, self.q_act = env, spec, q_obs, q_act
        self.prev: State | None = None

    def on_start(self, ctx):
        self.ctx = ctx
        ctx.set_timer(max(0, self.spec.start_ns + self.env.first_delay_ns - ctx.now_ns), "decide")

    def state(self) -> State:
        c = self.ctx
        p = c.position
        return State(t=c.now_ns, mid=c.book.mid(), position=p.qty, cash=p.cash, fees=p.fees)

    def on_timer(self, t, tag):
        if tag != "decide":
            return
        c = self.ctx
        span = self.spec.end_ns - self.spec.start_ns
        frac = min(1.0, max(0.0, (c.now_ns - self.spec.start_ns) / span))
        now = self.state()
        reward = 0.0 if self.prev is None else float(self.env.reward(self.prev, now))
        self.prev = now
        last = c.now_ns + self.env.decision_ns > self.spec.end_ns
        obs = np.asarray(self.env.features(c, frac), dtype=self.env.observation_space.dtype)
        info = {"t_ns": c.now_ns, "position": now.position, "mid": now.mid, "marked": now.marked}
        self.q_obs.put(("obs", obs, reward, last, info))
        if last:
            c.mass_cancel()
            return
        a = self.q_act.get()
        if a is _STOP:
            raise _Stop()
        self.env.act(c, a)
        c.set_timer(self.env.decision_ns, "decide")


class MSCLEnv(gym.Env):
    """One simulation run per episode; see the module documentation."""

    metadata = {"render_modes": []}

    def __init__(self, splits: Splits, make_sim: Callable[[EpisodeSpec], Any], *, episode_s: float = 300.0,
                 decision_s: float = 1.0, features=l1_features, observation_space=L1_SPACE, actions=None,
                 reward=pnl_change, latency: str = "colo_typical", subscription: str = "mbp:5", risk=None, fees=None,
                 first_delay_s: float = 0.5, phase: str = "train"):
        if phase not in ("train", "tune"):
            raise ValueError("an environment starts in the train or tune phase; use begin('test') to evaluate")
        self.splits, self.make_sim = splits, make_sim
        self.episode_ns, self.decision_ns = int(episode_s * NS), int(decision_s * NS)
        self.first_delay_ns = int(first_delay_s * NS)
        self.features, self.observation_space, self.reward = features, observation_space, reward
        self.action_space, self.act = actions or taker_actions()
        self.latency, self.subscription, self.risk, self.fees = latency, subscription, risk, fees
        self.phase = phase
        self._worker: threading.Thread | None = None
        self._q_obs: queue.Queue | None = None
        self._q_act: queue.Queue | None = None
        self.episode: EpisodeSpec | None = None  # (`spec` is gymnasium's registry spec)
        self.result: dict | None = None
        self._done = True

    # phases (C-01)
    def begin(self, phase: str) -> None:
        """Move to a later phase (train → tune → test); never back."""
        if PHASES.index(phase) < PHASES.index(self.phase):
            raise PermissionError(f"C-01: cannot go back from {self.phase!r} to {phase!r}")
        self.phase = phase

    def _allowed(self, split: str) -> bool:
        return split == "test" if self.phase == "test" else split in ("train", "tune")[: PHASES.index(self.phase) + 1]

    # episode sampling
    def sample_spec(self, split: str) -> EpisodeSpec:
        s = self.splits.get(split)
        r = self.np_random
        sym, date = s.days[int(r.integers(len(s.days)))]
        hi = max(s.start_from, s.start_to - self.episode_ns)
        start = int(r.integers(s.start_from, hi + 1))
        draw = s.draws[int(r.integers(len(s.draws)))]
        seed = int(r.integers(2**31 - 1))
        return EpisodeSpec(split, sym, date, start, start + self.episode_ns, draw, seed)

    # gymnasium API
    def reset(self, *, seed=None, options=None):
        super().reset(seed=seed)
        split = (options or {}).get("split", "test" if self.phase == "test" else "train")
        if not self._allowed(split):
            raise PermissionError(f"C-01: a {split!r} reset is refused in the {self.phase!r} phase")
        self._stop_worker()
        self.episode = self.sample_spec(split)
        self.result = None
        self._q_obs, self._q_act = queue.Queue(), queue.Queue()
        self._worker = threading.Thread(target=self._run, args=(self.episode, self._q_obs, self._q_act), daemon=True)
        self._worker.start()
        obs, _, last, info = self._receive()
        self._done = last
        info["episode"] = self.episode
        return obs, info

    def step(self, action):
        if self._done or self._worker is None:
            raise RuntimeError("step after the end of the episode: call reset()")
        if not self.action_space.contains(action):
            raise ValueError(f"action {action!r} not in {self.action_space}")
        self._q_act.put(action)
        obs, reward, last, info = self._receive()
        self._done = last
        if last:
            self._worker.join(timeout=600)
            info["result"] = self.result
        return obs, reward, last, False, info

    def close(self):
        self._stop_worker()

    # worker
    def _receive(self):
        msg = self._q_obs.get()
        if msg[0] == "error":
            self._done = True
            raise RuntimeError(f"the simulation failed: {msg[1]!r}") from msg[1]
        if msg[0] == "end":  # the run ended before a decision (cannot happen with a valid spec)
            self._done = True
            raise RuntimeError("the episode ended without a decision")
        _, obs, reward, last, info = msg
        return obs, reward, last, info

    def _run(self, spec: EpisodeSpec, q_obs, q_act):
        try:
            sim = self.make_sim(spec)
            bridge = _Bridge(self, spec, q_obs, q_act)
            kw = {}
            if self.risk is not None:
                kw["risk"] = self.risk
            if self.fees is not None:
                kw["fees"] = self.fees
            owner = sim.add_strategy(bridge, self.latency, self.subscription, **kw)
            sim.run_until(spec.end_ns + 2 * NS)
            sim.finish()
            self.result = {"account": sim.account(owner), "audit_account": sim.audit_account(owner),
                           "fills": len(sim.fills(owner)), "config": sim.config()}
        except _Stop:
            return
        except RuntimeError as e:
            if "_Stop" in repr(e) or isinstance(e.__cause__, _Stop):
                return
            q_obs.put(("error", e))
        except Exception as e:  # noqa: BLE001  (reported to the caller of step / reset)
            q_obs.put(("error", e))

    def _stop_worker(self):
        w = self._worker
        if w is not None and w.is_alive():
            self._q_act.put(_STOP)
            w.join(timeout=600)
            if w.is_alive():
                raise RuntimeError("the previous episode's worker did not stop")
        self._worker = None
        self._done = True
