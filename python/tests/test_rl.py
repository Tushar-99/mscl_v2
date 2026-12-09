"""Gymnasium adapter (RL-1…RL-7, reports/stage8_increment5.md)."""

from __future__ import annotations

import threading
from pathlib import Path

import numpy as np
import pytest

gym = pytest.importorskip("gymnasium")
from mscl_v2 import rl  # noqa: E402

NS = rl.NS
ROOT = Path(__file__).resolve().parents[2]
DAY_ROOT = ROOT / "data/nasdaq/itch"
T10 = 36_000 * NS


def splits(**kw):
    tr = rl.Split((("SYN", "2019-01-30"), ("SYN", "2019-03-27")), T10, T10 + 600 * NS)
    tu = rl.Split((("SYN", "2019-05-30"),), T10, T10 + 600 * NS)
    te = rl.Split((("SYN", "2019-12-30"),), T10, T10 + 600 * NS)
    return rl.Splits(train=kw.get("train", tr), tune=kw.get("tune", tu), test=kw.get("test", te))


def env(**kw):
    return rl.MSCLEnv(splits(), rl.noise_factory(), episode_s=kw.pop("episode_s", 20.0), decision_s=1.0, **kw)


def test_rl1_splits_enforce_c01():
    with pytest.raises(ValueError, match="share dates"):
        splits(test=rl.Split((("SYN", "2019-03-27"),)))
    with pytest.raises(ValueError, match="later than"):
        splits(test=rl.Split((("SYN", "2019-04-01"),)))
    with pytest.raises(ValueError, match="at least one"):
        rl.Split(())
    s = splits()
    assert [n for n, _ in s.items()] == ["train", "tune", "test"]


def test_rl2_test_resets_refused_while_training_and_phases_only_move_forward():
    e = env()
    with pytest.raises(PermissionError, match="refused"):
        e.reset(seed=1, options={"split": "test"})
    with pytest.raises(PermissionError, match="refused"):
        e.reset(seed=1, options={"split": "tune"})  # tune data only in the tune phase
    e.reset(seed=1)
    e.begin("tune")
    obs, info = e.reset(seed=1, options={"split": "tune"})
    assert info["episode"].date == "2019-05-30"
    e.begin("test")
    with pytest.raises(PermissionError, match="refused"):
        e.reset(seed=1, options={"split": "train"})
    with pytest.raises(PermissionError, match="go back"):
        e.begin("train")
    obs, info = e.reset(seed=2)
    assert info["episode"].split == "test" and info["episode"].date == "2019-12-30"
    with pytest.raises(ValueError, match="starts in the train or tune"):
        rl.MSCLEnv(splits(), rl.noise_factory(), phase="test")
    e.close()


def run_episode(e, seed, policy, infos=None):
    obs, info = e.reset(seed=seed)
    traj = [(obs.copy(), 0.0)]
    if infos is not None:
        infos.append(info)
    done = False
    steps = 0
    while not done:
        a = policy(obs, steps)
        obs, r, done, trunc, info = e.step(a)
        assert not trunc
        traj.append((obs.copy(), r))
        if infos is not None:
            infos.append(info)
        steps += 1
    return traj, info


def test_rl3_random_policy_episode_end_to_end():
    e = env(episode_s=30.0)
    rng = np.random.default_rng(0)
    infos = []
    traj, info = run_episode(e, 7, lambda o, k: int(rng.integers(3)), infos)
    assert len(traj) == 30  # decisions at start + 0.5 s, + 1.5 s, …, + 29.5 s
    for obs, r in traj:
        assert e.observation_space.contains(obs)
        assert np.isfinite(r)
    res = info["result"]
    assert res["audit_account"] is True and res["fills"] > 0
    # the rewards add up to the change of the marked P&L between the first and the last decision
    total = sum(r for _, r in traj)
    assert total == pytest.approx((infos[-1]["marked"] - infos[0]["marked"]) / 1e4, abs=1e-9)
    assert any(x["position"] != 0 for x in infos)
    with pytest.raises(RuntimeError, match="reset"):
        e.step(0)
    e.close()


def test_rl4_same_seed_same_episode():
    def roll(seed):
        e = env()
        out = run_episode(e, seed, lambda o, k: (k % 3))[0]
        e.close()
        return out
    a, b, c = roll(11), roll(11), roll(12)
    assert all(np.array_equal(x[0], y[0]) and x[1] == y[1] for x, y in zip(a, b))
    assert not all(np.array_equal(x[0], y[0]) for x, y in zip(a, c))


def test_rl5_reset_mid_episode_stops_the_worker():
    e = env(episode_s=60.0)
    e.reset(seed=3)
    for _ in range(5):
        e.step(1)
    n = threading.active_count()
    traj, info = run_episode(e, 4, lambda o, k: 0)
    assert info["result"]["audit_account"] is True
    assert threading.active_count() <= n
    with pytest.raises(ValueError, match="not in"):
        e.reset(seed=5)
        e.step(7)
    e.close()


def test_rl6_gymnasium_env_checker():
    from gymnasium.utils.env_checker import check_env
    e = env(episode_s=5.0)
    check_env(e, skip_render_check=True)
    e.close()


@pytest.mark.skipif(not (DAY_ROOT / "2019-12-30/INTC.arrow").exists(), reason="needs the development day 2019-12-30")
def test_rl7_closed_loop_episode_on_a_real_day():
    params = ROOT / "data/flow/params/m3qdrx/INTC/loo_2019-12-30.json"
    from mscl_v2.exp import abm_calib as ab
    s = rl.Splits(train=rl.Split((("INTC", "2019-12-30"),), T10, T10 + 3600 * NS),
                  test=rl.Split((("INTC", "2020-01-30"),)))
    e = rl.MSCLEnv(s, rl.closed_loop_factory(DAY_ROOT, lambda sym, d, draw: params,
                                             lambda sym, d, draw: ab.agents_config(ab.X0, 1.5, "labc")),
                   episode_s=30.0, decision_s=2.0, risk={"max_position": 300})
    rng = np.random.default_rng(1)
    traj, info = run_episode(e, 1, lambda o, k: int(rng.integers(3)))
    assert len(traj) == 15
    assert info["result"]["audit_account"] is True
    assert info["result"]["config"]["components"][0]["kind"] == "itch_replay"
    e.close()
