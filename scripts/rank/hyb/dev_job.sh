#!/bin/bash
# Hybrid development on one DGX slice (third ranking study): phase 1 the remaining development fine-tunes (as
# ft_dev.sh, shared claims), phase 2 hybrid runs of runs/rank2/hyb/dev_tasks.txt (every 4th entry, seeds 1, 2), a
# stock-day taken only when its checkpoint exists. HCLIENTS hybrid processes share the GPU through MPS.
#   FT_CLIENTS=2 HCLIENTS=1 sbatch -p small-b200 --qos=qos_small --gres=gpu:nvidia_b200_1g.45gb:1 -c 6 --mem=46G -t 1-00:00:00 scripts/rank/hyb/dev_job.sh
#SBATCH --job-name=hyb-dev
#SBATCH --output=/home/s24124/mscl_v2/runs/rank2/hyb/logs/dev_%j.log
cd /home/s24124/mscl_v2
F=/home/s24124/mscl_v2/runs/rank2/fresh H=/home/s24124/mscl_v2/runs/rank2/hyb
export NNOUT=$F/neural PYTHONPATH=/home/s24124/mscl_v2/python NUMBA_CACHE_DIR=/tmp/nb_$SLURM_JOB_ID
export OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
PY=/home/s24124/mscl_lob/baselines/envs/torchb/bin/python
OUT=$H/dev_out; mkdir -p $OUT/claims $H/logs $NNOUT/tf/ckpt
export CUDA_MPS_PIPE_DIRECTORY=/tmp/hymps_$SLURM_JOB_ID/pipe CUDA_MPS_LOG_DIRECTORY=/tmp/hymps_$SLURM_JOB_ID/log
mkdir -p $CUDA_MPS_PIPE_DIRECTORY $CUDA_MPS_LOG_DIRECTORY
nvidia-cuda-mps-control -f > /dev/null 2>&1 & sleep 3
echo "host $(hostname) ft ${FT_CLIENTS:-2} hyb ${HCLIENTS:-1} $(date)"
declare -A CK; while read -r d c; do CK[$d]=$c; done < <($PY -c "
from mscl_v2.baselines.neural import FOLDS
for e, (a, b) in FOLDS.items():
    for d in a + b: print(d, e + '_' + str(0 if d in b else 1))")
ft() { while read -r s e f; do [ -z "$s" ] && continue; [ -f $NNOUT/tf/ckpt/${s}_${e}_$f.pt ] && continue
    mkdir $H/ft_claims/${s}_${e}_$f 2>/dev/null || continue
    $PY -u python/mscl_v2/baselines/neural_tf.py finetune $s $e $f > $H/logs/ft_${s}_${e}_$f.log 2>&1 || {
      echo "FAILED ft $s $e $f $(date)"; touch $H/ft_claims/${s}_${e}_$f/FAILED; }
  done < $H/dev_units.txt; }
hyb() { while :; do left=0
    while read -r s d; do [ -z "$s" ] && continue; [ -f "$OUT/${s}_${d}.json" ] && continue
      [ -d "$OUT/claims/${s}_${d}" ] && continue
      c=${s}_${CK[$d]}; [ -f $H/ft_claims/$c/FAILED ] && continue
      [ -f $NNOUT/tf/ckpt/$c.pt ] && [ $(( $(date +%s) - $(stat -c %Y $NNOUT/tf/ckpt/$c.pt) )) -gt 60 ] || { left=1; continue; }
      mkdir $OUT/claims/${s}_${d} 2>/dev/null || continue
      $PY -u -m mscl_v2.rank.hybrid_arm run $s $d $F/snap/${s}_${d}.npz $OUT/${s}_${d}.json 256 1,2 4 > $OUT/claims/${s}_${d}/log 2>&1 || {
        echo "FAILED hyb $s $d $(date)"; touch $OUT/claims/${s}_${d}/FAILED; }
    done < $H/dev_tasks.txt; [ $left = 0 ] && break; sleep 120; done; }
pids=""; for w in $(seq ${FT_CLIENTS:-0}); do ft & pids="$pids $!"; sleep 2; done
for w in $(seq ${HCLIENTS:-1}); do hyb & pids="$pids $!"; sleep 5; done
wait $pids
echo quit | nvidia-cuda-mps-control; echo "done $(date)"
