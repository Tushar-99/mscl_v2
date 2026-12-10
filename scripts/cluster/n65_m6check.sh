#!/bin/bash
# Stage 8 increment 7, mechanism check: EXP-5 entries of INTC and AMD on 30 Dec 2019 with the background alone, the
# plain in-sample refit of Stage 7 increment 8 vs the M6 hit-queue refit of increment 9 (same day, same procedure).
# Array 0-3 = (INTC, AMD) × (plain, m6). Params copied to runs/stage8_inc7/m6check/params/ (from
# /var/tmp/s24124/store/lone). Not an adoption: M6 stays off; this only tests whether thin-queue market orders move
# the join-order fills toward the real queue.
#SBATCH --job-name=mscl2-m6chk
#SBATCH --time=12:00:00
#SBATCH --partition=day,lowpr
#SBATCH --requeue
#SBATCH --exclude=n36,n162,n76,n87,n89,n90,n91,n92,n95,n96,n97,n117,n119,n173,n176,n184
#SBATCH --output=/wd/users/s24124/mscl_v2/logs/m6check_%A_%a.log
set -eu
W=${W:-/wd/users/s24124/mscl_v2_s8}
cd $W
SYMS=(INTC INTC AMD AMD); MODS=(plain m6 plain m6)
S=${SYMS[$SLURM_ARRAY_TASK_ID]}; M=${MODS[$SLURM_ARRAY_TASK_ID]}
O=$W/runs/stage8_inc7/m6check
mkdir -p $O/$M
STEM=$O/$M/${S}_2019-12-30_s0of1
if [ -f $STEM.json ]; then echo "already done"; exit 0; fi
echo "$S $M on $(hostname) $(date)"
bin/exp5_attr data/nasdaq/itch/2019-12-30 $S --model m3 --params $O/params/${M}_$S.json --out $STEM \
  --procs ${SLURM_CPUS_PER_TASK:-8} --seeds 8 --seeds-sub 8
echo "done $(date)"
