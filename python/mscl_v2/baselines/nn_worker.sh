#!/bin/bash
# One SLURM job per partition (QOS: one job per QOS); each takes units from a shared list by atomic mkdir.
#SBATCH --job-name=nn-flow
#SBATCH --time=1-00:00:00
#SBATCH --output=/home/s24124/mscl_v2/data/neural/logs/worker_%j.log
cd /home/s24124/mscl_v2; export NNOUT=/home/s24124/mscl_v2/data/neural NUMBA_CACHE_DIR=/tmp/nb_$SLURM_JOB_ID OMP_NUM_THREADS=2
PY=/home/s24124/mscl_lob/baselines/envs/torchb/bin/python
export CUDA_MPS_PIPE_DIRECTORY=/tmp/nnmps_$SLURM_JOB_ID/pipe CUDA_MPS_LOG_DIRECTORY=/tmp/nnmps_$SLURM_JOB_ID/log; mkdir -p $CUDA_MPS_PIPE_DIRECTORY $CUDA_MPS_LOG_DIRECTORY
nvidia-cuda-mps-control -f > /dev/null 2>&1 & sleep 3
mkdir -p $NNOUT/claims
work() { while read -r s e f; do for k in ${KINDS:-train sim}; do
    [ $k = sim ] && [ ! -f $NNOUT/ckpt/${s}_${e}_$f.pt ] && continue
    mkdir $NNOUT/claims/${k}_${s}_${e}_$f 2>/dev/null || continue
    $PY -u python/mscl_v2/baselines/neural.py $k $s $e $f > $NNOUT/logs/${k}_${s}_${e}_$f.log 2>&1 || echo "FAILED $k $s $e $f"
  done; done < $NNOUT/units.txt; }
for r in 1 2 3; do for w in $(seq ${CLIENTS:-3}); do work & sleep 2; done; wait $(jobs -p | tail -n ${CLIENTS:-3}); done
echo "worker done"
