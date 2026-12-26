#!/bin/bash
# Second hybrid (transformer market orders + cancels at the best; runs/rank2/NOTES.md 2026-12-24 15:26) on one DGX
# slice: calib = acceptance grid runs/rank2/hyb2/calib_tasks.txt "AM AC SYM DAY" (tactic "none", every 8th entry,
# seeds 1, 2); dev = tactic runs of runs/rank2/hyb2/dev_tasks.txt (every 4th entry, seeds 1, 2) with "AM AC" from
# runs/rank2/hyb2/ACCEPT, once that file exists. Same commands as calib_job.sh otherwise; claims by atomic mkdir.
#   HCLIENTS=4 sbatch -p small-b200 --qos=qos_small --gres=gpu:nvidia_b200_1g.45gb:1 -c 6 --mem=46G -t 1-00:00:00 --export=ALL scripts/rank/hyb/calib2_job.sh
#SBATCH --job-name=hyb2
#SBATCH --output=/home/s24124/mscl_v2/runs/rank2/hyb2/logs/job_%j.log
cd /home/s24124/mscl_v2
F=/home/s24124/mscl_v2/runs/rank2/fresh H=/home/s24124/mscl_v2/runs/rank2/hyb2
export NNOUT=$F/neural PYTHONPATH=/home/s24124/mscl_v2/python NUMBA_CACHE_DIR=/tmp/nb_$SLURM_JOB_ID
export OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 HYB_MODE=mocb HYB_ARM=hyb2
PY=/home/s24124/mscl_lob/baselines/envs/torchb/bin/python
mkdir -p $H/calib/claims $H/dev_out/claims $H/logs
export CUDA_MPS_PIPE_DIRECTORY=/tmp/hymps_$SLURM_JOB_ID/pipe CUDA_MPS_LOG_DIRECTORY=/tmp/hymps_$SLURM_JOB_ID/log
mkdir -p $CUDA_MPS_PIPE_DIRECTORY $CUDA_MPS_LOG_DIRECTORY
nvidia-cuda-mps-control -f > /dev/null 2>&1 & sleep 3
echo "host $(hostname) hyb2 clients ${HCLIENTS:-4} $(date)"
declare -A CK; while read -r d c; do CK[$d]=$c; done < <($PY -c "
from mscl_v2.baselines.neural import FOLDS
for e, (a, b) in FOLDS.items():
    for d in a + b: print(d, e + '_' + str(0 if d in b else 1))")
ready() { [ -f $NNOUT/tf/ckpt/$1.pt ] && [ $(( $(date +%s) - $(stat -c %Y $NNOUT/tf/ckpt/$1.pt) )) -gt 60 ]; }
calib() { while :; do left=0
    while read -r am ac s d; do [ -z "$s" ] && continue; n=${am}_${ac}_${s}_${d}; o=$H/calib/$n.json; [ -f $o ] && continue
      [ -d $H/calib/claims/$n ] && continue
      ready ${s}_${CK[$d]} || { left=1; continue; }
      mkdir $H/calib/claims/$n 2>/dev/null || continue
      HYB_ACCEPT=$am HYB_ACCEPT_C=$ac HYB_TACTICS=none $PY -u -m mscl_v2.rank.hybrid_arm run $s $d $F/snap/${s}_${d}.npz $o 32 1,2 8 \
        > $H/calib/claims/$n/log 2>&1 || { echo "FAILED calib $n $(date)"; touch $H/calib/claims/$n/FAILED; }
    done < $H/calib_tasks.txt; [ $left = 0 ] && break; sleep 60; done; }
dev() { while [ ! -f $H/ACCEPT ]; do sleep 60; done; read -r AM AC < $H/ACCEPT; while :; do left=0
    while read -r s d; do [ -z "$s" ] && continue; [ -f "$H/dev_out/${s}_${d}.json" ] && continue
      [ -d "$H/dev_out/claims/${s}_${d}" ] && continue
      ready ${s}_${CK[$d]} || { left=1; continue; }
      mkdir $H/dev_out/claims/${s}_${d} 2>/dev/null || continue
      HYB_ACCEPT=$AM HYB_ACCEPT_C=$AC $PY -u -m mscl_v2.rank.hybrid_arm run $s $d $F/snap/${s}_${d}.npz $H/dev_out/${s}_${d}.json 256 1,2 4 \
        > $H/dev_out/claims/${s}_${d}/log 2>&1 || { echo "FAILED dev $s $d $(date)"; touch $H/dev_out/claims/${s}_${d}/FAILED; }
    done < $H/dev_tasks.txt; [ $left = 0 ] && break; sleep 120; done; }
pids=""; for w in $(seq ${HCLIENTS:-4}); do ( calib; dev ) & pids="$pids $!"; sleep 5; done
wait $pids
echo quit | nvidia-cuda-mps-control; echo "done $(date)"
