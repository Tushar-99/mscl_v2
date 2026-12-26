#!/bin/bash
# Hybrid development on one DGX slice (third ranking study), in order:
#   ft     the remaining development fine-tunes (shared claims with ft_dev.sh);
#   calib  market-order acceptance grid, runs/rank2/hyb/calib_tasks.txt "A SYM DAY" (tactic "none", every 8th entry,
#          seeds 1, 2), rule in runs/rank2/NOTES.md 2026-12-24 13:27;
#   dev    hybrid tactic runs of dev_tasks.txt (every 4th entry, seeds 1, 2) with a* from runs/rank2/hyb/ACCEPT,
#          only once that file exists.
# HCLIENTS processes share the GPU (MPS); work claimed by atomic mkdir so that two slices share it.
#   FT_CLIENTS=2 HCLIENTS=3 sbatch -p small-b200 --qos=qos_small --gres=gpu:nvidia_b200_1g.45gb:1 -c 6 --mem=46G -t 1-00:00:00 scripts/rank/hyb/calib_job.sh
#SBATCH --job-name=hyb-cal
#SBATCH --output=/home/s24124/mscl_v2/runs/rank2/hyb/logs/cal_%j.log
cd /home/s24124/mscl_v2
F=/home/s24124/mscl_v2/runs/rank2/fresh H=/home/s24124/mscl_v2/runs/rank2/hyb
export NNOUT=$F/neural PYTHONPATH=/home/s24124/mscl_v2/python NUMBA_CACHE_DIR=/tmp/nb_$SLURM_JOB_ID
export OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
PY=/home/s24124/mscl_lob/baselines/envs/torchb/bin/python
mkdir -p $H/calib/claims $H/dev_out/claims $H/logs $NNOUT/tf/ckpt
export CUDA_MPS_PIPE_DIRECTORY=/tmp/hymps_$SLURM_JOB_ID/pipe CUDA_MPS_LOG_DIRECTORY=/tmp/hymps_$SLURM_JOB_ID/log
mkdir -p $CUDA_MPS_PIPE_DIRECTORY $CUDA_MPS_LOG_DIRECTORY
nvidia-cuda-mps-control -f > /dev/null 2>&1 & sleep 3
echo "host $(hostname) ft ${FT_CLIENTS:-2} hyb ${HCLIENTS:-3} $(date)"
declare -A CK; while read -r d c; do CK[$d]=$c; done < <($PY -c "
from mscl_v2.baselines.neural import FOLDS
for e, (a, b) in FOLDS.items():
    for d in a + b: print(d, e + '_' + str(0 if d in b else 1))")
ready() { [ -f $NNOUT/tf/ckpt/$1.pt ] && [ $(( $(date +%s) - $(stat -c %Y $NNOUT/tf/ckpt/$1.pt) )) -gt 60 ]; }
ft() { while read -r s e f; do [ -z "$s" ] && continue; [ -f $NNOUT/tf/ckpt/${s}_${e}_$f.pt ] && continue
    mkdir $H/ft_claims/${s}_${e}_$f 2>/dev/null || continue
    $PY -u python/mscl_v2/baselines/neural_tf.py finetune $s $e $f > $H/logs/ft_${s}_${e}_$f.log 2>&1 || {
      echo "FAILED ft $s $e $f $(date)"; touch $H/ft_claims/${s}_${e}_$f/FAILED; }
  done < $H/dev_units.txt; }
calib() { while :; do left=0
    while read -r a s d; do [ -z "$s" ] && continue; o=$H/calib/${a}_${s}_${d}.json; [ -f $o ] && continue
      [ -d $H/calib/claims/${a}_${s}_${d} ] && continue
      ready ${s}_${CK[$d]} || { left=1; continue; }
      mkdir $H/calib/claims/${a}_${s}_${d} 2>/dev/null || continue
      HYB_ACCEPT=$a HYB_TACTICS=none $PY -u -m mscl_v2.rank.hybrid_arm run $s $d $F/snap/${s}_${d}.npz $o 32 1,2 8 \
        > $H/calib/claims/${a}_${s}_${d}/log 2>&1 || { echo "FAILED calib $a $s $d $(date)"; touch $H/calib/claims/${a}_${s}_${d}/FAILED; }
    done < $H/calib_tasks.txt; [ $left = 0 ] && break; sleep 60; done; }
dev() { while [ ! -f $H/ACCEPT ]; do sleep 60; done; A=$(cat $H/ACCEPT); while :; do left=0
    while read -r s d; do [ -z "$s" ] && continue; [ -f "$H/dev_out/${s}_${d}.json" ] && continue
      [ -d "$H/dev_out/claims/${s}_${d}" ] && continue
      ready ${s}_${CK[$d]} || { left=1; continue; }
      mkdir $H/dev_out/claims/${s}_${d} 2>/dev/null || continue
      HYB_ACCEPT=$A $PY -u -m mscl_v2.rank.hybrid_arm run $s $d $F/snap/${s}_${d}.npz $H/dev_out/${s}_${d}.json 256 1,2 4 \
        > $H/dev_out/claims/${s}_${d}/log 2>&1 || { echo "FAILED dev $s $d $(date)"; touch $H/dev_out/claims/${s}_${d}/FAILED; }
    done < $H/dev_tasks.txt; [ $left = 0 ] && break; sleep 120; done; }
pids=""; for w in $(seq ${FT_CLIENTS:-0}); do ( ft; calib; dev ) & pids="$pids $!"; sleep 2; done
for w in $(seq ${HCLIENTS:-3}); do ( calib; dev ) & pids="$pids $!"; sleep 5; done
wait $pids
echo quit | nvidia-cuda-mps-control; echo "done $(date)"
