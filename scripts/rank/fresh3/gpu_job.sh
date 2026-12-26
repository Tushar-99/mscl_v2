#!/bin/bash
# Third test, GPU side, one job per DGX slice (one job per QOS). Same commands as the second test's
# scripts/rank/fresh/gpu_job.sh for the transformer (fine-tunes, tactic runs) plus the hybrid's tactic runs
# (python -m mscl_v2.rank.hybrid_arm run, acceptance a* from runs/rank2/hyb/ACCEPT, fixed on the development stocks):
#   phase 1  FT_CLIENTS workers fine-tune "SYM ERA FOLD" of $UNITS once the stock's export is complete (READY_SYM);
#   phase 2  all CLIENTS workers take stock-days of $TASKS: the hybrid run once its checkpoint, snapshot and hybrid
#            inputs (HREADY_SYM) exist, the transformer run once its checkpoint and snapshot exist.
# Work is claimed by atomic mkdir, so two slices share it; idle workers re-scan every 2 min until all is done.
#   FT_CLIENTS=2 CLIENTS=4 sbatch -p small-b200 --qos=qos_small --gres=gpu:nvidia_b200_1g.45gb:1 -c 6 --mem=46G -t 2-00:00:00 --export=ALL scripts/rank/fresh3/gpu_job.sh
#SBATCH --job-name=f3-gpu
#SBATCH --output=/home/s24124/mscl_v2/runs/rank2/fresh3/logs/gpu_%j.log
cd /home/s24124/mscl_v2
F=/home/s24124/mscl_v2/runs/rank2/fresh3
export NNOUT=$F/neural PYTHONPATH=/home/s24124/mscl_v2/python NUMBA_CACHE_DIR=/tmp/nb_$SLURM_JOB_ID
export OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
PY=/home/s24124/mscl_lob/baselines/envs/torchb/bin/python
UNITS=$F/units.txt TASKS=$F/tasks.txt SNAP=$F/snap OT=$F/tfx OH=$F/hyb
# the hybrid runs start only once $F/HYB_GO exists (written when a candidate is adopted, runs/rank2/NOTES.md); it sets
# HACC (acceptance file "a_m [a_c]"), HMODE and HARM (mode and arm name of the adopted hybrid)
HS=${HSTRIDE:-1}; HARM=""
# 8-run rule (runs/rank2/NOTES.md 2026-12-25 10:56): SEEDS_T = seeds of every simulator arm, NA_STRIDE = entry stride of
# the transformer arm (python/mscl_v2/rank/neural_arm.py); defaults 1,2 and 1 = as frozen
ZS=${SEEDS_T:-1,2}; export NA_STRIDE=${NA_STRIDE:-1}
gate() { [ -n "$HARM" ] && return 0; [ -f $F/HYB_GO ] || return 1; . $F/HYB_GO; read -r A AC < $HACC; AC=${AC:-1}
  echo "hybrid $HARM mode $HMODE accept $A $AC stride $HS $(date)"; }
