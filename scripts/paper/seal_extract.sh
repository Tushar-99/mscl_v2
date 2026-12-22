#!/bin/bash
#SBATCH --job-name=mscl2-sealx
#SBATCH -c 2
#SBATCH --time=23:00:00
#SBATCH --partition=day,lowpr
#SBATCH --output=/wd/users/s24124/mscl_v2_seal/logs/x_%a.log
# One raw day -> event files and flow tables of the 24 sealed stocks and the stress stock BKNG. Array 0-18: the 19 study days; 19-21: 16-18 Dec 2025.
set -u; W=/wd/users/s24124/mscl_v2_seal; cd $W
SYMS="CSX EBAY EXC MDLZ GILD MNST FAST XEL AMAT ADI TXN AMGN PAYX ROST MAR MCHP BKNG ISRG REGN VRTX INTU LRCX KLAC ORLY IDXX"
i=$SLURM_ARRAY_TASK_ID
if [ $i -ge 19 ]; then D=(2025-12-16 2025-12-17 2025-12-18); F=(S121625 S121725 S121825); DATE=${D[$((i-19))]}; RAW=/wd/users/s24124/mscl_v2/data/nasdaq/raw_new/${F[$((i-19))]}-v50.txt.gz
else read -r f DATE < <(sed -n "$((i+1))p" days.txt); RAW=/wd/users/s24124/BRACE/data/itch/raw/$f; fi
echo "$RAW $DATE $(hostname)"; O=$W/data/nasdaq/itch; mkdir -p data/flow/real/$DATE
[ -f $O/$DATE/ingest.json ] || bin/itch-ingest $RAW $DATE $O $SYMS || { echo "INGEST FAILED"; exit 1; }
for S in $SYMS; do [ -f $O/$DATE/$S.arrow ] || { echo "MISSING $S $DATE"; continue; }
  bin/flow-extract $O/$DATE $S data/flow/real/$DATE > data/flow/real/$DATE/$S.line.json; echo "FLOW $S $DATE exit=$?"; done
echo "task done"
