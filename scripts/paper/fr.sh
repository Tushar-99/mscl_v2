#!/bin/bash
#SBATCH --job-name=mscl2-fr
#SBATCH -c 8
#SBATCH --time=12:00:00
#SBATCH --partition=day,lowpr
#SBATCH --requeue
#SBATCH --output=logs/fr_%A_%a.log
cd $SLURM_SUBMIT_DIR; export PYTHONPATH=$PWD/python FLOWSIM=${FS:-$PWD/bin/flow-sim-a} NUMBA_CACHE_DIR=/tmp/numba_${SLURM_JOB_ID}
read -r -a S <<< "$SYMLIST"; .venv/bin/python -u flow_response.py ${S[$SLURM_ARRAY_TASK_ID]} 8 m3qdrktv,m1
