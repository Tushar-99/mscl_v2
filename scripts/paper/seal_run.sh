#!/bin/bash
#SBATCH --job-name=mscl2-seal
#SBATCH -c 12
#SBATCH --time=23:59:00
#SBATCH --partition=day,lowpr
#SBATCH --requeue
#SBATCH --output=/wd/users/s24124/mscl_v2_seal/logs/run_%A_%a.log
# One sealed stock, whole pipeline (array 0-24; 16 = BKNG, the stress stock). Every step skips what exists, so a rerun after a crash is identical.
set -eu; W=/wd/users/s24124/mscl_v2_seal; cd $W
export PYTHONPATH=$W/python FLOWSIM=$W/bin/flow-sim NUMBA_CACHE_DIR=/tmp/numba_${SLURM_JOB_ID}
SYMS=(CSX EBAY EXC MDLZ GILD MNST FAST XEL AMAT ADI TXN AMGN PAYX ROST MAR MCHP BKNG ISRG REGN VRTX INTU LRCX KLAC ORLY IDXX); S=${SYMS[$SLURM_ARRAY_TASK_ID]}
P=".venv/bin/python -u"; echo "$S $(hostname) $(date)"
[ -f logs/prep_$S.ok ] || { $P -m mscl_v2.exp.confirm prep $S --threads 12; touch logs/prep_$S.ok; }
[ -f logs/wide_$S.ok ] || { $P wide_law.py $S; touch logs/wide_$S.ok; }
$P arm_sims.py $S 12 m0,m1,m3qdrkt,m3qdrktv 1,2
$P foldfit.py $S 12 later
case $S in CSX|EBAY|MDLZ|GILD|AMAT|TXN|REGN|INTU) $P foldfit.py $S 12;; esac
echo "task done $(date)"
