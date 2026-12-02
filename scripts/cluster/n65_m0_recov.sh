#!/bin/bash
# Stage 7 increment 1: M0 synthetic recovery (EXP-2a for the baseline). One array task per (stock, dataset j):
# 40 synthetic days from the era-A truth, day k warm-started from the real 09:45 book of era day k mod n.
#   sbatch --array=0-39%40 scripts/cluster/n65_m0_recov.sh      (tasks 0-19 INTC, 20-39 AMD)
#SBATCH --job-name=mscl2-m0rec
#SBATCH -c 1
#SBATCH --time=06:00:00
#SBATCH --exclude=n36,n162
#SBATCH --output=/wd/users/s24124/mscl_v2/logs/m0rec_%a.log
set -eu
W=/wd/users/s24124/mscl_v2
cd $W
export PYTHONPATH=$W/python
SYMS=(INTC AMD)
S=${SYMS[$((SLURM_ARRAY_TASK_ID / 20))]}
J=$((SLURM_ARRAY_TASK_ID % 20))
DAYS=($(.venv/bin/python -c "from mscl_v2.exp.common import ERAS; print(' '.join(ERAS['A']))"))
echo "$S set $J on $(hostname)"
mkdir -p $W/data/flow/sim_recov/$S
for K in $(seq 0 39); do
  P=$(printf "data/flow/stats/recov/%s_A/%02d_%02d.pkl" $S $J $K)
  [ -f $P ] && continue
  D=${DAYS[$((K % ${#DAYS[@]}))]}
  STEM=$W/data/flow/sim_recov/$S/${J}_${K}
  bin/flow-sim data/nasdaq/itch/$D $S --model m0 --params data/flow/params/m0/$S/truth_A.json \
    --from 09:45 --to 15:45 --seed $((100000 + 1000 * J + K)) --out $STEM > /dev/null
  .venv/bin/python -m mscl_v2.exp.m0_recovery day-stats $S A $J $K $STEM
  rm -f $STEM.flow.arrow $STEM.orders.arrow $STEM.grid.arrow
  echo "day $K ($D) done"
done
echo "task done"
