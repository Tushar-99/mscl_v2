#!/bin/bash
# Confirmation study, scheduling only: the OOT closed-loop moments (`confirm oot-sims`, unchanged code, binary and
# seeds copied from the n65 tree /wd/users/s24124/mscl_v2_conf) for the 11 instruments whose inputs were final at
# 10 Dec 2026 ~18:00 IST (development stocks + OOI instruments with both era-C calibrations done), run on dgx-b200 to
# take them off the n65 300-CPU quota. Outputs are rsynced back into the n65 tree by the login node; the n65 array
# tasks of these instruments are held, and run (skipping existing outputs) only if this job fails.
#SBATCH --job-name=mscl2-ootdgx
#SBATCH --time=03:00:00
#SBATCH --output=/home/s24124/mscl_v2_dgx/logs/ootdgx_%j.log
set -eu
M=/home/s24124/mscl_v2_dgx
cd $M
# the binary is run from a node-local copy (exec from the NFS-written /home copy failed with ETXTBSY); same SHA-256
B=/tmp/flowsim_ootdgx_${SLURM_JOB_ID}; cp $M/bin/flow-sim-m7 $B; chmod +x $B
[ "$(sha256sum $B | cut -c1-16)" = 326b9760ee15128f ] || { echo "binary checksum mismatch"; exit 1; }
export PYTHONPATH=$M/python FLOWSIM=$B NUMBA_CACHE_DIR=/tmp/numba_ootdgx_${SLURM_JOB_ID}
J=${SLURM_CPUS_PER_TASK}
echo "on $(hostname) $(date): $STOCKS, $J CPUs"
for S in $STOCKS; do
  echo "ootsims $S start $(date)"
  /home/s24124/mscl_v2/.venv/bin/python -m mscl_v2.exp.confirm oot-sims $S --jobs $J
  echo "ootsims $S done $(date)"
done
echo "task done $(date)"
