# Stage 8, increment 3: M2 and M3 from Python

Status: committed together with increments 4 and 5 (one commit). It builds on increment 2 (ed46985).

## 1. Summary

| Item | What | Result |
|---|---|---|
| Calibrated background from Python | `Simulation.add_flow_background(model, params, component=0)`: M0, M1, M2, M3 of Stage 7, with parameters given as a dict, JSON text or the calibration's file | Same generators and random streams as `flow-sim` |
| Background agents from Python | `Simulation.add_background_agents(config)`: L-B executors and L-C market makers (`mscl_agents::AgentsConfig`) | Must come before any strategy (enforced) |
| Warm start and set-ups | `mscl_v2.scenario.closed_loop(day, sym, model=, params=, t0=, agents=)`: real book until t0, then the model; `scenario.replay(...)`: M2 replay with injection | Strategies start at t0 with a Glimpse snapshot |
| Twin test | `flow-sim --hash` (new) against the Python set-up, INTC 30 Dec 2019, 10:00–10:02 | **Identical event-log SHA-256** for M3 + labc agents, M3, M2, M1 and M0; identical model and agent statistics |
| Paired runs | A strategy attached after the background leaves the background's streams unchanged | Engine events identical with and without a listening strategy (CL-2) |
| End to end | A Python strategy quoting and taking in M3 + agents, and in M2 | Acks and fills; account audit (T-18) passes; the view equals the audit oracle after every packet (T-19) |

## 2. API

```python
from mscl_v2 import scenario
sim = scenario.closed_loop("data/nasdaq/itch/2019-12-30", "INTC", model="m3",
                           params="data/flow/params/m3qdrx/INTC/loo_2019-12-30.json", t0="10:00", seed=7,
                           agents=agents_config)          # dict, JSON text, path, or None
owner = sim.add_strategy(MyStrategy(), "colo_typical", "mbo")
sim.run_until(scenario.hhmm("15:45"))
sim.background_stats()   # model statistics per background (as flow-sim's summary)
sim.agents_summary()     # market makers, metaorders, probes
```

* **Order of installation.** The background, then the agents, then strategies. The agents' random streams follow
  their owner ids (`STRATEGY_BASE + owner`), so installing them first makes the background of a run with a strategy
  share its streams with the run without it. This is the common-random-numbers pairing that EXP-5 and EXP-6 rely on.
  `add_background_agents` after a strategy raises.
* **Random streams.** Component c takes arrivals `LA_ARRIVALS`/c and marks `LA_MARKS`/5c…5c+4 (M0: 5c only);
  component 0 is `flow-sim`'s. The Poisson test background takes `LA_ARRIVALS`/c and `LA_MARKS`/c. Two components
  that would share a stream are refused, and a failed call takes nothing (CL-3 found and fixed that a refused
  parameter file still reserved its streams).
* **Run record.** `config()` lists the background with the parameters' SHA-256 and path, and the agents with their
  configuration's SHA-256 and owner ids.

## 3. Tests (`python/tests/test_closed_loop.py`)

| Test | Checks | Result |
|---|---|---|
| CL-1 (×5) | `flow-sim … --hash` vs `scenario.closed_loop`, seeds 7–11: M3 (m3qdrx) + labc agents, M3 (m3qdr), M2, M1, M0 | Same SHA-256, model statistics and agent statistics |
| CL-2 | Background + agents with and without a listening MBO strategy (out_dir event tables) | Engine events identical (> 10 000) |
| CL-3 | Agents after a strategy; model name vs parameter blocks; unknown model; stream clash with flow and noise backgrounds; path as str; missing file | Errors as specified |
| CL-4 | Python strategy quoting every 2 s and taking every 5 s in M3 + agents, `audit=True`, packet callbacks | Acks and fills; `audit_account`; view = oracle at every sampled packet |
| CL-5 | `scenario.replay` (M2) with the same strategy | Acks; account audit |
| CL-6 | `hhmm` | |

## 4. Other changes

* `flow-sim --hash`: the kernel's event-log hash in the summary (`log_sha256`), through a `Fanout` with the flow
  observer.
* `crates/mscl-py` depends on `mscl-flow` and `mscl-agents`.
* `python/tests/test_bindings.py` P-10: the `Simulation` surface gains `add_flow_background`,
  `add_background_agents`, `background_stats`, `agents_summary`.

## 5. Tests run

| Suite | Result |
|---|---|
| `cargo test --release --workspace` | 113 passed, 0 failed, 2 ignored |
| `cargo clippy --release --workspace --all-targets` | no warnings |
| `pytest python/tests` | 68 passed (increment 2: 58); new: CL-1 (5 cases) … CL-6 |

## 6. Next

Increment 4: reference strategies, smoke scenarios, run record of the accounting series, execution metrics.
