#!/bin/bash
#SBATCH --job-name=f3-x
#SBATCH -c 2
#SBATCH --time=23:00:00
#SBATCH --partition=day,lowpr
#SBATCH --exclude=n36,n162,n76,n87,n89,n90,n91,n92,n95,n96,n97,n117,n119,n173,n176,n184,n148,n150,n153,n56,n81,n31
#SBATCH --output=/wd/users/s24124/mscl_v2_fresh3/logs/x_%a.log
# One raw day (array 0-18, days.txt) -> event files and flow tables of the 16 new stocks. Same binaries as the seal.
set -u; . /wd/users/s24124/mscl_v2_fresh3/scripts/rank/fresh3/syms.sh; cd $W
read -r f DATE < <(sed -n "$((SLURM_ARRAY_TASK_ID+1))p" days.txt); RAW=/wd/users/s24124/BRACE/data/itch/raw/$f
[ -f "$RAW" ] || RAW=/wd/users/s24124/mscl_v2/data/nasdaq/raw_new/$f
echo "$RAW $DATE $(hostname)"; O=$W/data/nasdaq/itch; mkdir -p data/flow/real/$DATE
[ -f $O/$DATE/ingest.json ] || bin/itch-ingest $RAW $DATE $O $FRESH || { echo "INGEST FAILED"; exit 1; }
for S in $FRESH; do [ -f $O/$DATE/$S.arrow ] || { echo "MISSING $S $DATE"; continue; }
  bin/flow-extract $O/$DATE $S data/flow/real/$DATE > data/flow/real/$DATE/$S.line.json; echo "FLOW $S $DATE exit=$?"; done
echo "task done"
