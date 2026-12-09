# Stage 8, increment 5: Gymnasium adapter with split-aware resets

Status: committed together with increments 3 and 4 (one commit).

## 1. Summary

| Item | What | Result |
|---|---|---|
| Environment | `mscl_v2.rl.MSCLEnv(gymnasium.Env)` (`python/mscl_v2/rl.py`): one simulation run per episode; a step advances to the next decision time on a fixed clock (`decision_s`) | Passes gymnasium's `check_env` (RL-6) |
| Splits (C-01) | `Splits(train, tune, test)` of (symbol, date) lists with a start-time window and parameter draws | Construction refuses shared dates and test dates that are not later than every train / tune date (RL-1) |
| Phases | `train` → `tune` → `test`, forward only (`env.begin(phase)`) | Test resets are refused until `begin("test")`; after it, train and tune resets are refused; an environment cannot be built in the test phase (RL-2) |
| Firewall | The agent acts only through a bridge strategy's `Context` | Same information as any strategy (increment 2 audit) |
| Determinism | A reset samples (symbol, date, start, draw, seed) from the environment generator | `reset(seed=s)` reproduces the episode exactly; another seed differs (RL-4) |
| Simulators | `noise_factory` (synthetic), `replay_factory` (M2), `closed_loop_factory` (M3 / M3 + agents from the real book at the episode start) | Random-policy episodes run end to end; the account audit passes (RL-3, RL-7) |

## 2. Design (`strategy_interface.md` §9)

* **Episode.** A reset draws an `EpisodeSpec` (split, symbol, date, start, end, parameter draw, seed) from the split.
  `make_sim(spec)` builds the simulation with its background, and the environment adds the bridge strategy with the
  given latency profile, subscription, risk limits and fees.
* **Threading.** The simulation object belongs to its creating thread (PyO3 `unsendable`). `Context` actions are valid
  only inside a callback. So each episode runs in a worker thread that owns its simulation.
  * At each decision time the bridge's timer callback posts (observation, reward, last, info) and blocks on the action
    queue.
  * `step` posts the action and waits for the next observation.
  * Only one thread runs at a time, so episodes are deterministic.
  * A reset in mid-episode stops the old worker first (RL-5).
* **Observation.** `features(ctx, t_frac)`. The default `l1_features` is [spread in ticks, L1 imbalance, position in
  lots, open orders, time fraction] (`L1_SPACE`).
* **Action.** `act(ctx, a)`. The default `taker_actions()` is Discrete(3): hold, buy one lot, sell one lot (marketable
  IOC, one tick through the opposite best).
* **Reward.** `reward(prev, now)` over two `State`s (time, local mid, position, cash, fees). Defaults:
  * `pnl_change`: the change of the P&L marked to the local mid;
  * `shortfall_change(arrival_mid)`: minus the change of implementation shortfall against the arrival mid,
    −cash − position · m0.
* **End of episode.** The last decision is the first one within `decision_s` of the end; the bridge cancels its open
  orders there.
  * `info["result"]` holds the account, the account audit, the number of fills and the run configuration.
  * `info` at every step holds the time, position, local mid and marked P&L.
* **Name.** The episode is `env.episode`. `env.spec` is Gymnasium's registry spec.
* **Vectorisation** (DR-15): independent environment processes, e.g. `gymnasium.vector.AsyncVectorEnv`. Nothing is
  shared between environments.

## 3. Tests (`python/tests/test_rl.py`)

| Test | What | Result |
|---|---|---|
| RL-1 | Splits sharing a date, or with a test date not later than train / tune, are refused | Pass |
| RL-2 | Test and tune resets refused while training; tune allowed after `begin("tune")`; after `begin("test")` only test resets; no way back; no environment born in the test phase | Pass |
| RL-3 | Random policy, 30-s episode on the synthetic background: 30 decisions, observations in the space, account audit passes, fills > 0, the rewards add up to the change of the marked P&L, step after the end refused | Pass |
| RL-4 | Same seed → identical observations and rewards; another seed → different | Pass |
| RL-5 | Reset after 5 of 60 steps stops the old worker (no thread left behind); an action outside the space is refused | Pass |
| RL-6 | `gymnasium.utils.env_checker.check_env` | Pass |
| RL-7 | Closed loop on a real day: INTC 30 Dec 2019, M3qdrx leave-one-out parameters + labc agents, 30-s episode, decisions every 2 s; account audit passes; the run starts from the real book | Pass |

`gymnasium` (1.4.0 in the development environment) is an optional dependency (`pip install mscl-v2[rl]`); the tests
are skipped without it.

## 4. Limits

* Parameter draws are sampled from the split's list. No posterior over the Stage 7 parameters exists (G7), so a
  split has the point estimate only.
* One environment runs one simulation at a time. Throughput comes from vectorising processes, not threads.
* The adapter is a mechanism. No learned policy is evaluated here; C-01 governs any later RL study.

## 5. Next

Increment 6: EXP-5 on the development data (`reports/stage8_increment6.md`).
