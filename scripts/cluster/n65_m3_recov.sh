#!/bin/bash
# Stage 7 increment 3: recovery of the stratified at-best cancellation (M2) and the excitation (M3) through the engine.
# Tasks 0-9 INTC, 10-19 AMD (era A); the truths come from `m3_recovery truth` after the prep.
#   sbatch --array=0-19%6 scripts/cluster/n65_m3_recov.sh
#SBATCH --job-name=mscl2-m3rec
#SBATCH -c 4
#SBATCH --time=23:59:00
#SBATCH --exclude=n36,n162,n76,n87,n89,n90,n91,n92,n95,n96,n97,n117,n119,n173,n184
#SBATCH --output=/wd/users/s24124/mscl_v2/logs/m3rec_%a.log
set -eu
W=/wd/users/s24124/mscl_v2
cd $W
export PYTHONPATH=$W/python NUMBA_CACHE_DIR=${TMPDIR:-/tmp}/numba_$SLURM_JOB_ID
SYMS=(INTC AMD)
S=${SYMS[$((SLURM_ARRAY_TASK_ID / 10))]}
J=$((SLURM_ARRAY_TASK_ID % 10))
echo "$S set $J on $(hostname)"
.venv/bin/python -m mscl_v2.exp.m3_recovery set $S $J --threads 4
echo "task done"
