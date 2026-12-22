#!/bin/bash
#SBATCH --job-name=mscl2-ab3
#SBATCH --time=23:59:00
#SBATCH --partition=day,lowpr
#SBATCH -c 12
#SBATCH --requeue
#SBATCH --output=logs/ab3_%A_%a.log
# ABIDES tuned by CMA-ES (addendum part 2): one fold of one stock-era per task, UNITS="SYM/ERA:FOLD ...". Every simulation is limited
# to 12 GB of address space and 40 min; the number of parallel simulations to what the node has free (10 GB each, at most 12).
cd $SLURM_SUBMIT_DIR; export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 MSCL_ROOT=/wd/users/s24124/mscl/ext/mscl_abides ABIDES_ROOT=/wd/users/s24124/mscl/ext/abides-jpmc-public
export PYTHONPATH=$PWD/python NUMBA_CACHE_DIR=/tmp/numba_${SLURM_JOB_ID}
read -r -a U <<< "$UNITS"; t=${U[$SLURM_ARRAY_TASK_ID]}
G=$(awk "/MemAvailable/{print int(\$2/1048576)}" /proc/meminfo); P=$((G/10)); [ $P -gt 12 ] && P=12; [ $P -lt 2 ] && { echo "node $(hostname) has $G GB free"; exit 1; }
echo "$t $(hostname) free ${G}G processes $P $(date)"
.venv/bin/python -u abides_cma.py ${t%:*} ${t#*:} $P ${MODE:-both}; echo "task done $t $(date)"
