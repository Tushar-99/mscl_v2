#!/bin/bash
# Stage 7 increment 4, Experiment 12: per line of runs/stage7_inc4/abm_tasks.txt ("SYM ERA FOLD CONFIG"), calibrate the
# configuration (la, lab, labc) on the fold's calibration days by simulated moments, then simulate its test days;
# CONFIG m3qdr only evaluates the unscaled background; "SYM - - real" recomputes the real-day statistics (M-TM-02).
#   sbatch --array=0-67%20 scripts/cluster/n65_abm.sh
# Experiment 12b (labcd) ran from a second tree with its own binary, the data shared (TASKS, W and FLOWSIM override):
#   sbatch --array=0-15 --output=/wd/users/s24124/mscl_v2/logs/abm12b_%a.log \
#     --export=ALL,W=/wd/users/s24124/mscl_v2_b,TASKS=runs/stage7_inc4/abm_tasks_12b.txt,FLOWSIM=/wd/users/s24124/mscl_v2_b/bin/flow-sim-abm2 \
#     scripts/cluster/n65_abm.sh
# Experiment 13 (background m3qdrx: capped cancellation prior with a0 per stock-era + trade-gap refill on one-tick
# stocks of era A; wide agent bounds) ran from a third tree /wd/users/s24124/mscl_v2_x (bin/flow-sim-x = musl bb8ffb09):
#   sbatch --array=0-31%16 --output=/wd/users/s24124/mscl_v2/logs/abm13_%a.log \
#     --export=ALL,W=/wd/users/s24124/mscl_v2_x,TASKS=runs/stage7_inc4/abm_tasks_13.txt,FLOWSIM=/wd/users/s24124/mscl_v2_x/bin/flow-sim-x,ABM_MODEL=m3qdrx,ABM_BOUNDS=wide \
#     scripts/cluster/n65_abm.sh
#SBATCH --job-name=mscl2-abm
#SBATCH -c 8
#SBATCH --time=23:59:00
#SBATCH --exclude=n36,n162,n76,n87,n89,n90,n91,n92,n95,n96,n97,n117,n119,n173,n184
#SBATCH --output=/wd/users/s24124/mscl_v2/logs/abm_%a.log
set -eu
W=${W:-/wd/users/s24124/mscl_v2}
cd $W
export PYTHONPATH=$W/python FLOWSIM=${FLOWSIM:-$W/bin/flow-sim-abm}
read -r S E F C < <(sed -n "$((SLURM_ARRAY_TASK_ID + 1))p" ${TASKS:-runs/stage7_inc4/abm_tasks.txt})
J=${SLURM_CPUS_PER_TASK:-8}
echo "$S $E $F $C on $(hostname)"
if [ "$C" = real ]; then
  .venv/bin/python -m mscl_v2.exp.abm_calib real-stats $S
else
  if [ "$C" != m3qdr ]; then
    G=16; [ "$C" = la ] && G=10; [ "$C" = labcd ] && G=18
    .venv/bin/python -m mscl_v2.exp.abm_calib calibrate $S $E $F $C --jobs $J --pop 8 --gens $G
  fi
  .venv/bin/python -m mscl_v2.exp.abm_calib evaluate $S $E $F $C --jobs $J
fi
echo "task done"
