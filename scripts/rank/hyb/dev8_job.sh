#!/bin/bash
# 8-run rule (runs/rank2/NOTES.md 2026-12-25 10:56): seeds 3-8 of the first hybrid (HYB_MODE unset = "mo", a from
# runs/rank2/hyb/ACCEPT) on the 152 development stock-days, every 4th entry; tasks "SYM DAY SEEDS" in
# runs/rank2/hyb/dev8_tasks.txt, claimed by atomic mkdir so that two slices share them; outputs
# runs/rank2/hyb/dev8_out/SYM_DAY_s<seeds>.json. When no task is left, and if runs/rank2/fresh3/CHAIN exists, the
# allocation continues with scripts/rank/fresh3/gpu_job.sh (read at that time; its settings come from CHAIN).
#   HCLIENTS=4 sbatch -p small-b200 --qos=qos_small --gres=gpu:nvidia_b200_1g.45gb:1 -c 6 --mem=46G -t 2-00:00:00 --export=ALL scripts/rank/hyb/dev8_job.sh
#SBATCH --job-name=hyb8
#SBATCH --output=/home/s24124/mscl_v2/runs/rank2/hyb/logs/dev8_%j.log
cd /home/s24124/mscl_v2
F=/home/s24124/mscl_v2/runs/rank2/fresh H=/home/s24124/mscl_v2/runs/rank2/hyb O=/home/s24124/mscl_v2/runs/rank2/hyb/dev8_out
export NNOUT=$F/neural PYTHONPATH=/home/s24124/mscl_v2/python NUMBA_CACHE_DIR=/tmp/nb_$SLURM_JOB_ID
export OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
unset HYB_MODE HYB_ACCEPT_C HYB_TACTICS
export HYB_ARM=hyb
PY=/home/s24124/mscl_lob/baselines/envs/torchb/bin/python
mkdir -p $O/claims $H/logs
export CUDA_MPS_PIPE_DIRECTORY=/tmp/hymps_$SLURM_JOB_ID/pipe CUDA_MPS_LOG_DIRECTORY=/tmp/hymps_$SLURM_JOB_ID/log
mkdir -p $CUDA_MPS_PIPE_DIRECTORY $CUDA_MPS_LOG_DIRECTORY
nvidia-cuda-mps-control -f > /dev/null 2>&1 & sleep 3
A=$(cat $H/ACCEPT)
echo "host $(hostname) dev8 clients ${HCLIENTS:-4} accept $A $(date)"
declare -A CK; while read -r d c; do CK[$d]=$c; done < <($PY -c "
from mscl_v2.baselines.neural import FOLDS
for e, (a, b) in FOLDS.items():
    for d in a + b: print(d, e + '_' + str(0 if d in b else 1))")
work() { while read -r s d z; do [ -z "$z" ] && continue; t=${s}_${d}_s${z//,/}
    [ -f $O/$t.json ] && continue
    [ -f $NNOUT/tf/ckpt/${s}_${CK[$d]}.pt ] || { echo "NO CKPT $t"; continue; }
    mkdir $O/claims/$t 2>/dev/null || continue
    HYB_ACCEPT=$A $PY -u -m mscl_v2.rank.hybrid_arm run $s $d $F/snap/${s}_${d}.npz $O/$t.json 256 $z 4 \
      > $O/claims/$t/log 2>&1 || { echo "FAILED dev8 $t $(date)"; touch $O/claims/$t/FAILED; }
  done < $H/dev8_tasks.txt; }
pids=""; for w in $(seq ${HCLIENTS:-4}); do work & pids="$pids $!"; sleep 5; done
wait $pids
echo quit | nvidia-cuda-mps-control; sleep 2
echo "dev8 done $(date)"
if [ -f /home/s24124/mscl_v2/runs/rank2/fresh3/CHAIN ]; then
  set -a; . /home/s24124/mscl_v2/runs/rank2/fresh3/CHAIN; set +a
  echo "chaining to the third test's GPU job $(date)"
  exec bash /home/s24124/mscl_v2/scripts/rank/fresh3/gpu_job.sh
fi
