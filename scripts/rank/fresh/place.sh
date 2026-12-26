#!/bin/bash
#SBATCH --job-name=fr-place
#SBATCH -c 16
#SBATCH --time=23:59:00
#SBATCH --partition=day,lowpr
#SBATCH --requeue
#SBATCH --exclude=n36,n162,n76,n87,n89,n90,n91,n92,n95,n96,n97,n117,n119,n173,n176,n184,n148,n150,n153,n56,n81,n31
#SBATCH --output=/wd/users/s24124/mscl_v2_fresh/logs/place_%a.log
# Tactic runs of the CPU arms: array task i takes every N-th "SYM DAY" line of runs/place_tasks.txt from line i.
# Arms: real, two-fold ours (adopted model), paper model, hqr, qr, pois (primary + secondary), leave-one-day-out
# paper model, hqr, qr, pois (secondary); seeds 1, 2.
set -u; . /wd/users/s24124/mscl_v2_fresh/scripts/rank/fresh/syms.sh; cd $W; N=$1
export PYTHONPATH=$W/python OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
ARMS=${ARMS:-real,ours_ja_hf,ours_hf,hqr_hf,qr_hf,pois_hf,ours,hqr,qr,pois}
awk -v n="$N" -v i="$SLURM_ARRAY_TASK_ID" '(NR-1) % n == i' runs/place_tasks.txt | while read -r SYM DAY; do
  [ -f runs/place/${SYM}_${DAY}.json ] && continue
  .venv/bin/python -m mscl_v2.rank.place day $SYM $DAY runs/place/${SYM}_${DAY}.json $SLURM_CPUS_PER_TASK $ARMS 1,2 || echo "FAILED $SYM $DAY"
done
echo "done $(date)"
