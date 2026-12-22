#!/bin/bash
# Confirmation study, out-of-time days: ingest one new raw ITCH day (16, 17 or 18 Dec 2025, downloaded by
# scripts/data/fetch_ranges.py into data/nasdaq/raw_new) for the 25 symbols of the development ingest, replay every
# symbol with the M2 check, then build the flow tables with the same flow-extract build as the development tables
# (560477fc), 8 symbols at a time. One array task per day (scripts/cluster/oot_days.txt).
#   sbatch -c 8 --array=0-2 scripts/cluster/n65_confirm_ingest.sh      (from /wd/users/s24124/mscl_v2)
#SBATCH --job-name=mscl2-ootin
#SBATCH --time=12:00:00
#SBATCH --partition=day,lowpr
#SBATCH --exclude=n36,n162,n76,n87,n89,n90,n91,n92,n95,n96,n97,n117,n119,n173,n176,n184
#SBATCH --output=/wd/users/s24124/mscl_v2/logs/ootin_%a.log
set -u
W=/wd/users/s24124/mscl_v2
RAW=$W/data/nasdaq/raw_new
OUT=$W/data/nasdaq/itch
FLOW=$W/data/flow/real
SYMS="AAPL ADBE AMD AMZN AVGO CMCSA COST CSCO EA FB GOOG INTC META MSFT MU NFLX NVDA PEP PFE PYPL QCOM SBUX T TSLA VZ"
read -r FILE DATE < <(sed -n "$((SLURM_ARRAY_TASK_ID + 1))p" $W/scripts/cluster/oot_days.txt)
echo "task $SLURM_ARRAY_TASK_ID: $FILE $DATE on $(hostname) $(date)"
mkdir -p $OUT $FLOW/$DATE
if [ ! -f $OUT/$DATE/ingest.json ]; then
  $W/bin/itch-ingest $RAW/$FILE $DATE $OUT $SYMS || { echo "INGEST FAILED"; exit 1; }
fi
echo "ingest done $(date)"
for S in $SYMS; do
  [ -f $OUT/$DATE/$S.arrow ] || { echo "NO $S" >&2; continue; }
  echo $S
done | xargs -P ${SLURM_CPUS_PER_TASK:-8} -I{} sh -c "
  $W/bin/itch-replay $OUT/$DATE {} > /dev/null; echo REPLAY {} $DATE exit=\$?
  $W/bin/flow-extract $OUT/$DATE {} $FLOW/$DATE > $FLOW/$DATE/{}.line.json; echo FLOW {} $DATE exit=\$?"
echo "task done $(date)"
