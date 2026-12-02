#!/bin/bash
# Stage 7 increment 1: M0 closed-loop runs of the development screen. One array task per line of
# runs/stage7_inc1/m0_screen_tasks.txt ("SYM DATE SEED"): warm start from the real 09:45 book, M0 (leave-one-day-out
# fit) until 15:45, flow tables → statistics; the tables are deleted afterwards (statistics kept).
#   sbatch --array=0-N%40 scripts/cluster/n65_m0_sims.sh
#SBATCH --job-name=mscl2-m0sim
#SBATCH -c 1
#SBATCH --time=01:00:00
#SBATCH --exclude=n36,n162
#SBATCH --output=/wd/users/s24124/mscl_v2/logs/m0sim_%a.log
set -eu
W=/wd/users/s24124/mscl_v2
cd $W
export PYTHONPATH=$W/python
read -r S D SEED < <(sed -n "$((SLURM_ARRAY_TASK_ID + 1))p" runs/stage7_inc1/m0_screen_tasks.txt)
STEM=$W/data/flow/sim_m0/$S/${D}_s$SEED
echo "$S $D seed $SEED on $(hostname)"
bin/flow-sim data/nasdaq/itch/$D $S --model m0 --params data/flow/params/m0/$S/loo_$D.json \
  --from 09:45 --to 15:45 --seed $SEED --out $STEM > $STEM.line.json.tmp
mv $STEM.line.json.tmp $STEM.line.json
.venv/bin/python -m mscl_v2.exp.m0_screen sim-stats $S $D $SEED $STEM
rm -f $STEM.flow.arrow $STEM.orders.arrow $STEM.grid.arrow
echo "task done"
