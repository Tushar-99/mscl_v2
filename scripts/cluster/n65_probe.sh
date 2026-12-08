#!/bin/bash
# Stage 7 increment 5, Experiment 14: impact protocol 3 (paired probes, price_formation.md §5). Per line of TASKS
# ("SYM ERA FOLD CONFIG"): `abm_calib probe` on the fold's test days with the calibrated configuration of Experiment 12
# (or 13 with ABM_MODEL / ABM_BOUNDS), one dry and ten live runs per day on the same seed. Runs from its own tree
# (/wd/users/s24124/mscl_v2_imp: data and .venv symlinked; bin/flow-sim-probe = musl build with the probe agent):
#   sbatch --array=0-31%16 --export=ALL,TASKS=runs/stage7_inc5/probe_tasks.txt scripts/cluster/n65_probe.sh
#SBATCH --job-name=mscl2-probe
#SBATCH -c 11
#SBATCH --time=23:59:00
#SBATCH --exclude=n36,n162,n76,n87,n89,n90,n91,n92,n95,n96,n97,n117,n119,n173,n184
#SBATCH --output=/wd/users/s24124/mscl_v2/logs/probe_%a.log
set -eu
W=${W:-/wd/users/s24124/mscl_v2_imp}
cd $W
export PYTHONPATH=$W/python FLOWSIM=${FLOWSIM:-$W/bin/flow-sim-probe}
read -r S E F C < <(sed -n "$((SLURM_ARRAY_TASK_ID + 1))p" ${TASKS:-runs/stage7_inc5/probe_tasks.txt})
echo "$S $E $F $C on $(hostname)"
.venv/bin/python -m mscl_v2.exp.abm_calib probe $S $E $F $C --jobs ${SLURM_CPUS_PER_TASK:-11}
echo "task done"
