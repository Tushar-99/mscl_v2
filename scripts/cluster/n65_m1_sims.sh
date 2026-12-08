#!/bin/bash
# Stage 7 increment 2: closed-loop runs of the development screen for M0 (rerun with the increment-2 observer) and
# M1 (increment 3: M2, M3 with TASKS=runs/stage7_inc3/screen_tasks.txt). One array task per line of $TASKS ("MODEL SYM DATE SEED"): warm start from the real
# 09:45 book, the model's leave-one-day-out fit until 15:45, flow tables → statistics; tables deleted afterwards.
#   sbatch --array=0-N%10 scripts/cluster/n65_m1_sims.sh        (FLOWSIM=path overrides bin/flow-sim)
#SBATCH --job-name=mscl2-m1sim
#SBATCH -c 1
#SBATCH --time=02:00:00
#SBATCH --exclude=n36,n162,n76,n87,n89,n90,n91,n92,n95,n96,n97,n117,n119,n173,n184
#SBATCH --output=/wd/users/s24124/mscl_v2/logs/m1sim_%a.log
set -eu
W=/wd/users/s24124/mscl_v2
cd $W
export PYTHONPATH=$W/python
TASKS=${TASKS:-runs/stage7_inc2/screen_tasks.txt}
read -r MODEL S D SEED < <(sed -n "$((SLURM_ARRAY_TASK_ID + 1))p" $TASKS)
mkdir -p $W/data/flow/sim2_$MODEL/$S 2>/dev/null || [ -d $W/data/flow/sim2_$MODEL/$S ]   # NFS mkdir race between tasks
STEM=$W/data/flow/sim2_$MODEL/$S/${D}_s$SEED
P=data/flow/params/$MODEL/$S/loo_$D.json   # variants (m3q, m3qdr, …) run as their base model (m3)
echo "$MODEL $S $D seed $SEED on $(hostname)"
${FLOWSIM:-bin/flow-sim} data/nasdaq/itch/$D $S --model ${MODEL:0:2} --params $P --from 09:45 --to 15:45 --seed $SEED --out $STEM \
  > $STEM.line.json.tmp
mv $STEM.line.json.tmp $STEM.line.json
.venv/bin/python -m mscl_v2.exp.m1_screen sim-stats $MODEL $S $D $SEED $STEM
rm -f $STEM.flow.arrow $STEM.orders.arrow $STEM.grid.arrow
echo "task done"
