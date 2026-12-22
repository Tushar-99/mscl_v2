#!/bin/bash
#SBATCH --job-name=mscl2-cal
#SBATCH --time=23:59:00
#SBATCH --partition=day,lowpr
#SBATCH -c 16
#SBATCH --requeue
#SBATCH --output=/wd/users/s24124/mscl_v2_run/logs/cal_%A_%a.log
cd /wd/users/s24124/mscl_v2_run
export FLOWSIM=$PWD/bin/flow-sim-a NUMBA_CACHE_DIR=/tmp/numba_${SLURM_JOB_ID} PYTHONPATH=$PWD/python ABM_MODEL=m3qdrktv ABM_BOUNDS=wide
SYMS=(AMD MSFT INTC NVDA AAPL ADBE AMZN AVGO CMCSA COST CSCO EA FB GOOG MU NFLX PEP PFE PYPL QCOM SBUX T TSLA VZ)
i=$SLURM_ARRAY_TASK_ID; S=${SYMS[$((i/4))]}; ER=(A C); e=${ER[$((i/2%2))]}; f=$((i%2)); [ $S = FB ] && [ $e = C ] && S=META
echo "cal $S $e $f $(hostname) $(date)"
[ -f data/flow/abm/${S}_${e}_${f}_labc_m3qdrktv_wide/calibration.json ] || .venv/bin/python -m mscl_v2.exp.abm_calib calibrate $S $e $f labc --jobs 16 --pop 8 --gens 16
.venv/bin/python -m mscl_v2.exp.abm_calib evaluate $S $e $f labc --jobs 16 && .venv/bin/python -m mscl_v2.exp.abm_calib evaluate $S $e $f m3qdr --jobs 16 && echo "task done $(date)"
