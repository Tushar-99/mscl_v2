#!/bin/bash
# Confirmation study (runs/confirm/PREREGISTRATION.md). Tree /wd/users/s24124/mscl_v2_conf (data/.venv symlinked to the
# main n65 tree; bin/flow-sim-m7 = the Experiment 15 musl build with M7). Array index = position in SYMS.
#   KIND=prep  sbatch -c 12 --array=0-20 scripts/cluster/n65_confirm.sh   fits + BG + closed-loop moments (OOI)
#   KIND=cal ERA=A FOLD=0 sbatch -c 16 --array=0-20 --dependency=aftercorr:<prep> scripts/cluster/n65_confirm.sh
#   KIND=oot   sbatch -c 8 --array=0-24 scripts/cluster/n65_confirm.sh   OOT fits (SYMS_ALL) after the OOT tables
#   KIND=ootsims sbatch -c 8 --array=0-24 scripts/cluster/n65_confirm.sh OOT closed-loop moments (needs calibrations)
#SBATCH --job-name=mscl2-conf
#SBATCH --time=23:59:00
#SBATCH --partition=day,lowpr
#SBATCH --requeue
#SBATCH --exclude=n36,n162,n76,n87,n89,n90,n91,n92,n95,n96,n97,n117,n119,n173,n176,n184
#SBATCH --output=/wd/users/s24124/mscl_v2/logs/conf_%x_%A_%a.log
set -eu
W=${W:-/wd/users/s24124/mscl_v2_conf}
cd $W
export PYTHONPATH=$W/python FLOWSIM=$W/bin/flow-sim-m7 NUMBA_CACHE_DIR=${TMPDIR:-/tmp}/numba_${SLURM_JOB_ID}_${SLURM_ARRAY_TASK_ID:-0}
J=${SLURM_CPUS_PER_TASK:-8}
SYMS=(AAPL ADBE AMZN AVGO CMCSA COST CSCO EA FB META GOOG MU NFLX PEP PFE PYPL QCOM SBUX T TSLA VZ)
SYMS_ALL=(AMD MSFT INTC NVDA "${SYMS[@]}")
case ${KIND:-prep} in
  prep)
    S=${SYMS[$SLURM_ARRAY_TASK_ID]}
    echo "prep $S on $(hostname) $(date)"
    .venv/bin/python -m mscl_v2.exp.confirm prep $S --threads $J
    .venv/bin/python -m mscl_v2.exp.confirm sims $S --jobs $J
    ;;
  cal)
    S=${SYMS[$SLURM_ARRAY_TASK_ID]}
    if { [ $S = FB ] && [ $ERA = C ]; } || { [ $S = META ] && [ $ERA = A ]; }; then echo "skip $S $ERA"; exit 0; fi
    export ABM_MODEL=m3qdrkt ABM_BOUNDS=wide
    echo "cal $S $ERA $FOLD on $(hostname) $(date)"
    [ -f data/flow/abm/${S}_${ERA}_${FOLD}_labc_m3qdrkt_wide/calibration.json ] || \
      .venv/bin/python -m mscl_v2.exp.abm_calib calibrate $S $ERA $FOLD labc --jobs $J --pop 8 --gens 16
    .venv/bin/python -m mscl_v2.exp.abm_calib evaluate $S $ERA $FOLD labc --jobs $J
    .venv/bin/python -m mscl_v2.exp.abm_calib evaluate $S $ERA $FOLD m3qdr --jobs $J
    ;;
  oot)
    S=${SYMS_ALL[$SLURM_ARRAY_TASK_ID]}
    echo "oot $S on $(hostname) $(date)"
    .venv/bin/python -m mscl_v2.exp.confirm oot $S --threads $J
    case $S in AMD|MSFT|INTC|NVDA) .venv/bin/python -m mscl_v2.exp.confirm oot-dev $S ;; esac
    ;;
  ootsims)
    S=${SYMS_ALL[$SLURM_ARRAY_TASK_ID]}
    echo "ootsims $S on $(hostname) $(date)"
    .venv/bin/python -m mscl_v2.exp.confirm oot-sims $S --jobs $J
    ;;
esac
echo "task done $(date)"
