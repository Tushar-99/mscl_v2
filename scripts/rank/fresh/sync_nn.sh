#!/bin/bash
# DGX login node: copy each fresh stock's transformer inputs from n65 once nn.sh has finished it, check them, mark READY.
#   bash scripts/rank/fresh/sync_nn.sh   (loops until all 32 are READY)
F=/home/s24124/mscl_v2/runs/rank2/fresh; W=/wd/users/s24124/mscl_v2_fresh
SYMS=$(ssh n65 ". $W/scripts/rank/fresh/syms.sh; echo \$FRESH" < /dev/null)
while :; do n=0
  i=-1; for S in $SYMS; do i=$((i+1)); [ -f $F/neural/data/READY_$S ] && { n=$((n+1)); continue; }
    ok=$(ssh n65 "cd $W && [ -f logs/nn_$S.ok ] && grep -q '^task done' logs/nn_$i.log && head -n 1 logs/nn_$i.log | grep -q '^$S ' && echo \$(ls neural/data/${S}_*.npz neural/data/open_${S}_*.npz runs/snap/${S}_*.npz 2>/dev/null | wc -l)" < /dev/null)
    [ "$ok" = 57 ] && ok=yes  # 19 days x (export, opening book, snapshot); a snapshot file is written whole at the end
    [ "$ok" = yes ] || continue
    rsync -a "n65:$W/neural/data/${S}_*.npz" "n65:$W/neural/data/open_${S}_*.npz" $F/neural/data/ &&
    rsync -a "n65:$W/runs/snap/${S}_*.npz" $F/snap/ || continue
    a=$(ls $F/neural/data/${S}_*.npz 2>/dev/null | wc -l); b=$(ls $F/neural/data/open_${S}_*.npz 2>/dev/null | wc -l)
    c=$(ls $F/snap/${S}_*.npz 2>/dev/null | wc -l)
    if [ $a = 19 ] && [ $b = 19 ] && [ $c = 19 ]; then touch $F/neural/data/READY_$S; n=$((n+1)); echo "$(date +%H:%M) READY $S"
    else echo "$(date +%H:%M) $S incomplete: export $a open $b snap $c"; fi
  done
  [ $n -ge 32 ] && { echo "all READY $(date)"; break; }; sleep 180
done
