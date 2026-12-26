#!/bin/bash
# Transformer arm of the ranking study on one DGX GPU slice (python/mscl_v2/rank/neural_arm.py).
# CLIENTS processes under MPS take stock-days from $TASKS ("SYM DAY" lines) by atomic mkdir in $OUT/claims.
#   OUT=... TASKS=... CLIENTS=4 SLOTS=256 sbatch -p small-b200 --gres=gpu:nvidia_b200_1g.45gb:1 -c 6 -t 2:00:00 scripts/rank/tfx_job.sh
#SBATCH --job-name=tfx
#SBATCH --output=/home/s24124/mscl_v2/runs/rank2/tfx/logs/tfx_%j.log
cd /home/s24124/mscl_v2
export NNOUT=${NNOUT:-/home/s24124/mscl_v2/data/neural} PYTHONPATH=/home/s24124/mscl_v2/python NUMBA_CACHE_DIR=/tmp/nb_$SLURM_JOB_ID
export OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
PY=/home/s24124/mscl_lob/baselines/envs/torchb/bin/python
SNAP=${SNAP:-/home/s24124/mscl_v2/runs/rank2/tfx/snap}
export CUDA_MPS_PIPE_DIRECTORY=/tmp/tfxmps_$SLURM_JOB_ID/pipe CUDA_MPS_LOG_DIRECTORY=/tmp/tfxmps_$SLURM_JOB_ID/log
mkdir -p $CUDA_MPS_PIPE_DIRECTORY $CUDA_MPS_LOG_DIRECTORY "$OUT/claims"
nvidia-cuda-mps-control -f > /dev/null 2>&1 & sleep 3
echo "host $(hostname) clients ${CLIENTS:-4} slots ${SLOTS:-256} $(date)"
work() { while read -r s d; do [ -z "$s" ] && continue; [ -f "$OUT/${s}_${d}.json" ] && continue
    mkdir "$OUT/claims/${s}_${d}" 2>/dev/null || continue
    $PY -u -m mscl_v2.rank.neural_arm run $s $d $SNAP/${s}_${d}.npz $OUT/${s}_${d}.json ${SLOTS:-256} ${SEEDS:-1,2,3,4} \
      > "$OUT/logs_${s}_${d}.log" 2>&1 || echo "FAILED $s $d $(date)"
  done < "$TASKS"; }
pids=""; for w in $(seq ${CLIENTS:-4}); do work & pids="$pids $!"; sleep 2; done; wait $pids
echo quit | nvidia-cuda-mps-control; echo "done $(date)"
