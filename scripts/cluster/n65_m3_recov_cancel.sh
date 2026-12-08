#!/bin/bash
# Stage 7 increment 3: re-check the cancellation part of the 20 recovery sets on the identified rates
# (`m3_recovery cancel`, from the saved day statistics; 100 bootstrap refits per set, about an hour).
# Tasks 0-9 INTC, 10-19 AMD.
#   sbatch --array=0-19 scripts/cluster/n65_m3_recov_cancel.sh
#SBATCH --job-name=mscl2-m3rc
#SBATCH -c 1
#SBATCH --time=06:00:00
#SBATCH --exclude=n36,n162,n76,n87,n89,n90,n91,n92,n95,n96,n97,n117,n119,n173,n184
#SBATCH --output=/wd/users/s24124/mscl_v2/logs/m3rc_%a.log
set -eu
W=/wd/users/s24124/mscl_v2
cd $W
export PYTHONPATH=$W/python OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
SYMS=(INTC AMD)
S=${SYMS[$((SLURM_ARRAY_TASK_ID / 10))]}
J=$((SLURM_ARRAY_TASK_ID % 10))
echo "$S set $J on $(hostname)"
.venv/bin/python -m mscl_v2.exp.m3_recovery cancel $S $J
echo "task done"
