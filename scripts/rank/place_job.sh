#!/bin/bash
#SBATCH --job-name=place
#SBATCH --partition=day,lowpr
#SBATCH --time=23:59:00
#SBATCH --requeue
#SBATCH --exclude=n36,n162,n76,n87,n89,n90,n91,n92,n95,n96,n97,n117,n119,n173,n176,n184,n148,n150,n153,n56,n81,n31
# Part A of the ranking study (reports/ranking_protocol.md). From the tree (data/ and .venv/ linked):
#   sbatch -c 16 --array=0-(N-1) --output=LOGDIR/place_%A_%a.log scripts/rank/place_job.sh TASKS OUT_DIR N
# TASKS: "SYM DAY" lines; array task i runs every N-th line from line i, one stock-day at a time with all cores.
set -u
TASKS=$1; OUT=$2; N=$3
cd "${SLURM_SUBMIT_DIR}"
export PYTHONPATH=$PWD/python OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
mkdir -p "$OUT"
echo "host $(hostname) agent ${RANK_AGENT:-nokids} entries ${RANK_ENTRIES:-104} $(date)"
awk -v n="$N" -v i="$SLURM_ARRAY_TASK_ID" '(NR-1) % n == i' "$TASKS" | while read -r SYM DAY; do
  [ -f "$OUT/${SYM}_${DAY}.json" ] && continue
  .venv/bin/python -m mscl_v2.rank.place day "$SYM" "$DAY" "$OUT/${SYM}_${DAY}.json" "${SLURM_CPUS_PER_TASK}" || echo "FAILED $SYM $DAY"
done
echo "done $(date)"
