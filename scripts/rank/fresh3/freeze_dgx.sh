#!/bin/bash
# DGX side of the third test's freeze: hashes of the hybrid, transformer and analysis code, the GPU scripts, the
# binding, the protocol and the stock list -> runs/rank2/FREEZE3_DGX.sha256
cd /home/s24124/mscl_v2
sha256sum python/mscl_v2/rank/hybrid_arm.py python/mscl_v2/rank/neural_arm.py python/mscl_v2/rank/analyze.py \
  python/mscl_v2/rank/place.py python/mscl_v2/baselines/neural.py python/mscl_v2/baselines/neural_tf.py \
  python/mscl_v2/_core.cpython-312-x86_64-linux-gnu.so \
  scripts/rank/rank3_eval.py scripts/rank/hyb/calib_eval.py scripts/rank/hyb/dev_eval.py scripts/rank/hyb/calib_job.sh \
  scripts/rank/hyb/calib_overlap.sh scripts/rank/fresh3/*.sh \
  runs/rank2/hyb/calib_tasks.txt runs/rank2/hyb/dev_tasks.txt runs/rank2/fresh3/units.txt runs/rank2/fresh3/tasks.txt \
  reports/ranking3_protocol.md runs/rank2/FRESH3_STOCKS.md 2>/dev/null > runs/rank2/FREEZE3_DGX.sha256
wc -l < runs/rank2/FREEZE3_DGX.sha256
