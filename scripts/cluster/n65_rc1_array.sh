#!/bin/bash
#SBATCH --job-name=mscl2-rc1
#SBATCH --array=0-23%12
#SBATCH -c 1
#SBATCH --time=06:00:00
#SBATCH --exclude=n36,n162
#SBATCH --output=/wd/users/s24124/mscl_v2/logs/rc1_%a.log
# RC-1 / RC-2 replay conformance over every ITCH rebuild: task k takes every 24th file (read-only inputs).
D=/wd/users/s24124/mscl_v2
mapfile -t F < $D/runs/rc1/files.txt
OUT=$D/runs/rc1/part_${SLURM_ARRAY_TASK_ID}.jsonl
: > $OUT
for ((i=SLURM_ARRAY_TASK_ID; i<${#F[@]}; i+=24)); do
  $D/bin/replay-check "${F[$i]}" >> $OUT
done
echo done