# MPS_PIPE set: run inside an existing allocation (srun --overlap) and join that job's MPS daemon (NOTES 14:39)
FD=/tmp/f3mps_${SLURM_JOB_ID}_$$
if [ -n "${MPS_PIPE:-}" ]; then export CUDA_MPS_PIPE_DIRECTORY=$MPS_PIPE CUDA_MPS_LOG_DIRECTORY=$(dirname $MPS_PIPE)/log
else export CUDA_MPS_PIPE_DIRECTORY=$FD/pipe CUDA_MPS_LOG_DIRECTORY=$FD/log; fi
mkdir -p $FD $CUDA_MPS_PIPE_DIRECTORY $CUDA_MPS_LOG_DIRECTORY $NNOUT/tf/claims $NNOUT/tf/logs $NNOUT/tf/ckpt $OT/claims $OH/claims
[ -n "${MPS_PIPE:-}" ] || { nvidia-cuda-mps-control -f > /dev/null 2>&1 & sleep 3; }
echo "host $(hostname) clients ${CLIENTS:-4} ft ${FT_CLIENTS:-2} hybrid stride $HS seeds $ZS tfx stride $NA_STRIDE $(date)"
declare -A CK; while read -r d c; do CK[$d]=$c; done < <($PY -c "
from mscl_v2.baselines.neural import FOLDS
for e, (a, b) in FOLDS.items():
    for d in a + b: print(d, e + '_' + str(0 if d in b else 1))")
ft() { while :; do left=0
    while read -r s e f; do [ -z "$s" ] && continue; [ -f $NNOUT/tf/ckpt/${s}_${e}_$f.pt ] && continue
      [ -f $NNOUT/data/READY_$s ] || { left=1; continue; }
      mkdir $NNOUT/tf/claims/${s}_${e}_$f 2>/dev/null || continue
      $PY -u python/mscl_v2/baselines/neural_tf.py finetune $s $e $f > $NNOUT/tf/logs/ft_${s}_${e}_$f.log 2>&1 || {
        echo "FAILED ft $s $e $f $(date)"; touch $NNOUT/tf/claims/${s}_${e}_$f/FAILED; }
    done < "$UNITS"; [ $left = 0 ] && break; sleep 120; done; }
run() { while :; do left=0
    while read -r s d; do [ -z "$s" ] && continue
      [ -f "$OH/${s}_${d}.json" ] && [ -f "$OT/${s}_${d}.json" ] && continue
      c=${s}_${CK[$d]}; [ -f $NNOUT/tf/claims/$c/FAILED ] && continue  # its fine-tune failed: listed as missing
      [ -f $NNOUT/tf/ckpt/$c.pt ] && [ -f $SNAP/${s}_${d}.npz ] || { left=1; continue; }
      [ $(( $(date +%s) - $(stat -c %Y $NNOUT/tf/ckpt/$c.pt) )) -gt 60 ] || { left=1; continue; }  # fully written
      if [ ! -f "$OH/${s}_${d}.json" ] && [ ! -d "$OH/claims/${s}_${d}" ]; then
        if gate && [ -f $NNOUT/data/HREADY_$s ]; then
          mkdir "$OH/claims/${s}_${d}" 2>/dev/null && {
            HYB_ACCEPT=$A HYB_ACCEPT_C=$AC HYB_MODE=$HMODE HYB_ARM=$HARM $PY -u -m mscl_v2.rank.hybrid_arm run $s $d $SNAP/${s}_${d}.npz $OH/${s}_${d}.json 256 $ZS $HS \
              > "$OH/logs_${s}_${d}.log" 2>&1 || echo "FAILED hyb $s $d $(date)"; }
        else left=1; fi
      fi
      if [ ! -f "$OT/${s}_${d}.json" ] && [ ! -d "$OT/claims/${s}_${d}" ]; then
        mkdir "$OT/claims/${s}_${d}" 2>/dev/null && {
          $PY -u -m mscl_v2.rank.neural_arm run $s $d $SNAP/${s}_${d}.npz $OT/${s}_${d}.json 256 $ZS \
            > "$OT/logs_${s}_${d}.log" 2>&1 || echo "FAILED tfx $s $d $(date)"; }
      fi
    done < "$TASKS"; [ $left = 0 ] && break; sleep 120; done; }
NF=${FT_CLIENTS:-2}
pids=""; for w in $(seq ${CLIENTS:-4}); do
  if [ $w -le $NF ]; then ( ft; touch $FD/ftdone_$w; run ) & else ( until [ $(ls $FD/ftdone_* 2>/dev/null | wc -l) -ge $NF ]; do sleep 60; done; run ) & fi
  pids="$pids $!"; sleep 2; done; wait $pids
[ -n "${MPS_PIPE:-}" ] || echo quit | nvidia-cuda-mps-control; echo "done $(date)"
