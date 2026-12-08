#!/bin/bash
# Stage 7 increment 3: per development stock, day statistics with the at-best joint exposure, leave-one-day-out M2
# fits, the M3 excitation (all days, then warm-started folds) and the held-out ladder (one E-step thread per allocated CPU; 12 = one era's 11 days in one round).
#   sbatch --array=0-3 scripts/cluster/n65_m3_prep.sh
# Excluded besides the usual three: the 2010-12 Westmere/Sandy Bridge nodes and their unprobed neighbours (the E-step
# ran ~4x slower there).
#SBATCH --job-name=mscl2-m3prep
#SBATCH -c 12
#SBATCH --time=23:59:00
#SBATCH --exclude=n36,n162,n76,n87,n89,n90,n91,n92,n95,n96,n97,n117,n119,n173,n184
#SBATCH --output=/wd/users/s24124/mscl_v2/logs/m3prep_%a.log
set -eu
W=/wd/users/s24124/mscl_v2
SYMS=(AMD MSFT INTC NVDA)
S=${SYMS[$SLURM_ARRAY_TASK_ID]}
cd $W
export PYTHONPATH=$W/python NUMBA_CACHE_DIR=${TMPDIR:-/tmp}/numba_$SLURM_JOB_ID
echo "$S on $(hostname)"
.venv/bin/python -m mscl_v2.exp.m1_screen prep23 $S --threads ${SLURM_CPUS_PER_TASK:-12}
echo "task done"
