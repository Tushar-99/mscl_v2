#!/bin/bash
# Reproduce one n65 simulation (m3qdrkt, ADBE, 2025-12-08, seed 1) on dgx-b200 and compare the moments exactly.
set -eu
M=/home/s24124/mscl_v2_dgx
B=/tmp/flowsim_repro_$$; cp $M/bin/flow-sim-m7 $B; chmod +x $B
[ "$(sha256sum $B | cut -c1-16)" = 326b9760ee15128f ] || { echo "binary checksum mismatch"; exit 1; }
export PYTHONPATH=$M/python FLOWSIM=$B NUMBA_CACHE_DIR=/tmp/numba_repro_$$
cd $M
echo "on $(hostname) $(date) cpu: $(grep -m1 'model name' /proc/cpuinfo)"
/home/s24124/mscl_v2/.venv/bin/python - <<'PY'
import json
from mscl_v2.exp import confirm as C
r = C._sim(("m3qdrkt", "m3qdrkt", "m3qdr", "ADBE", "2025-12-08", 1, None, 1.5, None))
print(r)
a = json.load(open(C.mom_path("m3qdrkt", "ADBE", "2025-12-08", 1)))["moments"]
b = json.load(open("/home/s24124/mscl_v2_dgx/check/n65_ADBE_2025-12-08_s1.json"))["moments"]
print("IDENTICAL" if a == b else f"DIFFERENT max abs diff {max(abs(x - y) for x, y in zip(a, b))}")
PY
