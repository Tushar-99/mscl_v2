#!/bin/bash
# Stage 8 increment 8 hand-off (login node): every 5 minutes run select_exp15.py on n65; for each newly decided stock-era
# submit its EXP-5 main-arm shards (tasks.txt lines of that stock-era) with the updated selection; when all 8 are
# decided, submit the analysis after every EXP-5 array; when it is done, copy the outputs to the main tree.
# Log: /var/tmp/s24124/store/stage8_inc8/watch.log; state: submitted.txt (one "SYM ERA JOBID" per line).
set -u
W=/wd/users/s24124/mscl_v2_m7
S=/var/tmp/s24124/store/stage8_inc8
L=$S/watch.log
touch $S/submitted.txt
log() { echo "$(date '+%F %T') $*" >> $L; }
log "watch start"
while true; do
  ssh n65 "cd $W && PYTHONPATH=python .venv/bin/python runs/stage8_inc8/select_exp15.py" >> $L 2>&1
  decided=$(ssh n65 "cd $W && .venv/bin/python -c \"import json; d=json.load(open('runs/stage8_inc8/selection_J.json')); print(' '.join(k.replace('/', '_') for k, v in d.items() if v.get('decision')))\"" 2>>$L)
  for se in $decided; do
    SYM=${se%_*}; ERA=${se#*_}
    grep -q "^$SYM $ERA " $S/submitted.txt && continue
    j=$(ssh n65 "$W/runs/stage8_inc8/submit_main.sh $SYM $ERA" 2>>$L | tail -1)
    if [[ "$j" =~ ^[0-9]+$ ]]; then
      echo "$SYM $ERA $j" >> $S/submitted.txt
      log "submitted main $SYM $ERA job $j"
    else
      log "submit failed for $SYM $ERA: $j"
    fi
  done
  if [ "$(wc -l < $S/submitted.txt)" -ge 8 ] && [ ! -f $S/analysis_job ]; then
    deps=$(awk '{print $3}' $S/submitted.txt | paste -sd:):182566
    a=$(ssh n65 "cd $W && sbatch --parsable --dependency=afterany:$deps scripts/cluster/n65_exp5_m7_analyze.sh" 2>>$L)
    echo $a > $S/analysis_job
    log "all decided; analysis job $a after $deps"
  fi
  if [ -f $S/analysis_job ] && ssh n65 "test -f $W/runs/stage8_inc8/M7_ANALYSIS_DONE -o -f $W/runs/stage8_inc8/M7_ANALYSIS_FAILED"; then
    rsync -a --exclude raw --exclude 'cfg' n65:$W/runs/stage8_inc8/ $S/n65_inc8/ 2>>$L
    log "analysis finished: $(ssh n65 "ls $W/runs/stage8_inc8/ | grep M7_ANALYSIS")"
    echo WATCH_DONE
    exit 0
  fi
  sleep 300
done
