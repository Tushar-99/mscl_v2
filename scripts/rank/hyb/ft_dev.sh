#!/bin/bash
# Development fine-tunes for the hybrid (third ranking study): the transformer of the second study, fine-tuned again
# for 8 of its stocks (their checkpoints were deleted after that study). Same command as scripts/rank/fresh/gpu_job.sh
# phase 1; work claimed by atomic mkdir in runs/rank2/hyb/ft_claims so that two slices share it.
#   FT_CLIENTS=2 sbatch -p small-b200 --qos=qos_small --gres=gpu:nvidia_b200_1g.45gb:1 -c 6 --mem=46G -t 6:00:00 scripts/rank/hyb/ft_dev.sh
#SBATCH --job-name=hyb-ft
#SBATCH --output=/home/s24124/mscl_v2/runs/rank2/hyb/logs/ft_%j.log
cd /home/s24124/mscl_v2
F=/home/s24124/mscl_v2/runs/rank2/fresh H=/home/s24124/mscl_v2/runs/rank2/hyb
export NNOUT=$F/neural PYTHONPATH=/home/s24124/mscl_v2/python NUMBA_CACHE_DIR=/tmp/nb_$SLURM_JOB_ID
export OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
PY=/home/s24124/mscl_lob/baselines/envs/torchb/bin/python
export CUDA_MPS_PIPE_DIRECTORY=/tmp/hymps_$SLURM_JOB_ID/pipe CUDA_MPS_LOG_DIRECTORY=/tmp/hymps_$SLURM_JOB_ID/log
mkdir -p $CUDA_MPS_PIPE_DIRECTORY $CUDA_MPS_LOG_DIRECTORY $NNOUT/tf/ckpt $NNOUT/tf/logs
nvidia-cuda-mps-control -f > /dev/null 2>&1 & sleep 3
echo "host $(hostname) ft clients ${FT_CLIENTS:-2} $(date)"
ft() { while read -r s e f; do [ -z "$s" ] && continue; [ -f $NNOUT/tf/ckpt/${s}_${e}_$f.pt ] && continue
    mkdir $H/ft_claims/${s}_${e}_$f 2>/dev/null || continue
    $PY -u python/mscl_v2/baselines/neural_tf.py finetune $s $e $f > $H/logs/ft_${s}_${e}_$f.log 2>&1 || {
      echo "FAILED ft $s $e $f $(date)"; touch $H/ft_claims/${s}_${e}_$f/FAILED; }
  done < $H/dev_units.txt; }
pids=""; for w in $(seq ${FT_CLIENTS:-2}); do ft & pids="$pids $!"; sleep 2; done; wait $pids
echo "done $(date)"; echo quit | nvidia-cuda-mps-control
