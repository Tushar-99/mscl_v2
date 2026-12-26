#!/bin/bash
#SBATCH --job-name=fr-prep
#SBATCH -c 12
#SBATCH --time=23:59:00
#SBATCH --partition=day,lowpr
#SBATCH --requeue
#SBATCH --exclude=n36,n162,n76,n87,n89,n90,n91,n92,n95,n96,n97,n117,n119,n173,n176,n184,n148,n150,n153,n56,n81,n31
#SBATCH --output=/wd/users/s24124/mscl_v2_fresh/logs/prep_%a.log
# One fresh stock (array 0-31), the arms of the primary test first: day statistics and leave-one-day-out Poisson and
# queue-reactive fits (the cheap part of confirm prep), two-fold fits of all stochastic arms (incl. the adopted
# join-timing model), tactic runs, closed-loop moments for J. The costly leave-one-day-out fits of the Hawkes arms and the
# paper model (secondary) run afterwards in prep_loo.sh (runs/rank2/NOTES.md 2026-12-23 14:25: CPU share). Transformer
# inputs: nn.sh. Every step skips what exists.
set -eu; . /wd/users/s24124/mscl_v2_fresh/scripts/rank/fresh/syms.sh; cd $W
export PYTHONPATH=$W/python FLOWSIM=$W/bin/flow-sim NUMBA_CACHE_DIR=/var/tmp/s24124/numba_${SLURM_JOB_ID} NNOUT=$W/neural
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
read -r -a A <<< "$FRESH"; S=${A[$SLURM_ARRAY_TASK_ID]}; P=".venv/bin/python -u"; echo "$S $(hostname) $(date)"
# confirm prep = m0_screen.prep + m1_screen.prep + m1_screen.prep23 + build_bg; the first two here, the rest in prep_loo.sh
[ -f logs/pre_$S.ok ] || { $P -c "import sys; sys.path.insert(0, 'python'); from mscl_v2.exp import m0_screen, m1_screen; m0_screen.prep('$S'); m1_screen.prep('$S')"; touch logs/pre_$S.ok; }
[ -f logs/hf_$S.ok ] || { $P scripts/rank/foldfit2.py $S 12; touch logs/hf_$S.ok; }
# the adopted model (join multipliers by level age, runs/rank2/NOTES.md 10:50): two damped steps on the training fold
export JA_WORK=runs/ja/$S JA_BASE=m3qdrktv; mkdir -p $JA_WORK
if [ ! -f logs/ja_$S.ok ]; then
  for it in 0 1; do
    $P scripts/rank/ja_fit.py hftasks $S | xargs -P 12 -L 1 bash -c "$P scripts/rank/ja_fit.py hfsim $it \$0 \$1 \$2 \$3"
    $P scripts/rank/ja_fit.py hffit $it $S
  done
  $P scripts/rank/ja_fit.py hfparams 2 m3qdrktv_ja_hf $S; touch logs/ja_$S.ok
fi
# tactic runs of the CPU arms (as place.sh), then the closed-loop moments of the five two-fold arms (J, secondary)
ARMS=real,ours_ja_hf,ours_hf,hqr_hf,qr_hf,pois_hf,qr,pois  # leave-one-day-out ours, hqr: prep_loo.sh
for d in $(cut -d' ' -f2 days.txt); do
  [ -f data/flow/real/$d/$S.line.json ] || continue
  [ -f runs/place/${S}_$d.json ] || $P -m mscl_v2.rank.place day $S $d runs/place/${S}_$d.json 12 $ARMS 1,2 || echo "PLACE FAILED $S $d"
done
# a process pool hung once in testing (n188, 14:20): time-limited, retried once (finished tasks are kept)
for try in 1 2; do [ -f logs/mom_$S.ok ] && break
  timeout 5h $P scripts/rank/foldfit2.py $S 12 moments m0_hf,m1_hf,m3qr_hf,m3qdrktv_hf,m3qdrktv_ja_hf && touch logs/mom_$S.ok || echo "MOMENTS try $try failed"
done
echo "task done $(date)"
