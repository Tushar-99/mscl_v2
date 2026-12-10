#!/bin/bash
# Stage 8 increment 7: under-fill decomposition of the EXP-5 raw outputs (both arms). Writes runs/stage8_inc7/.
#SBATCH --job-name=mscl2-uf
#SBATCH --time=02:00:00
#SBATCH --partition=day
#SBATCH --cpus-per-task=8
#SBATCH --exclude=n36,n162,n76,n87,n89,n90,n91,n92,n95,n96,n97,n117,n119,n173,n176,n184
#SBATCH --output=/wd/users/s24124/mscl_v2/logs/underfill_%j.log
set -eu
W=${W:-/wd/users/s24124/mscl_v2_s8}
cd $W
export PYTHONPATH=$W/python
O=$W/runs/stage8_inc7
mkdir -p $O
for arm in main bg; do
  .venv/bin/python -m mscl_v2.exp.underfill runs/stage8_inc6/raw $O/underfill_$arm.json --arm $arm --md $O/underfill_$arm.md
done
date > $O/UF_DONE
