#!/bin/bash
# T-D1 on n65, replay pass only (ingestion already done): BRACE comparison + M2 equivalence check per symbol-day.
# 09:30-16:00 LOBSTER rows and books with the BRACE rebuild. One array task per raw day (scripts/cluster/itch_days.txt).
#   sbatch --array=0-19%8 scripts/cluster/n65_itch_array.sh        (from /wd/users/s24124/mscl_v2)
#SBATCH --job-name=mscl2-itchm2
#SBATCH -c 1
#SBATCH --time=12:00:00
#SBATCH --exclude=n36,n162
#SBATCH --output=/wd/users/s24124/mscl_v2/logs/itchm2_%a.log
set -u
W=/wd/users/s24124/mscl_v2
RAW=/wd/users/s24124/BRACE/data/itch/raw
OUT=$W/data/nasdaq/itch
SYMS="AAPL ADBE AMD AMZN AVGO CMCSA COST CSCO EA FB GOOG INTC META MSFT MU NFLX NVDA PEP PFE PYPL QCOM SBUX T TSLA VZ"
read -r FILE DATE < <(sed -n "$((SLURM_ARRAY_TASK_ID + 1))p" $W/scripts/cluster/itch_days.txt)
echo "task $SLURM_ARRAY_TASK_ID: $FILE $DATE on $(hostname) $(grep -m1 'model name' /proc/cpuinfo | cut -d: -f2)"
mkdir -p $OUT
if [ ! -f $OUT/$DATE/ingest.json ]; then
  $W/bin/itch-ingest $RAW/$FILE $DATE $OUT $SYMS || { echo "INGEST FAILED"; exit 1; }
fi
for S in $SYMS; do
  [ -f $OUT/$DATE/$S.arrow ] || continue
  B=""
  for D in /wd/users/s24124/BRACE/data/itch/lobster /wd/users/s24124/mscl/data/itch_extra; do
    [ -f $D/${S}_${DATE}_lob10.npz ] && B="--brace $D/${S}_${DATE}_lob10.npz"
  done
  $W/bin/itch-replay2 $OUT/$DATE $S $B --m2-check > /dev/null; echo "REPLAY $S $DATE exit=$? brace=${B:+yes}"
done
echo "task done"
