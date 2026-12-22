#!/bin/bash
# Stage 8 increment 8: Experiment 15 analyses after its arrays (afterany): held-out J of every configuration
# (runs/stage8_inc8/heldout_J15.json), the order-flow screen (`m1_screen report` -> exp15_screen.json, as the G7 screen)
# and its Tier A / B summary (screen_summary.{json,md}); marker EXP15_ANALYSIS_DONE (or EXP15_ANALYSIS_FAILED).
#SBATCH --job-name=mscl2-e15an
#SBATCH --time=23:59:00
#SBATCH --partition=day
#SBATCH --exclude=n36,n162,n76,n87,n89,n90,n91,n92,n95,n96,n97,n117,n119,n173,n176,n184
#SBATCH --output=/wd/users/s24124/mscl_v2/logs/exp15_analyze_%j.log
set -u
W=${W:-/wd/users/s24124/mscl_v2_m7}
cd $W
export PYTHONPATH=$W/python
R=$W/runs/stage8_inc8
rm -f $R/EXP15_ANALYSIS_DONE $R/EXP15_ANALYSIS_FAILED
echo "analysis on $(hostname) $(date)"
ok=1
.venv/bin/python runs/stage7_inc4/heldout_J.py $R/heldout_J15.json labc labc_m3qdrx_wide labc_m3qdrt labc_m3qdrxt_wide \
  m3qdr m3qdr_m3qdrt m3qdr_m3qdrx_wide m3qdr_m3qdrxt_wide || ok=0
.venv/bin/python -m mscl_v2.exp.m1_screen report $R/exp15_screen.json || ok=0
.venv/bin/python runs/stage8_inc8/screen_summary.py $R/exp15_screen.json $R/selection.json $R/screen_summary.json \
  $R/screen_summary.md || ok=0
if [ $ok = 1 ]; then date > $R/EXP15_ANALYSIS_DONE; else date > $R/EXP15_ANALYSIS_FAILED; fi
echo "done $(date)"
