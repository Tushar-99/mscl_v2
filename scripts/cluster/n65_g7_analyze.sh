#!/bin/bash
# Stage 7 increment 10 (G7): analyses after the recovery arrays (run with --dependency=afterany:<bg job>).
#SBATCH --job-name=mscl2-g7an
#SBATCH --time=01:00:00
#SBATCH --exclude=n36,n162,n76,n87,n89,n90,n91,n92,n95,n96,n97,n117,n119,n173,n184
#SBATCH --output=/wd/users/s24124/mscl_v2/logs/g7_analyze_%j.log
set -u
W=${W:-/wd/users/s24124/mscl_v2_g7}
cd $W
export PYTHONPATH=$W/python
O=runs/stage7_inc10
RECOV_MODEL=m3qdrx RECOV_ERA=A RECOV_SETS=20 .venv/bin/python -m mscl_v2.exp.m3_recovery analyze $O/recov_INTC_A.json INTC
RECOV_MODEL=m3qdr RECOV_ERA=C RECOV_SETS=20 .venv/bin/python -m mscl_v2.exp.m3_recovery analyze $O/recov_AMD_C.json AMD
.venv/bin/python -m mscl_v2.exp.abm_calib recovery-summary $O/abm_recovery.json \
  data/flow/abm/INTC_A_0_labc_m3qdrx_wide/recov data/flow/abm/AMD_C_0_labc/recov
sacct -j ${G7_JOBS:-180623,180624} -X -n -o JobID%14,State,Elapsed > $O/g7_sacct.txt
date > $O/G7_ANALYSIS_DONE
