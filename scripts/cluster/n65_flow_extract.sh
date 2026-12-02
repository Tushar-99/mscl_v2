#!/bin/bash
# Stage 7 increment 1 on n65: flow tables of every ingested symbol-day (flow observer over a pure replay from the
# feed start). One array task per day (scripts/cluster/itch_days.txt).
#   sbatch --array=0-19%10 scripts/cluster/n65_flow_extract.sh        (from /wd/users/s24124/mscl_v2)
#SBATCH --job-name=mscl2-flowx
#SBATCH -c 1
#SBATCH --time=06:00:00
#SBATCH --exclude=n36,n162
#SBATCH --output=/wd/users/s24124/mscl_v2/logs/flowx_%a.log
set -u
W=/wd/users/s24124/mscl_v2
IN=$W/data/nasdaq/itch
OUT=$W/data/flow/real
read -r FILE DATE < <(sed -n "$((SLURM_ARRAY_TASK_ID + 1))p" $W/scripts/cluster/itch_days.txt)
echo "task $SLURM_ARRAY_TASK_ID: $DATE on $(hostname) $(grep -m1 'model name' /proc/cpuinfo | cut -d: -f2)"
mkdir -p $OUT/$DATE
for F in $IN/$DATE/*.arrow; do
  S=$(basename $F .arrow)
  case $S in *.*) continue;; esac          # skip <SYM>.trades.arrow
  $W/bin/flow-extract $IN/$DATE $S $OUT/$DATE > $OUT/$DATE/$S.line.json; echo "FLOW $S $DATE exit=$?"
done
echo "task done"
