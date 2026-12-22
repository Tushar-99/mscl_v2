#!/bin/bash
# Stage 8 increment 8: analyses of the EXP-5 rerun on the M7 selection (run with --dependency=afterany:<array>).
# Writes runs/stage8_inc8/exp5_results.{json,md} (the G8 rule of increment 6, unchanged), attribution.{json,md} and
# decomposition_{main,bg}.{json,md} (increment 7), and the marker M7_ANALYSIS_DONE (or M7_ANALYSIS_FAILED).
#SBATCH --job-name=mscl2-m7an
#SBATCH --time=23:59:00
#SBATCH --partition=day
#SBATCH --exclude=n36,n162,n76,n87,n89,n90,n91,n92,n95,n96,n97,n117,n119,n173,n176,n184
#SBATCH --output=/wd/users/s24124/mscl_v2/logs/exp5_m7_analyze_%j.log
set -u
W=${W:-/wd/users/s24124/mscl_v2_m7}
cd $W
export PYTHONPATH=$W/python
R=$W/runs/stage8_inc8
rm -f $R/M7_ANALYSIS_DONE $R/M7_ANALYSIS_FAILED
echo "analysis on $(hostname) $(date)"
ok=1
.venv/bin/python -m mscl_v2.exp.exp5 analyze $R/raw $R/exp5_results.json || ok=0
.venv/bin/python -m mscl_v2.exp.attribution $R/raw $R/attribution.json --md $R/attribution.md > /dev/null || ok=0
for arm in main bg; do
  .venv/bin/python -m mscl_v2.exp.underfill $R/raw $R/decomposition_$arm.json --arm $arm --md $R/decomposition_$arm.md \
    > /dev/null || ok=0
done
if [ $ok = 1 ]; then date > $R/M7_ANALYSIS_DONE; else date > $R/M7_ANALYSIS_FAILED; fi
