#!/bin/bash
# medium slot: when NVDA's ootsims are done in 11244, cancel 11244 (AMD/MSFT/INTC run on n65 with 24 CPUs) and submit
# the AVGO era-C fold-1 calibration (n65 task 183238_3 keeps running as the fallback).
C=/home/s24124/mscl_v2_dgxcal; L=/home/s24124/mscl_v2_dgx/logs/ootdgx_11244.log
until grep -q "ootsims NVDA done" $L; do sleep 10; done
scancel 11244 && echo "11244 cancelled after NVDA $(date)"
sleep 20
cd $C && TASKS="AVGO:1" sbatch -p medium-b200 --qos=qos_medium -c 12 --export=ALL $C/dgx_cal.sh && echo "AVGO C1 submitted $(date)"
