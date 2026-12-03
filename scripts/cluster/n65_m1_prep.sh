#!/bin/bash
# Stage 7 increment 2: per development stock, the M1 screen's inputs (queue edges per era, M1 day statistics,
# leave-one-day-out M1 fits, held-out likelihood M1 vs M0, real-day statistics with M-OF-01s) and, for INTC and AMD,
# the recovery truths (era A).
#   sbatch --array=0-3 scripts/cluster/n65_m1_prep.sh
#SBATCH --job-name=mscl2-m1prep
#SBATCH -c 1
#SBATCH --time=06:00:00
#SBATCH --exclude=n36,n162
#SBATCH --output=/wd/users/s24124/mscl_v2/logs/m1prep_%a.log
set -eu
W=/wd/users/s24124/mscl_v2
SYMS=(AMD MSFT INTC NVDA)
S=${SYMS[$SLURM_ARRAY_TASK_ID]}
cd $W
export PYTHONPATH=$W/python
echo "$S on $(hostname)"
.venv/bin/python -m mscl_v2.exp.m1_screen prep $S
case $S in INTC|AMD) .venv/bin/python -m mscl_v2.exp.m1_recovery truth $S A;; esac
echo "task done"
