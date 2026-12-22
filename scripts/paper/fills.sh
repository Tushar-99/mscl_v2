#!/bin/bash
#SBATCH --job-name=mscl2-fill
#SBATCH -c 8
#SBATCH --time=23:59:00
#SBATCH --partition=day,lowpr
#SBATCH --requeue
#SBATCH --output=logs/fill_%A_%a.log
# Orders placed into the simulated and into the replayed real book. One line of $TASKS per array task: MODEL SYM DATE SHARD NSHARD
set -eu; W=$SLURM_SUBMIT_DIR; cd $W; export PYTHONPATH=$W/python
read -r M SYM D I N < <(sed -n "$((SLURM_ARRAY_TASK_ID + 1))p" $TASKS; echo)
O=$W/fills/$M; mkdir -p $O || sleep 2; mkdir -p $O; STEM=$O/${SYM}_${D}_s${I}of${N}; [ -f $STEM.json ] && { echo "task done (exists)"; exit 0; }
bin/exp5_final data/nasdaq/itch/$D $SYM --model ${M:0:2} --params data/flow/params/$M/$SYM/loo_$D.json --out $STEM --procs 8 --shard $I/$N --seeds 8 --seeds-sub 8
echo "task done $(date)"
