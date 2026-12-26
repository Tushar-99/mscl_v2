#!/bin/bash
#SBATCH --job-name=base8
#SBATCH -c 12
#SBATCH --time=23:59:00
#SBATCH --partition=day,lowpr
#SBATCH --requeue
#SBATCH --exclude=n36,n162,n76,n87,n89,n90,n91,n92,n95,n96,n97,n117,n119,n173,n176,n184,n148,n150,n153,n56,n81,n31
#SBATCH --output=/wd/users/s24124/mscl_v2_fresh/runs/hyb8/logs/base8_%a.log
# 8-run rule (runs/rank2/NOTES.md 2026-12-25 10:56): seeds of our model (ours_ja_hf) on every 4th entry of one
# development stock-day (array index = line of runs/hyb8/tasks.txt). SEEDS defaults to 3-8.
set -eu; W=/wd/users/s24124/mscl_v2_fresh; cd $W
export PYTHONPATH=$W/python FLOWSIM=$W/bin/flow-sim NUMBA_CACHE_DIR=/var/tmp/s24124/numba_${SLURM_JOB_ID}
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
read -r S D < <(sed -n "$((SLURM_ARRAY_TASK_ID + 1))p" runs/hyb8/tasks.txt)
Z=${SEEDS:-3,4,5,6,7,8}; OUT=runs/hyb8/${OUTDIR:-out}; mkdir -p $OUT
echo "$S $D seeds $Z $(hostname) $(date)"
[ -f $OUT/${S}_$D.json ] || .venv/bin/python -u scripts/rank/hyb/place8.py $S $D $OUT/${S}_$D.json 12 ours_ja_hf $Z 4
echo "done $(date)"
