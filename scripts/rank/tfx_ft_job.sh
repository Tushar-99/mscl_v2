#!/bin/bash
# Fine-tunes of the transformer arm (python/mscl_v2/baselines/neural_tf.py finetune) on one DGX GPU slice: CLIENTS
# processes under MPS take "SYM ERA FOLD" lines of $UNITS by atomic mkdir in $NNOUT/tf/claims.
#   NNOUT=... UNITS=... CLIENTS=3 sbatch --qos=qos_small --gres=gpu:nvidia_b200_1g.45gb:1 -c 6 --mem=46G -t 12:00:00 scripts/rank/tfx_ft_job.sh
#SBATCH --job-name=tfx-ft
#SBATCH --output=/home/s24124/mscl_v2/runs/rank2/tfx/logs/ft_%j.log
cd /home/s24124/mscl_v2
export PYTHONPATH=/home/s24124/mscl_v2/python NUMBA_CACHE_DIR=/tmp/nb_$SLURM_JOB_ID OMP_NUM_THREADS=2
PY=/home/s24124/mscl_lob/baselines/envs/torchb/bin/python
export CUDA_MPS_PIPE_DIRECTORY=/tmp/ftmps_$SLURM_JOB_ID/pipe CUDA_MPS_LOG_DIRECTORY=/tmp/ftmps_$SLURM_JOB_ID/log
mkdir -p $CUDA_MPS_PIPE_DIRECTORY $CUDA_MPS_LOG_DIRECTORY $NNOUT/tf/claims $NNOUT/tf/logs
nvidia-cuda-mps-control -f > /dev/null 2>&1 & sleep 3
echo "host $(hostname) clients ${CLIENTS:-3} $(date)"
work() { while read -r s e f; do [ -z "$s" ] && continue; [ -f $NNOUT/tf/ckpt/${s}_${e}_$f.pt ] && continue
    mkdir $NNOUT/tf/claims/${s}_${e}_$f 2>/dev/null || continue
    $PY -u python/mscl_v2/baselines/neural_tf.py finetune $s $e $f > $NNOUT/tf/logs/ft_${s}_${e}_$f.log 2>&1 || echo "FAILED $s $e $f $(date)"
  done < "$UNITS"; }
pids=""; for w in $(seq ${CLIENTS:-3}); do work & pids="$pids $!"; sleep 2; done; wait $pids
echo quit | nvidia-cuda-mps-control; echo "done $(date)"
