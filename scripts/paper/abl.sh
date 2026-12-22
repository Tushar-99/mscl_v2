#!/bin/bash
#SBATCH --job-name=mscl2-abl
#SBATCH --time=12:00:00
#SBATCH --partition=day,lowpr
#SBATCH -c 8
#SBATCH --requeue
#SBATCH --output=/wd/users/s24124/mscl_v2_run/logs/abl_%A_%a.log
cd /wd/users/s24124/mscl_v2_run
export FLOWSIM=$PWD/bin/flow-sim-a NUMBA_CACHE_DIR=/tmp/numba_${SLURM_JOB_ID} PYTHONPATH=$PWD/python
SYMS=(AMZN GOOG COST AVGO ADBE MU AAPL CMCSA CSCO EA FB META NFLX PEP PFE PYPL QCOM SBUX T TSLA VZ AMD MSFT INTC NVDA)
.venv/bin/python -u ablate.py ${SYMS[$SLURM_ARRAY_TASK_ID]} 8 && echo "task done"
