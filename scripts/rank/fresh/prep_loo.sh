#!/bin/bash
#SBATCH --job-name=fr-loo
#SBATCH -c 12
#SBATCH --time=23:59:00
#SBATCH --partition=day,lowpr
#SBATCH --requeue
#SBATCH --exclude=n36,n162,n76,n87,n89,n90,n91,n92,n95,n96,n97,n117,n119,n173,n176,n184,n148,n150,n153,n56,n81,n31
#SBATCH --output=/wd/users/s24124/mscl_v2_fresh/logs/loo_%a.log
# Second pass of one fresh stock (array 0-31; after prep.sh of the same stock): the rest of confirm prep (leave-one-day-out
# M2/M3 fits, excitation, background build), the leave-one-day-out wide-spread law, and the tactic runs of the
# leave-one-day-out Hawkes arms (ours = paper model, hqr) into runs/place_loo (merged by rank2_eval.py). Secondary arms.
set -eu; . /wd/users/s24124/mscl_v2_fresh/scripts/rank/fresh/syms.sh; cd $W
export PYTHONPATH=$W/python FLOWSIM=$W/bin/flow-sim NUMBA_CACHE_DIR=/var/tmp/s24124/numba_${SLURM_JOB_ID} NNOUT=$W/neural
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
read -r -a A <<< "$FRESH"; S=${A[$SLURM_ARRAY_TASK_ID]}; P=".venv/bin/python -u"; echo "$S $(hostname) $(date)"
[ -f logs/pre_$S.ok ] || { echo "first pass not done"; exit 1; }
[ -f logs/prep_$S.ok ] || { $P -c "
import sys, time; sys.path.insert(0, 'python')
from mscl_v2.exp import confirm as C, m1_screen
from mscl_v2.exp.m1_screen import days_with_tables
m1_screen.prep23('$S', 12)  # as confirm.prep after m0_screen.prep and m1_screen.prep
for s, era in C.stock_eras(['$S']):
    days = days_with_tables(s, era)
    for d in days:
        r = C.build_bg(s, d, [x for x in days if x != d])
        print(f\"{s} {era} {d}: BG refill {r['refill']} (training spread {r['spread']:.2f} ticks)\", flush=True)
"; touch logs/prep_$S.ok; }
[ -f logs/wide_$S.ok ] || { $P scripts/paper/wide_law.py $S; touch logs/wide_$S.ok; }
mkdir -p runs/place_loo
for d in $(cut -d' ' -f2 days.txt); do
  [ -f data/flow/real/$d/$S.line.json ] || continue
  [ -f runs/place_loo/${S}_$d.json ] || $P -m mscl_v2.rank.place day $S $d runs/place_loo/${S}_$d.json 12 ours,hqr 1,2 || echo "PLACE FAILED $S $d"
done
echo "task done $(date)"
