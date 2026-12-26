#!/bin/bash
#SBATCH --job-name=rdiag
#SBATCH --partition=day,lowpr
#SBATCH --time=23:59:00
#SBATCH --requeue
#SBATCH --exclude=n36,n162,n76,n87,n89,n90,n91,n92,n95,n96,n97,n117,n119,n173,n176,n184,n148,n150,n153,n56,n81,n31
# Passive-fill diagnostics on development stocks: sbatch -c 16 --array=0-(N-1) scripts/rank/diag_job.sh TASKS OUT N MODE
# MODE race | place; env RANK_ARMS (comma list), RANK_SEEDS (comma list), RANK_EXTRA (name=tag,...), RANK_ENTRIES
set -u
TASKS=$1; OUT=$2; N=$3; MODE=${4:-race}
cd "${SLURM_SUBMIT_DIR}"
export PYTHONPATH=$PWD/python OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
mkdir -p "$OUT"
awk -v n="$N" -v i="$SLURM_ARRAY_TASK_ID" '(NR-1) % n == i' "$TASKS" | while read -r SYM DAY; do
  [ -f "$OUT/${SYM}_${DAY}.json" ] && continue
  .venv/bin/python -m mscl_v2.rank.diag "$MODE" "$SYM" "$DAY" "$OUT/${SYM}_${DAY}.json" "${SLURM_CPUS_PER_TASK}" ${RANK_ARMS:-} ${RANK_SEEDS:-} || echo "FAILED $SYM $DAY"
done
echo "done $(date)"
