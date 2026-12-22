#!/bin/bash
#SBATCH --job-name=mscl2-sealb
#SBATCH -c 4
#SBATCH --time=12:00:00
#SBATCH --partition=day,lowpr
#SBATCH --requeue
#SBATCH --output=/wd/users/s24124/mscl_v2_seal/logs/b_%a.log
# Inputs of the two costly baselines for the 8 stocks (array 0-7): neural training arrays, and (task 0) real moments for ABIDES.
set -eu; W=/wd/users/s24124/mscl_v2_seal; cd $W; export PYTHONPATH=$W/python NUMBA_CACHE_DIR=/tmp/numba_${SLURM_JOB_ID} NNOUT=$W/baselines/neural ABOUT=$W/baselines/abides
S=(CSX EBAY MDLZ GILD AMAT TXN REGN INTU); s=${S[$SLURM_ARRAY_TASK_ID]}
.venv/bin/python -u neural.py export $s/A,$s/C; touch baselines/neural/$s.exported
[ $SLURM_ARRAY_TASK_ID = 0 ] && .venv/bin/python -u abides_v2.py real $(IFS=,; echo "${S[*]}")
echo "task done"
