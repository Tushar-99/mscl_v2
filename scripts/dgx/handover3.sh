#!/bin/bash
# AVGO fold 1: if the medium job 11257 has not started when AVGO fold 0 (full slot, 11253) ends, cancel 11257 and run
# AVGO fold 1 in the full slot instead.
C=/home/s24124/mscl_v2_dgxcal
while squeue -h -j 11253 2>/dev/null | grep -q .; do
  st=$(squeue -h -j 11257 -o %T 2>/dev/null)
  [ "$st" = RUNNING ] && { echo "11257 started $(date): nothing to do"; exit 0; }
  sleep 30
done
st=$(squeue -h -j 11257 -o %T 2>/dev/null)
if [ "$st" = PENDING ]; then
  scancel 11257 && echo "11257 cancelled (still pending) $(date)"
  cd $C && TASKS="AVGO:1" sbatch -p full-b200 --qos=qos_full -c 24 --export=ALL $C/dgx_cal.sh && echo "AVGO C1 submitted to full $(date)"
else
  echo "11257 is '$st' $(date): nothing to do"
fi
