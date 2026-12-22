#!/bin/bash
# Stage 8 increment 6: EXP-5 on the development data. One line of TASKS per array task: ARM SYM DATE SHARD NSHARD
# (`python -m mscl_v2.exp.exp5 tasks`). ARM main = the selected Stage 7 configuration (8 seeds, 256 for the
# sub-design); ARM bg = the m3qdrx background alone (8 seeds). Idempotent: a finished shard (STEM.json) is skipped, so
# a requeued task (lowpr preemption) or a resubmission only redoes what is missing.
# Ran from /wd/users/s24124/mscl_v2_s8 (data/.venv symlinked; bin/exp5 = musl build):
#   sbatch -c 8 --array=0-N%100 --export=ALL,TASKS=runs/stage8_inc6/tasks.txt scripts/cluster/n65_exp5.sh
# Pilot: --export=ALL,TASKS=...,MAXE=30,RAW=runs/stage8_inc6/pilot
# n176 excluded after array 180999: every task on it was killed (signal 9) together about once an hour.
# Stage 8 increment 7 (attribution columns): BIN=bin/exp5_attr SEEDS_SUB=8 RAW=runs/stage8_inc7/raw, TASKS from
# `runs/stage8_inc7/tasks.txt` (both arms, 8 seeds for every entry).
# Increment 7 no-order control: BIN=bin/exp5_noorder RAW=runs/stage8_inc7/noorder EXTRA="--no-order --h 10 --h-deep 10",
# TASKS = the bg lines of `runs/stage8_inc7/tasks.txt` (`runs/stage8_inc7/tasks_noorder.txt`).
# Stage 8 increment 8 (M7 rerun): W=/wd/users/s24124/mscl_v2_m7 BIN=bin/exp5_m7 RAW=runs/stage8_inc8/raw
# EXP5_SELECTION=runs/stage8_inc8/selection.json EXP5_BG_MODEL=m3qdrxt, TASKS=runs/stage8_inc8/tasks.txt (same layout as
# increment 6; main arm 256 seeds for the sub-design).
#SBATCH --job-name=mscl2-exp5
#SBATCH --time=23:59:00
#SBATCH --partition=day,lowpr
#SBATCH --requeue
#SBATCH --exclude=n36,n162,n76,n87,n89,n90,n91,n92,n95,n96,n97,n117,n119,n173,n176,n184
#SBATCH --output=/wd/users/s24124/mscl_v2/logs/exp5_%A_%a.log
set -eu
W=${W:-/wd/users/s24124/mscl_v2_s8}
cd $W
export PYTHONPATH=$W/python
read -r ARM SYM D I N < <(sed -n "$((SLURM_ARRAY_TASK_ID + 1))p" $TASKS; echo)
J=${SLURM_CPUS_PER_TASK:-8}
RAW=${RAW:-runs/stage8_inc6/raw}
OUT=$W/$RAW/$ARM
CFG=$W/$RAW/cfg/$ARM/${SYM}_${D}_s$I
STEM=$OUT/${SYM}_${D}_s${I}of${N}
echo "$ARM $SYM $D shard $I/$N on $(hostname) ($(nproc) cpus, -c $J) $(date)"
# NFS: concurrent `mkdir -p` of the same directory can fail with "File exists" (Stage 7 pitfall)
for d in $OUT $CFG; do for k in 1 2 3 4 5; do mkdir -p $d 2>/dev/null && break; sleep $k; done; [ -d $d ]; done
if [ -f $STEM.json ]; then echo "already done"; exit 0; fi
.venv/bin/python -m mscl_v2.exp.exp5 prep $SYM $D $ARM $CFG
AG=""
if [ -f $CFG/agents.json ]; then AG="--agents $CFG/agents.json"; fi
if [ $ARM = main ]; then SEEDS="--seeds 8 --seeds-sub ${SEEDS_SUB:-256}"; else SEEDS="--seeds 8 --seeds-sub 8"; fi
${BIN:-bin/exp5} data/nasdaq/itch/$D $SYM --model m3 --params $CFG/params.json $AG --out $STEM --procs $J \
  --shard $I/$N $SEEDS ${MAXE:+--max-entries $MAXE} ${EXTRA:-}
echo "task done $(date)"
