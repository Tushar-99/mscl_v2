"""Agent-based baseline, strengthened (addendum to the sealed protocol, runs/paper/ADDENDUM_BASELINES.md part 2).

ABIDES RMSC04 as in abides_v2.py (same agents, same oracle scaling, same 13 moments), with three changes:
  * a wider space of twelve agent parameters: up to 100k noise agents, 2000 value agents arriving up to 50 times a second in all,
    market makers waking every 1-120 s with their quoting parameters free, and the value agents' mean-reversion appraisal;
  * the pairwise latency matrix of RMSC04 (n x n, which put large markets out of memory) replaced by the same Seattle-New York
    line model kept as one distance per agent: the latency of a message is the light time between sender and receiver,
    exactly the RMSC04 value for every message to or from the exchange, in O(n) memory;
  * the configuration is chosen by CMA-ES on the fold's training days (scripts/paper/abides_cma.py) instead of random draws.
Runs in the ABIDES environment:   abides_v3.py eval OUT.json PRICE_CENTS SEED 'CFG_JSON'"""
import json, os, sys, tempfile, time
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parent))
import abides_v2 as V2  # noqa: E402

# name, low, high, integer (all searched on a log scale)
SPACE = [('num_noise_agents', 500, 100_000, True), ('num_value_agents', 10, 2000, True), ('value_rate', .05, 50., False),
         ('fund_vol_x', .1, 50., False), ('kappa_x', .01, 100., False), ('mm_pov', .002, .5, False), ('mm_num_ticks', 2, 40, True),
         ('mm_wake_s', 1., 120., False), ('mm_level_spacing', .5, 10., False), ('mm_spread_alpha', .05, .95, False),
         ('mm_backstop_quantity', 1, 50_000, True), ('num_momentum_agents', 1, 200, True)]
PUBLISHED = {'num_noise_agents': 1000, 'num_value_agents': 102, 'value_rate': 102 * 5.7e-12 * 1e9, 'fund_vol_x': 1., 'kappa_x': 1., 'mm_pov': .025,
             'mm_num_ticks': 10, 'mm_wake_s': 60., 'mm_level_spacing': 5., 'mm_spread_alpha': .75, 'mm_backstop_quantity': 1, 'num_momentum_agents': 12}


def decode(u):
    """point of the unit cube -> configuration (u is clipped to the cube)"""
    u = np.clip(np.asarray(u, float), 0, 1); c = {}
    for (k, lo, hi, isint), x in zip(SPACE, u):
        v = float(np.exp(np.log(lo) + x * (np.log(hi) - np.log(lo)))); c[k] = int(round(v)) if isint else v
    return c


def encode(c):
    return np.array([np.clip((np.log(max(c[k], lo)) - np.log(lo)) / (np.log(hi) - np.log(lo)), 0, 1) for k, lo, hi, _ in SPACE])


def from_v2(cfg):
    """a configuration of the earlier random search (abides_v2.draw) in this space"""
    c = dict(PUBLISHED)
    if cfg:
        c.update({k: cfg[k] for k in ('num_noise_agents', 'num_value_agents', 'fund_vol_x', 'mm_pov', 'mm_num_ticks', 'mm_wake_s', 'mm_backstop_quantity', 'num_momentum_agents')})
        c['value_rate'] = cfg['num_value_agents'] * cfg['lambda_a'] * 1e9
    return c


class LineLatency:
    """RMSC04's deterministic latency (agents uniform on the 3,866,660 m Seattle-New York line, light time) with positions
    stored per agent instead of as an n x n matrix"""
    def __init__(self, n, rs):
        self.pos = rs.uniform(0.0, 3866660.0, n)

    def get_latency(self, sender_id, recipient_id):
        return int(abs(self.pos[sender_id] - self.pos[recipient_id]) / 299792458.0 * 1e9)


def run(price_cents: int, c: dict, seed: int):
    sys.path.insert(0, str(V2.A))
    import run_abides as R
    R.rmsc04.generate_latency_model = lambda n, latency_type='deterministic': LineLatency(n, np.random.RandomState(seed=np.random.randint(0, 2 ** 32 - 1)))
    ratio = price_cents / 100_000.0
    kw = dict(num_noise_agents=c['num_noise_agents'], num_value_agents=c['num_value_agents'],
              lambda_a=c['value_rate'] / (c['num_value_agents'] * 1e9), kappa=1.67e-15 * c['kappa_x'], mm_pov=c['mm_pov'], mm_num_ticks=c['mm_num_ticks'],
              mm_wake_up_freq=f"{int(round(c['mm_wake_s'] * 1000))}ms", mm_level_spacing=c['mm_level_spacing'], mm_spread_alpha=c['mm_spread_alpha'],
              mm_backstop_quantity=c['mm_backstop_quantity'], num_momentum_agents=c['num_momentum_agents'])
    cfg = R.rmsc04.build_config(seed=seed, date=R.DATE, end_time="15:46:00", stdout_log_level="WARNING", log_orders=False, exchange_log_orders=True,
                                book_logging=False, r_bar=int(price_cents), fund_vol=5e-5 * ratio * c['fund_vol_x'], megashock_mean=1000 * ratio,
                                megashock_var=50_000 * ratio ** 2, **kw)
    t = time.time()
    with tempfile.TemporaryDirectory() as tmp:  # ABIDES names its log directory after the current second
        back = os.getcwd(); os.chdir(tmp)
        try:
            end = R.abides.run(cfg)
        finally:
            os.chdir(back)
    m, n = V2.moments(R.replay(end["agents"][0].order_books["ABM"].history))
    return m, n, time.time() - t


if __name__ == "__main__":
    if sys.argv[1] == "eval":
        out, price, seed, c = Path(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4]), json.loads(sys.argv[5])
        m, n, s = run(price, c, seed)
        out.parent.mkdir(parents=True, exist_ok=True); tmp = out.with_suffix('.part')
        tmp.write_text(json.dumps({"cfg": c, "m": m.tolist(), "rows": n, "seconds": s, "seed": seed, "price_cents": price})); tmp.rename(out)
        print("rows", n, "seconds", round(s), flush=True)
