import json, sys
from mscl_v2.bench.tables import load_unit
from mscl_v2.calib.m1 import lone_stats, lone_oe
p = json.load(open(sys.argv[1]))
for stem in sys.argv[2:]:
    u = load_unit(stem, orders_alive=True)
    r = lone_oe([lone_stats(u)], p)
    print(stem)
    for k, v in r.items():
        print(f"  {k:12s} lone {v['cancels_lone']:6d} exp {v['expected_lone']:8.0f} O/E lone {v['oe_lone']:.2f} other {v['oe_other']:.2f} ratio {v['ratio']:.2f} lone-exp {v['lone_exposure_share']:.3f}")
