#!/bin/bash
# Transformer arm of the fresh test on one DGX GPU slice, both phases in one allocation (the QOS allows one job per
# slice type). Same commands as scripts/rank/tfx_ft_job.sh and scripts/rank/tfx_job.sh; only the order of work and
# readiness guards differ (runs/rank2/NOTES.md 2026-12-23 14:28):
#   phase 1  fine-tunes "SYM ERA FOLD" of $UNITS; a unit is taken only when its stock's export is complete
#            ($NNOUT/data/READY_SYM, written after the copy from n65 is checked), since finetune uses whatever
#            training-day files exist;
#   phase 2  tactic runs "SYM DAY" of $TASKS; a stock-day is taken only when its checkpoint and snapshot exist.
# Work is claimed by atomic mkdir, so two slices share it. Idle workers re-scan every 2 min until all is done.
#   FT_CLIENTS=2 CLIENTS=4 sbatch -p small-b200 --qos=qos_small --gres=gpu:nvidia_b200_1g.45gb:1 -c 6 --mem=46G -t 2-00:00:00 scripts/rank/fresh/gpu_job.sh
#SBATCH --job-name=tfx-fresh
#SBATCH --output=/home/s24124/mscl_v2/runs/rank2/fresh/logs/gpu_%j.log
cd /home/s24124/mscl_v2
F=/home/s24124/mscl_v2/runs/rank2/fresh
export NNOUT=$F/neural PYTHONPATH=/home/s24124/mscl_v2/python NUMBA_CACHE_DIR=/tmp/nb_$SLURM_JOB_ID
export OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
PY=/home/s24124/mscl_lob/baselines/envs/torchb/bin/python
UNITS=$F/units.txt TASKS=$F/tasks.txt SNAP=$F/snap OUT=$F/tfx
export CUDA_MPS_PIPE_DIRECTORY=/tmp/frmps_$SLURM_JOB_ID/pipe CUDA_MPS_LOG_DIRECTORY=/tmp/frmps_$SLURM_JOB_ID/log
mkdir -p $CUDA_MPS_PIPE_DIRECTORY $CUDA_MPS_LOG_DIRECTORY $NNOUT/tf/claims $NNOUT/tf/logs $OUT/claims
nvidia-cuda-mps-control -f > /dev/null 2>&1 & sleep 3
echo "host $(hostname) clients ${CLIENTS:-4} $(date)"
# checkpoint of each day: era and fold as neural_arm.run picks them (fold f is fitted on FOLDS[era][f])
declare -A CK; while read -r d c; do CK[$d]=$c; done < <($PY -c "
from mscl_v2.baselines.neural import FOLDS
for e, (a, b) in FOLDS.items():
    for d in a + b: print(d, e + '_' + str(0 if d in b else 1))")
echo "days with a checkpoint rule: ${#CK[@]}"
ft() { while :; do left=0
    while read -r s e f; do [ -z "$s" ] && continue; [ -f $NNOUT/tf/ckpt/${s}_${e}_$f.pt ] && continue
      [ -f $NNOUT/data/READY_$s ] || { left=1; continue; }
      mkdir $NNOUT/tf/claims/${s}_${e}_$f 2>/dev/null || continue
      $PY -u python/mscl_v2/baselines/neural_tf.py finetune $s $e $f > $NNOUT/tf/logs/ft_${s}_${e}_$f.log 2>&1 || {
        echo "FAILED ft $s $e $f $(date)"; touch $NNOUT/tf/claims/${s}_${e}_$f/FAILED; }
    done < "$UNITS"; [ $left = 0 ] && break; sleep 120; done; }
run() { while :; do left=0
    while read -r s d; do [ -z "$s" ] && continue; [ -f "$OUT/${s}_${d}.json" ] && continue
      [ -d "$OUT/claims/${s}_${d}" ] && continue
      c=${s}_${CK[$d]}; [ -f $NNOUT/tf/claims/$c/FAILED ] && continue  # its fine-tune failed: listed as missing
      [ -f $NNOUT/tf/ckpt/$c.pt ] && [ -f $SNAP/${s}_${d}.npz ] || { left=1; continue; }
      [ $(( $(date +%s) - $(stat -c %Y $NNOUT/tf/ckpt/$c.pt) )) -gt 60 ] || { left=1; continue; }  # fully written
      mkdir "$OUT/claims/${s}_${d}" 2>/dev/null || continue
      $PY -u -m mscl_v2.rank.neural_arm run $s $d $SNAP/${s}_${d}.npz $OUT/${s}_${d}.json ${SLOTS:-256} ${SEEDS:-1,2} \
        > "$OUT/logs_${s}_${d}.log" 2>&1 || echo "FAILED run $s $d $(date)"
    done < "$TASKS"; [ $left = 0 ] && break; sleep 120; done; }
# A fine-tune needs about 17 GB of GPU memory, a tactic run much less: FT_CLIENTS workers fine-tune (2 on a 45 GB
# slice, 4 on a 90 GB slice), then all CLIENTS workers do tactic runs; the others start only once this slice's
# fine-tunes are over (they also wait there for checkpoints written by the other slice).
FD=/tmp/frmps_$SLURM_JOB_ID; NF=${FT_CLIENTS:-2}
pids=""; for w in $(seq ${CLIENTS:-4}); do
  if [ $w -le $NF ]; then ( ft; touch $FD/ftdone_$w; run ) & else ( until [ $(ls $FD/ftdone_* 2>/dev/null | wc -l) -ge $NF ]; do sleep 60; done; run ) & fi
  pids="$pids $!"; sleep 2; done; wait $pids
echo quit | nvidia-cuda-mps-control; echo "done $(date)"
