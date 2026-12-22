#!/bin/bash
#SBATCH --job-name=mscl2-abides
#SBATCH --time=23:00:00
#SBATCH --partition=day,lowpr
#SBATCH -c 8
#SBATCH --output=logs/abs2_%A_%a.log
# Search of 128 configurations for one stock-era. Every process is limited to 9 GB of address space, and the number of
# processes to what the node has free: an earlier version without limits exhausted the memory of shared nodes.
cd $SLURM_SUBMIT_DIR; export ABOUT=$PWD/baselines/abides OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 MSCL_ROOT=/wd/users/s24124/mscl/ext/mscl_abides ABIDES_ROOT=/wd/users/s24124/mscl/ext/abides-jpmc-public
read -r -a U <<< "${UNITS:-AMD/A AMD/C MSFT/A MSFT/C INTC/A INTC/C NVDA/A NVDA/C AAPL/A AAPL/C CSCO/A CSCO/C PEP/A PEP/C TSLA/A TSLA/C}"; u=${U[$SLURM_ARRAY_TASK_ID]}
G=$(awk "/MemAvailable/{print int(\$2/1048576)}" /proc/meminfo); P=$((G/12)); [ $P -gt 8 ] && P=8; [ $P -lt 1 ] && { echo "node $(hostname) has $G GB free"; exit 1; }
echo "$u $(hostname) free ${G}G processes $P"
( ulimit -v 9000000; seq 0 127 | xargs -P $P -I{} timeout 3600 /wd/users/s24124/mscl/env_abides/bin/python -W ignore abides_v2.py search $u {} 2>&1 | grep -E "rows|MemoryError|Killed" )
echo "task done $u $(ls $ABOUT/search2/${u/\//_} | wc -l)"
echo "testing"; export PYTHONPATH=$PWD/python NUMBA_CACHE_DIR=/tmp/numba_${SLURM_JOB_ID}
.venv/bin/python -u abides_test.py $u $P
