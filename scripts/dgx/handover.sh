#!/bin/bash
# 1) small slot: when the OOI ootsims job (11245) ends, submit the EA calibration reproduction check.
# 2) medium slot: when NVDA's ootsims are done in 11244, cancel 11244 (AMD/MSFT/INTC now run on n65 with 24 CPUs)
#    and submit the TSLA era-C fold-0 calibration (n65 task 183237_19 keeps running as the fallback).
C=/home/s24124/mscl_v2_dgxcal; L=/home/s24124/mscl_v2_dgx/logs/ootdgx_11244.log
done_small=0; done_med=0
while [ $done_small = 0 ] || [ $done_med = 0 ]; do
  if [ $done_small = 0 ] && ! squeue -h -j 11245 2>/dev/null | grep -q .; then
    cd $C && CHECK=1 TASKS="EA:0" sbatch -p small-b200 --qos=qos_small -c 6 --export=ALL $C/dgx_cal.sh && echo "EA check submitted $(date)"
    done_small=1
  fi
  if [ $done_med = 0 ] && grep -q "ootsims NVDA done" $L; then
    scancel 11244 && echo "11244 cancelled after NVDA $(date)"
    sleep 20
    cd $C && TASKS="TSLA:0" sbatch -p medium-b200 --qos=qos_medium -c 12 --export=ALL $C/dgx_cal.sh && echo "TSLA C0 submitted $(date)"
    done_med=1
  fi
  sleep 10
done
