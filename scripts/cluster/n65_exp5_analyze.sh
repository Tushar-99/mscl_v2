#!/bin/bash
# Stage 8 increment 6: EXP-5 analysis after the array (afterany). Writes runs/stage8_inc6/exp5_results.{json,md} and
# the marker EXP5_ANALYSIS_DONE (or EXP5_ANALYSIS_FAILED). Missing shards are listed in the results, not fatal.
#SBATCH --job-name=mscl2-exp5an
#SBATCH --time=23:59:00
#SBATCH --partition=day
#SBATCH --exclude=n36,n162,n76,n87,n89,n90,n91,n92,n95,n96,n97,n117,n119,n173,n176,n184
#SBATCH --output=/wd/users/s24124/mscl_v2/logs/exp5_analyze_%j.log
set -u
W=${W:-/wd/users/s24124/mscl_v2_s8}
cd $W
export PYTHONPATH=$W/python
R=$W/runs/stage8_inc6
rm -f $R/EXP5_ANALYSIS_DONE $R/EXP5_ANALYSIS_FAILED
echo "analysis on $(hostname) $(date)"
if .venv/bin/python -m mscl_v2.exp.exp5 analyze $R/raw $R/exp5_results.json; then
  date > $R/EXP5_ANALYSIS_DONE
else
  date > $R/EXP5_ANALYSIS_FAILED
fi
