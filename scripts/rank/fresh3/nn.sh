#!/bin/bash
#SBATCH --job-name=f3-nn
#SBATCH -c 6
#SBATCH --time=12:00:00
#SBATCH --partition=day,lowpr
#SBATCH --requeue
#SBATCH --exclude=n36,n162,n76,n87,n89,n90,n91,n92,n95,n96,n97,n117,n119,n173,n176,n184,n148,n150,n153,n56,n81,n31
#SBATCH --output=/wd/users/s24124/mscl_v2_fresh3/logs/nn_%a.log
# Transformer inputs of one new stock (array 0-15), needing only the extracted data: token export of both eras
# (neural.py export) and the entry snapshots of every day (neural_arm snap). Copied to the DGX afterwards.
set -eu; . /wd/users/s24124/mscl_v2_fresh3/scripts/rank/fresh3/syms.sh; cd $W
export PYTHONPATH=$W/python NUMBA_CACHE_DIR=/var/tmp/s24124/numba_${SLURM_JOB_ID} NNOUT=$W/neural
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
read -r -a A <<< "$FRESH"; S=${A[$SLURM_ARRAY_TASK_ID]}; P=".venv/bin/python -u"; echo "$S $(hostname) $(date)"
[ -f logs/nn_$S.ok ] || { $P python/mscl_v2/baselines/neural.py export $S/A,$S/C; touch logs/nn_$S.ok; }
for d in $(cut -d' ' -f2 days.txt); do [ -f data/flow/real/$d/$S.line.json ] && echo $d; done | \
  xargs -P 6 -I{} bash -c "[ -f runs/snap/${S}_{}.npz ] || $P -m mscl_v2.rank.neural_arm snap $S {} runs/snap/${S}_{}.npz > logs/snap_${S}_{}.log 2>&1 || echo SNAP FAILED $S {}"
echo "task done $(date)"
