#!/bin/bash
# Confirmation study, scheduling only: era-C agent calibrations (`abm_calib calibrate/evaluate`, exactly as in
# scripts/cluster/n65_confirm.sh KIND=cal: ABM_MODEL=m3qdrkt ABM_BOUNDS=wide, labc, pop 8, gens 16; unchanged code and
# binary from the n65 tree) on dgx-b200. TASKS = "SYM:FOLD ...". CHECK=1: EA fold 0 (done on n65) rerun to compare.
#SBATCH --job-name=mscl2-caldgx
#SBATCH --time=03:00:00
#SBATCH --output=/home/s24124/mscl_v2_dgxcal/logs/caldgx_%j.log
set -eu
C=/home/s24124/mscl_v2_dgxcal
cd $C
B=/tmp/flowsim_caldgx_${SLURM_JOB_ID}; cp /home/s24124/mscl_v2_dgx/bin/flow-sim-m7 $B; chmod +x $B
[ "$(sha256sum $B | cut -c1-16)" = 326b9760ee15128f ] || { echo "binary checksum mismatch"; exit 1; }
export PYTHONPATH=$C/python FLOWSIM=$B NUMBA_CACHE_DIR=/tmp/numba_caldgx_${SLURM_JOB_ID} ABM_MODEL=m3qdrkt ABM_BOUNDS=wide
J=${SLURM_CPUS_PER_TASK}
P=/home/s24124/mscl_v2/.venv/bin/python
echo "on $(hostname) $(date): $TASKS, $J CPUs"
for t in $TASKS; do
  S=${t%:*}; F=${t#*:}
  echo "cal $S C $F start $(date)"
  [ -f data/flow/abm/${S}_C_${F}_labc_m3qdrkt_wide/calibration.json ] || \
    $P -m mscl_v2.exp.abm_calib calibrate $S C $F labc --jobs $J --pop 8 --gens 16
  $P -m mscl_v2.exp.abm_calib evaluate $S C $F labc --jobs $J
  $P -m mscl_v2.exp.abm_calib evaluate $S C $F m3qdr --jobs $J
  echo "cal $S C $F done $(date)"
done
if [ "${CHECK:-0}" = 1 ]; then
  $P - <<'PY'
import json, pickle, glob, os
C = "/home/s24124/mscl_v2_dgxcal"; R = "/home/s24124/mscl_v2_dgx/check/n65_EA_C_0"
a = json.load(open(f"{C}/data/flow/abm/EA_C_0_labc_m3qdrkt_wide/calibration.json"))
b = json.load(open(f"{R}/calibration.json"))
print("calibration.json", "IDENTICAL" if a == b else "DIFFERENT", "objective", a["objective"], b["objective"])
for sub, tag in (("full", "abm_labc_m3qdrkt_wide"), ("bg", "abm_m3qdr_m3qdrkt_wide")):
    for f in sorted(glob.glob(f"{C}/data/flow/stats/sim2_{tag}/EA/*.pkl")):
        g = f"{R}/{sub}/EA/{os.path.basename(f)}"
        same = open(f, "rb").read() == open(g, "rb").read()
        print(sub, os.path.basename(f), "IDENTICAL bytes" if same else "DIFFERENT bytes")
PY
fi
echo "task done $(date)"
