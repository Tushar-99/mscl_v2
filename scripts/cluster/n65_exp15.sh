#!/bin/bash
# Stage 8 increment 8, Experiment 15: the Stage 7 held-out screen of M7 (market-order sizes by the queue hit).
# Each stock-era keeps its selected configuration (reports/stage7_increment10.md §2) with the M7 sizes added:
# era A and MSFT C on m3qdrxt (= m3qdrx + M7) with the wide agent bounds (Experiment 13), AMD C, INTC C, NVDA C on
# m3qdrt (= m3qdr + M7) with the default bounds (Experiment 12). Same procedure as Experiments 12/13: labc calibrated
# by CMA-ES (pop 8, 16 generations) on each fold's calibration half, evaluated on its test half (2 seeds); CONFIG
# m3qdr evaluates the unscaled background alone (m3qdrxt for all 8 stock-eras, m3qdrt for the three era-C ones).
# One line of TASKS per array task: "SYM ERA FOLD CONFIG MODEL BOUNDS"; KIND=params instead builds the M7 parameter
# files of one stock (task id 0-3 = AMD MSFT INTC NVDA) from the leave-one-day-out fits and the real flow tables.
#   sbatch -c 2 --array=0-3 --export=ALL,KIND=params scripts/cluster/n65_exp15.sh
#   sbatch -c 16 --array=0-37 --dependency=afterok:<params job> scripts/cluster/n65_exp15.sh
# Tree /wd/users/s24124/mscl_v2_m7 (data/.venv symlinked; bin/flow-sim-m7 = musl build with M7).
#SBATCH --job-name=mscl2-e15
#SBATCH --time=23:59:00
#SBATCH --partition=day,lowpr
#SBATCH --requeue
#SBATCH --exclude=n36,n162,n76,n87,n89,n90,n91,n92,n95,n96,n97,n117,n119,n173,n176,n184
#SBATCH --output=/wd/users/s24124/mscl_v2/logs/exp15_%A_%a.log
set -eu
W=${W:-/wd/users/s24124/mscl_v2_m7}
cd $W
export PYTHONPATH=$W/python FLOWSIM=$W/bin/flow-sim-m7
J=${SLURM_CPUS_PER_TASK:-8}
if [ "${KIND:-abm}" = params ]; then
  SYMS=(AMD MSFT INTC NVDA); S=${SYMS[$SLURM_ARRAY_TASK_ID]}
  echo "params $S on $(hostname) $(date)"
  .venv/bin/python -m mscl_v2.exp.m7 build m3qdrx m3qdrxt --sym $S
  C_DAYS=2025-12-08,2025-12-09,2025-12-10,2025-12-11,2025-12-12,2026-05-15,2026-05-18,2026-06-12
  [ "$S" != MSFT ] && .venv/bin/python -m mscl_v2.exp.m7 build m3qdr m3qdrt --sym $S --date $C_DAYS
  echo "task done $(date)"
  exit 0
fi
read -r S E F C MODEL BOUNDS < <(sed -n "$((SLURM_ARRAY_TASK_ID + 1))p" ${TASKS:-runs/stage8_inc8/abm_tasks_15.txt})
export ABM_MODEL=$MODEL ABM_BOUNDS=$BOUNDS
echo "$S $E $F $C $MODEL $BOUNDS on $(hostname) $(date)"
if [ "$C" != m3qdr ]; then
  .venv/bin/python -m mscl_v2.exp.abm_calib calibrate $S $E $F $C --jobs $J --pop 8 --gens 16
fi
.venv/bin/python -m mscl_v2.exp.abm_calib evaluate $S $E $F $C --jobs $J
echo "task done $(date)"
