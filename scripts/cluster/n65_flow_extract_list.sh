#!/bin/bash
# Flow tables for a list of symbol-days (one "DATE SYM" per line of $LIST), e.g. to redo failed ones. The binary is
# copied to node-local storage first (a binary replaced on the shared file system can vanish from a node's view
# mid-run: increment 2, node n76).
#   LIST=scripts/cluster/flowx_redo.txt sbatch --array=0-N%10 --export=ALL scripts/cluster/n65_flow_extract_list.sh
#SBATCH --job-name=mscl2-flowx
#SBATCH -c 1
#SBATCH --time=02:00:00
#SBATCH --exclude=n36,n162,n76
#SBATCH --output=/wd/users/s24124/mscl_v2/logs/flowxl_%a.log
set -u
W=/wd/users/s24124/mscl_v2
read -r DATE S < <(sed -n "$((SLURM_ARRAY_TASK_ID + 1))p" $W/$LIST)
B=${TMPDIR:-/tmp}/flow-extract.$SLURM_JOB_ID
cp $W/bin/flow-extract $B
echo "task $SLURM_ARRAY_TASK_ID: $S $DATE on $(hostname)"
$B $W/data/nasdaq/itch/$DATE $S $W/data/flow/real/$DATE > $W/data/flow/real/$DATE/$S.line.json.tmp
rc=$?
[ $rc = 0 ] && mv $W/data/flow/real/$DATE/$S.line.json.tmp $W/data/flow/real/$DATE/$S.line.json
echo "FLOW $S $DATE exit=$rc"
rm -f $B
