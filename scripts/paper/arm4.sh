#!/bin/bash
#SBATCH --job-name=mscl2-arm4
#SBATCH --time=12:00:00
#SBATCH --partition=day,lowpr
#SBATCH -c 8
#SBATCH --requeue
#SBATCH --output=/wd/users/s24124/mscl_v2_run/logs/arm4_%A_%a.log
cd /wd/users/s24124/mscl_v2_run
export FLOWSIM=$PWD/bin/$BIN NUMBA_CACHE_DIR=/tmp/numba_${SLURM_JOB_ID} PYTHONPATH=$PWD/python
SYMS=(AMZN GOOG COST AVGO ADBE MU AAPL CMCSA CSCO EA FB META NFLX PEP PFE PYPL QCOM SBUX T TSLA VZ AMD MSFT INTC NVDA)
.venv/bin/python -u arm_sims.py ${SYMS[$SLURM_ARRAY_TASK_ID]} 8 $ARMS $SEEDS && echo "task done"
