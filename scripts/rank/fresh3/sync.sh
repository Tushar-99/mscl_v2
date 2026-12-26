#!/bin/bash
# DGX login node: copy each new stock's inputs from n65 once they are complete, check them, mark them ready.
#   READY_SYM   transformer inputs (19 exports, 19 opening books, 19 snapshots) after nn.sh printed "task done"
#   HREADY_SYM  hybrid inputs: the 19 two-fold join-model parameter files (after prep.sh's join step) and 19 event files
#   bash scripts/rank/fresh3/sync.sh   (loops until all are ready)
F=/home/s24124/mscl_v2/runs/rank2/fresh3; W=/wd/users/s24124/mscl_v2_fresh3; D=/home/s24124/mscl_v2/data
mkdir -p $F/neural/data $F/snap
SYMS=$(ssh n65 ". $W/scripts/rank/fresh3/syms.sh; echo \$FRESH" < /dev/null); NS=$(echo $SYMS | wc -w)
DAYS=$(ssh n65 "cut -d' ' -f2 $W/days.txt" < /dev/null)
while :; do n=0
  i=-1; for S in $SYMS; do i=$((i+1))
    if [ ! -f $F/neural/data/READY_$S ]; then
      ok=$(ssh n65 "cd $W && [ -f logs/nn_$S.ok ] && grep -q '^task done' logs/nn_$i.log && head -n 1 logs/nn_$i.log | grep -q '^$S ' && echo \$(ls neural/data/${S}_*.npz neural/data/open_${S}_*.npz runs/snap/${S}_*.npz 2>/dev/null | wc -l)" < /dev/null)
      if [ "$ok" = 57 ]; then
        rsync -a "n65:$W/neural/data/${S}_*.npz" "n65:$W/neural/data/open_${S}_*.npz" $F/neural/data/ &&
        rsync -a "n65:$W/runs/snap/${S}_*.npz" $F/snap/
        a=$(ls $F/neural/data/${S}_*.npz 2>/dev/null | wc -l); b=$(ls $F/neural/data/open_${S}_*.npz 2>/dev/null | wc -l)
        c=$(ls $F/snap/${S}_*.npz 2>/dev/null | wc -l)
        if [ $a = 19 ] && [ $b = 19 ] && [ $c = 19 ]; then touch $F/neural/data/READY_$S; echo "$(date +%H:%M) READY $S"
        else echo "$(date +%H:%M) $S incomplete: export $a open $b snap $c"; fi
      fi
    fi
    if [ ! -f $F/neural/data/HREADY_$S ]; then
      ok=$(ssh n65 "cd $W && [ -f logs/ja_$S.ok ] && echo \$(ls data/flow/params/m3qdrktv_ja_hf/$S/loo_*.json data/nasdaq/itch/*/$S.arrow 2>/dev/null | wc -l)" < /dev/null)
      if [ "$ok" = 38 ]; then
        mkdir -p $D/flow/params/m3qdrktv_ja_hf/$S
        rsync -a "n65:$W/data/flow/params/m3qdrktv_ja_hf/$S/" $D/flow/params/m3qdrktv_ja_hf/$S/
        for d in $DAYS; do mkdir -p $D/nasdaq/itch/$d; rsync -a n65:$W/data/nasdaq/itch/$d/$S.arrow $D/nasdaq/itch/$d/; done
        a=$(ls $D/flow/params/m3qdrktv_ja_hf/$S/loo_*.json 2>/dev/null | wc -l); b=$(ls $D/nasdaq/itch/*/$S.arrow 2>/dev/null | wc -l)
        if [ $a = 19 ] && [ $b = 19 ]; then touch $F/neural/data/HREADY_$S; echo "$(date +%H:%M) HREADY $S"
        else echo "$(date +%H:%M) $S hybrid inputs incomplete: params $a events $b"; fi
      fi
    fi
    [ -f $F/neural/data/READY_$S ] && [ -f $F/neural/data/HREADY_$S ] && n=$((n+1))
  done
  [ $n -ge $NS ] && { echo "all ready $(date)"; break; }; sleep 180
done
