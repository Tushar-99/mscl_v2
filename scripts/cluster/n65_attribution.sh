#!/bin/bash
# Stage 8 increment 7: attribution analysis of the increment-7 EXP-5 rerun (both arms; `mscl_v2.exp.attribution`) and
# the under-fill decomposition on the same raw outputs. Writes runs/stage8_inc7/attribution.{json,md},
# decomposition_{main,bg}.{json,md} and the marker ATTR_DONE (or ATTR_FAILED).
#SBATCH --job-name=mscl2-attr
#SBATCH --time=06:00:00
#SBATCH --partition=day
#SBATCH --exclude=n36,n162,n76,n87,n89,n90,n91,n92,n95,n96,n97,n117,n119,n173,n176,n184
#SBATCH --output=/wd/users/s24124/mscl_v2/logs/attribution_%j.log
set -u
W=${W:-/wd/users/s24124/mscl_v2_s8}
cd $W
export PYTHONPATH=$W/python
O=$W/runs/stage8_inc7
rm -f $O/ATTR_DONE $O/ATTR_FAILED
echo "attribution on $(hostname) $(date)"
ok=1
.venv/bin/python -m mscl_v2.exp.attribution $O/raw $O/attribution.json --md $O/attribution.md > /dev/null || ok=0
for arm in main bg; do
  .venv/bin/python -m mscl_v2.exp.underfill $O/raw $O/decomposition_$arm.json --arm $arm --md $O/decomposition_$arm.md \
    > /dev/null || ok=0
done
if [ $ok = 1 ]; then date > $O/ATTR_DONE; else date > $O/ATTR_FAILED; fi
