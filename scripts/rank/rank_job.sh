#!/bin/bash
#SBATCH --job-name=rank
#SBATCH --partition=day,lowpr
#SBATCH --time=23:59:00
#SBATCH --requeue
#SBATCH --exclude=n36,n162,n76,n87,n89,n90,n91,n92,n95,n96,n97,n117,n119,n173,n176,n184,n148,n150,n153,n56,n81,n31
# Ranking study runs (reports/ranking_protocol.md). Usage, from the tree (data/ and .venv/ linked):
#   sbatch -c 16 --array=0-(N-1) --output=LOGDIR/rank_%A_%a.log scripts/rank/rank_job.sh TASKS SIZES OUT_DIR N
# Array task i runs every N-th line of TASKS starting at line i. Env RANK_ARMS / RANK_SEEDS pass through.
set -u
TASKS=$1; SIZES=$2; OUT=$3; N=$4
cd "${SLURM_SUBMIT_DIR}"
export PYTHONPATH=$PWD/python OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
W=/var/tmp/s24124/rank_${SLURM_JOB_ID}_${SLURM_ARRAY_TASK_ID}; mkdir -p "$W"
awk -v n="$N" -v i="$SLURM_ARRAY_TASK_ID" '(NR-1) % n == i' "$TASKS" > "$W/tasks.txt"
echo "host $(hostname) tasks $(wc -l < "$W/tasks.txt") arms ${RANK_ARMS:-all} seeds ${RANK_SEEDS:-1,2} $(date)"
.venv/bin/python -m mscl_v2.rank.run windows "$W/tasks.txt" "$SIZES" "$OUT" "${SLURM_CPUS_PER_TASK}"
echo "done $(date)"
rm -f "$W/tasks.txt"; rmdir "$W" 2>/dev/null || true
