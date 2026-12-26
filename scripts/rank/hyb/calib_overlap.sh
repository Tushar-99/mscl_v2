#!/bin/bash
# Calibration worker inside an existing allocation (srun --jobid=<job> --overlap), no MPS daemon of its own:
# same claims, task list and command as the calib phase of calib_job.sh; exits when no ready task is left.
cd /home/s24124/mscl_v2
F=/home/s24124/mscl_v2/runs/rank2/fresh H=/home/s24124/mscl_v2/runs/rank2/hyb
export NNOUT=$F/neural PYTHONPATH=/home/s24124/mscl_v2/python NUMBA_CACHE_DIR=/tmp/nb_ov_$$
export OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
unset CUDA_MPS_PIPE_DIRECTORY CUDA_MPS_LOG_DIRECTORY
PY=/home/s24124/mscl_lob/baselines/envs/torchb/bin/python
mkdir -p $H/calib/claims
declare -A CK; while read -r d c; do CK[$d]=$c; done < <($PY -c "
from mscl_v2.baselines.neural import FOLDS
for e, (a, b) in FOLDS.items():
    for d in a + b: print(d, e + '_' + str(0 if d in b else 1))")
ready() { [ -f $NNOUT/tf/ckpt/$1.pt ] && [ $(( $(date +%s) - $(stat -c %Y $NNOUT/tf/ckpt/$1.pt) )) -gt 60 ]; }
echo "overlap calib $(hostname) $(date)"
while :; do did=0
  while read -r a s d; do [ -z "$s" ] && continue; o=$H/calib/${a}_${s}_${d}.json; [ -f $o ] && continue
    [ -d $H/calib/claims/${a}_${s}_${d} ] && continue
    ready ${s}_${CK[$d]} || continue
    mkdir $H/calib/claims/${a}_${s}_${d} 2>/dev/null || continue
    did=1
    HYB_ACCEPT=$a HYB_TACTICS=none $PY -u -m mscl_v2.rank.hybrid_arm run $s $d $F/snap/${s}_${d}.npz $o 32 1,2 8 \
      > $H/calib/claims/${a}_${s}_${d}/log 2>&1 || { echo "FAILED calib $a $s $d $(date)"; touch $H/calib/claims/${a}_${s}_${d}/FAILED; }
  done < $H/calib_tasks.txt
  [ $did = 0 ] && { [ $(ls $H/calib/*.json 2>/dev/null | wc -l) -ge 128 ] && break; sleep 60; }
done
echo "overlap calib done $(date)"
