#!/bin/bash
# Stage 7 increment 2: M1 synthetic recovery through the engine. One array task per dataset: tasks 0-19 INTC era A
# (truth = fit), 20-39 AMD era A (fit), 40-59 INTC era A with reactive hazards switched on (react).
#   sbatch --array=0-59%10 scripts/cluster/n65_m1_recov.sh
#SBATCH --job-name=mscl2-m1rec
#SBATCH -c 1
#SBATCH --time=08:00:00
#SBATCH --exclude=n36,n162
#SBATCH --output=/wd/users/s24124/mscl_v2/logs/m1rec_%a.log
set -eu
W=/wd/users/s24124/mscl_v2
cd $W
export PYTHONPATH=$W/python
G=$((SLURM_ARRAY_TASK_ID / 20)); J=$((SLURM_ARRAY_TASK_ID % 20))
SYMS=(INTC AMD INTC); VARS=(fit fit react)
echo "${SYMS[$G]} A ${VARS[$G]} set $J on $(hostname)"
.venv/bin/python -m mscl_v2.exp.m1_recovery set ${SYMS[$G]} A ${VARS[$G]} $J
echo "task done"
