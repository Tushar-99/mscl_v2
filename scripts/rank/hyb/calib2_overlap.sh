#!/bin/bash
# Calibration worker for the 14:23 amendment (runs/rank2/NOTES.md), inside an existing allocation (srun --overlap),
# no MPS of its own. TASKS: "A SYM DAY" lines; OUTD: output dir. MOON=1: diagnostic of our full model (market
# orders on, mo_off replaced by the identity), else the hybrid exactly as calib_job.sh. Same claims scheme.
cd /home/s24124/mscl_v2
F=/home/s24124/mscl_v2/runs/rank2/fresh H=/home/s24124/mscl_v2/runs/rank2/hyb
export NNOUT=$F/neural PYTHONPATH=/home/s24124/mscl_v2/python NUMBA_CACHE_DIR=/tmp/nb_ov2_$$
export OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
unset CUDA_MPS_PIPE_DIRECTORY CUDA_MPS_LOG_DIRECTORY
PY=/home/s24124/mscl_lob/baselines/envs/torchb/bin/python
TASKS=${TASKS:?} OUTD=${OUTD:?}; mkdir -p $OUTD/claims
if [ "${MOON:-0}" = 1 ]; then RUN=(-c "import sys; import mscl_v2.rank.hybrid_arm as H; H.mo_off = lambda p: p; H.main(sys.argv[1:])")
else RUN=(-m mscl_v2.rank.hybrid_arm); fi
echo "calib2 $TASKS -> $OUTD moon ${MOON:-0} $(hostname) $(date)"
while read -r a s d; do [ -z "$s" ] && continue; o=$OUTD/${a}_${s}_${d}.json; [ -f $o ] && continue
  mkdir $OUTD/claims/${a}_${s}_${d} 2>/dev/null || continue
  HYB_ACCEPT=$a HYB_TACTICS=none $PY -u "${RUN[@]}" run $s $d $F/snap/${s}_${d}.npz $o 32 1,2 8 \
    > $OUTD/claims/${a}_${s}_${d}/log 2>&1 || { echo "FAILED $a $s $d $(date)"; touch $OUTD/claims/${a}_${s}_${d}/FAILED; }
done < $TASKS
echo "calib2 done $(date)"
