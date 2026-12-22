#!/bin/bash
# Stage 8 increment 8, mechanism check of M7 on EXP-5 entries: INTC and AMD on 30 Dec 2019 (held-out day of the
# leave-one-day-out parameters), background alone, 8 seeds for every entry. Array 0-5 = (INTC, AMD) x (m3qdrx = the
# Stage 7 background, m3qdrxt = + M7 sizes by the queue hit, m3qdrx7 = + M7 sizes and the M6 rate, refitted jointly).
# Params copied to runs/stage8_inc8/m7check/params/<variant>_<SYM>.json. Not an adoption: the screen decides.
#SBATCH --job-name=mscl2-m7chk
#SBATCH --time=12:00:00
#SBATCH --partition=day,lowpr
#SBATCH --requeue
#SBATCH --exclude=n36,n162,n76,n87,n89,n90,n91,n92,n95,n96,n97,n117,n119,n173,n176,n184
#SBATCH --output=/wd/users/s24124/mscl_v2/logs/m7check_%A_%a.log
set -eu
W=${W:-/wd/users/s24124/mscl_v2_s8}
cd $W
SYMS=(INTC INTC INTC AMD AMD AMD); MODS=(m3qdrx m3qdrxt m3qdrx7 m3qdrx m3qdrxt m3qdrx7)
S=${SYMS[$SLURM_ARRAY_TASK_ID]}; M=${MODS[$SLURM_ARRAY_TASK_ID]}
O=$W/runs/stage8_inc8/m7check
mkdir -p $O/$M
STEM=$O/$M/${S}_2019-12-30_s0of1
if [ -f $STEM.json ]; then echo "already done"; exit 0; fi
echo "$S $M on $(hostname) $(date)"
bin/exp5_m7 data/nasdaq/itch/2019-12-30 $S --model m3 --params $O/params/${M}_$S.json --out $STEM \
  --procs ${SLURM_CPUS_PER_TASK:-8} --seeds 8 --seeds-sub 8
echo "done $(date)"
