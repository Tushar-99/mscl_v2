#!/bin/bash
# Stage 7 increment 2: closed-loop runs of the development screen for M0 (rerun with the increment-2 observer) and
# M1. One array task per line of runs/stage7_inc2/screen_tasks.txt ("MODEL SYM DATE SEED"): warm start from the real
# 09:45 book, the model's leave-one-day-out fit until 15:45, flow tables → statistics; tables deleted afterwards.
#   sbatch --array=0-N%10 scripts/cluster/n65_m1_sims.sh        (FLOWSIM=path overrides bin/flow-sim)
#SBATCH --job-name=mscl2-m1sim
#SBATCH -c 1
#SBATCH --time=02:00:00
#SBATCH --exclude=n36,n162
#SBATCH --output=/wd/users/s24124/mscl_v2/logs/m1sim_%a.log
set -eu
W=/wd/users/s24124/mscl_v2
cd $W
export PYTHONPATH=$W/python
read -r MODEL S D SEED < <(sed -n "$((SLURM_ARRAY_TASK_ID + 1))p" runs/stage7_inc2/screen_tasks.txt)
mkdir -p $W/data/flow/sim2_$MODEL/$S 2>/dev/null || [ -d $W/data/flow/sim2_$MODEL/$S ]   # NFS mkdir race between tasks
STEM=$W/data/flow/sim2_$MODEL/$S/${D}_s$SEED
if [ $MODEL = m0 ]; then P=data/flow/params/m0/$S/loo_$D.json; else P=data/flow/params/m1/$S/loo_$D.json; fi
echo "$MODEL $S $D seed $SEED on $(hostname)"
${FLOWSIM:-bin/flow-sim} data/nasdaq/itch/$D $S --model $MODEL --params $P --from 09:45 --to 15:45 --seed $SEED --out $STEM \
  > $STEM.line.json.tmp
mv $STEM.line.json.tmp $STEM.line.json
.venv/bin/python -m mscl_v2.exp.m1_screen sim-stats $MODEL $S $D $SEED $STEM
rm -f $STEM.flow.arrow $STEM.orders.arrow $STEM.grid.arrow
echo "task done"
