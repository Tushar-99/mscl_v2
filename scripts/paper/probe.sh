#!/bin/bash
#SBATCH --job-name=mscl2-probe
#SBATCH --time=23:59:00
#SBATCH --partition=day,lowpr
#SBATCH -c 11
#SBATCH --requeue
#SBATCH --output=/wd/users/s24124/mscl_v2_run/logs/probe_%A_%a.log
cd /wd/users/s24124/mscl_v2_run
export FLOWSIM=$PWD/bin/flow-sim-a NUMBA_CACHE_DIR=/tmp/numba_${SLURM_JOB_ID} PYTHONPATH=$PWD/python
U=(MSFT_A MSFT_C AMD_A AMD_C INTC_A INTC_C NVDA_A NVDA_C AAPL_A CSCO_A PEP_C TSLA_A)
i=$SLURM_ARRAY_TASK_ID; M=(m3qdrktv m3qdrktm); u=${U[$((i/4))]}; f=$((i/2%2)); export ABM_MODEL=${M[$((i%2))]}
.venv/bin/python -m mscl_v2.exp.abm_calib probe ${u%_*} ${u#*_} $f m3qdr --jobs 11 && echo "task done"
