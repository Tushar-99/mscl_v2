#!/bin/bash
#SBATCH --job-name=mscl2-one
#SBATCH --time=06:00:00
#SBATCH --partition=day,lowpr
#SBATCH -c 8
#SBATCH --exclude=n36,n162,n76,n87,n89,n90,n91,n92,n95,n96,n97,n117,n119,n173,n176,n184,n148,n150,n153
#SBATCH --output=/wd/users/s24124/mscl_v2_run/logs/one_%j.log
cd /wd/users/s24124/mscl_v2_run
export NUMBA_CACHE_DIR=/tmp/numba_${SLURM_JOB_ID} PYTHONPATH=$PWD/python FLOWSIM=${FLOWSIM:-$PWD/bin/flow-sim-s}
.venv/bin/python -u $CMD
