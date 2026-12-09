#!/bin/bash
# Stage 7 increment 10 (G7): EXP-2a recovery of the selected configuration, one line of TASKS per array task:
#   bg  MODEL ERA SYM J                        background set J (`m3_recovery set`, truth model/era by environment)
#   abm SYM ERA FOLD CONFIG J ABM_MODEL BOUNDS agent-parameter set J (`abm_calib recover`)
# Ran from /wd/users/s24124/mscl_v2_g7 (data/.venv symlinked; bin/flow-sim-g7 = musl dfbc4e51):
#   sbatch -c 8 --array=0-9 --export=ALL,TASKS=runs/stage7_inc10/abm_tasks.txt scripts/cluster/n65_g7.sh
#   sbatch -c 2 --array=0-39%12 --export=ALL,TASKS=runs/stage7_inc10/bg_tasks.txt scripts/cluster/n65_g7.sh
#SBATCH --job-name=mscl2-g7
#SBATCH --time=23:59:00
#SBATCH --exclude=n36,n162,n76,n87,n89,n90,n91,n92,n95,n96,n97,n117,n119,n173,n184
#SBATCH --output=/wd/users/s24124/mscl_v2/logs/g7_%A_%a.log
set -eu
W=${W:-/wd/users/s24124/mscl_v2_g7}
cd $W
export PYTHONPATH=$W/python
read -r K A1 A2 A3 A4 A5 A6 A7 < <(sed -n "$((SLURM_ARRAY_TASK_ID + 1))p" $TASKS; echo)
J=${SLURM_CPUS_PER_TASK:-2}
echo "$K $A1 $A2 $A3 $A4 $A5 ${A6:-} ${A7:-} on $(hostname)"
if [ "$K" = bg ]; then
  FLOWSIM=bin/flow-sim-g7 RECOV_MODEL=$A1 RECOV_ERA=$A2 RECOV_SETS=20 \
    .venv/bin/python -m mscl_v2.exp.m3_recovery set $A3 $A4 --threads $J
else
  FLOWSIM=$W/bin/flow-sim-g7 ABM_MODEL=$A6 ABM_BOUNDS=$A7 \
    .venv/bin/python -m mscl_v2.exp.abm_calib recover $A1 $A2 $A3 $A4 $A5 --jobs $J --pop 8 --gens 16
fi
echo "task done"
