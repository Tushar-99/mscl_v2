#!/bin/bash
# Confirmation study, exploratory out-of-venue check (runs/confirm/PREREGISTRATION.md §2): ingest one Nasdaq BX or PSX
# ITCH 5.0 sample day (downloaded into data/venues/raw) for the 25 symbols of the development ingest and replay each
# symbol with the same engine: integrity report (clean replay, crossed books, executions off the best price) and the
# FIFO share (was an execution the oldest visible order at its price?). No flow tables, no simulation.
# One array task per file of scripts/cluster/venue_days.txt:
#   sbatch -c 8 --array=0-15 scripts/cluster/n65_venues.sh      (from /wd/users/s24124/mscl_v2)
#SBATCH --job-name=mscl2-venue
#SBATCH --time=12:00:00
#SBATCH --partition=day,lowpr
#SBATCH --requeue
#SBATCH --exclude=n36,n162,n76,n87,n89,n90,n91,n92,n95,n96,n97,n117,n119,n173,n176,n184
#SBATCH --output=/wd/users/s24124/mscl_v2/logs/venue_%a.log
set -u
W=/wd/users/s24124/mscl_v2
RAW=$W/data/venues/raw
SYMS="AAPL ADBE AMD AMZN AVGO CMCSA COST CSCO EA FB GOOG INTC META MSFT MU NFLX NVDA PEP PFE PYPL QCOM SBUX T TSLA VZ"
read -r FILE VENUE DATE < <(sed -n "$((SLURM_ARRAY_TASK_ID + 1))p" $W/scripts/cluster/venue_days.txt)
OUT=$W/data/venues/itch/$VENUE
echo "task $SLURM_ARRAY_TASK_ID: $FILE $VENUE $DATE on $(hostname) $(date)"
mkdir -p $OUT
if [ ! -f $OUT/$DATE/ingest.json ]; then
  $W/bin/itch-ingest $RAW/$FILE $DATE $OUT $SYMS || { echo "INGEST FAILED"; exit 1; }
fi
echo "ingest done $(date)"
for S in $SYMS; do
  [ -f $OUT/$DATE/$S.arrow ] || { echo "NO $S" >&2; continue; }
  echo $S
done | xargs -P ${SLURM_CPUS_PER_TASK:-8} -I{} sh -c "
  $W/bin/itch-replay $OUT/$DATE {} --no-trades > /dev/null; echo REPLAY {} $VENUE $DATE exit=\$?"
echo "task done $(date)"
