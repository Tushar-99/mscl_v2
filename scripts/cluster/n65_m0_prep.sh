#!/bin/bash
# Stage 7 increment 1: per development stock, the M0 screen's inputs (stock edges per era, leave-one-day-out M0
# fits, real-day statistics) and, for INTC and AMD, the recovery truth (era A).
#   sbatch --array=0-3 scripts/cluster/n65_m0_prep.sh
#SBATCH --job-name=mscl2-m0prep
#SBATCH -c 1
#SBATCH --time=04:00:00
#SBATCH --exclude=n36,n162
#SBATCH --output=/wd/users/s24124/mscl_v2/logs/m0prep_%a.log
set -eu
W=/wd/users/s24124/mscl_v2
SYMS=(AMD MSFT INTC NVDA)
S=${SYMS[$SLURM_ARRAY_TASK_ID]}
cd $W
export PYTHONPATH=$W/python
echo "$S on $(hostname)"
.venv/bin/python -m mscl_v2.exp.m0_screen prep $S
case $S in INTC|AMD) .venv/bin/python -m mscl_v2.exp.m0_recovery truth $S A;; esac
echo "task done"
