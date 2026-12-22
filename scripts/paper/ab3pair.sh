#!/bin/bash
#SBATCH --job-name=mscl2-ab3
#SBATCH --time=23:59:00
#SBATCH --partition=day,lowpr
#SBATCH -c 12
#SBATCH --requeue
#SBATCH --output=logs/ab3p_%A_%a.log
# Scheduling only: both folds of one stock-era in one job (UNITS="SYM/ERA ..."), each running the frozen abides_cma.py.
# A generation waits for its slowest simulation, so the two searches share the job's cores while either waits.
# Memory: 10 GB per simulation, split between the two searches.
cd $SLURM_SUBMIT_DIR; export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 MSCL_ROOT=/wd/users/s24124/mscl/ext/mscl_abides ABIDES_ROOT=/wd/users/s24124/mscl/ext/abides-jpmc-public
export PYTHONPATH=$PWD/python NUMBA_CACHE_DIR=/tmp/numba_${SLURM_JOB_ID}
read -r -a U <<< "$UNITS"; u=${U[$SLURM_ARRAY_TASK_ID]}
G=$(awk "/MemAvailable/{print int(\$2/1048576)}" /proc/meminfo); P=$((G/20)); [ $P -gt 12 ] && P=12; [ $P -lt 2 ] && { echo "node $(hostname) has $G GB free"; exit 1; }
echo "$u $(hostname) free ${G}G processes $P per fold $(date)"
for f in 0 1; do .venv/bin/python -u abides_cma.py $u $f $P ${MODE:-both} > logs/ab3p_${SLURM_ARRAY_JOB_ID}_${SLURM_ARRAY_TASK_ID}_f$f.log 2>&1 & done; wait; echo "task done $u $(date)"
