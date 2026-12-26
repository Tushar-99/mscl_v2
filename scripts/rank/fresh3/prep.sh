#!/bin/bash
#SBATCH --job-name=f3-prep
#SBATCH -c 12
#SBATCH --time=23:59:00
#SBATCH --partition=day,lowpr
#SBATCH --requeue
#SBATCH --exclude=n36,n162,n76,n87,n89,n90,n91,n92,n95,n96,n97,n117,n119,n173,n176,n184,n148,n150,n153,n56,n81,n31
#SBATCH --output=/wd/users/s24124/mscl_v2_fresh3/logs/prep_%a.log
# One new stock (array 0-15), the CPU arms of the third test only: day statistics and bins (m0_screen.prep,
# m1_screen.prep; the two-fold fits read them), two-fold fits of every stochastic arm (foldfit2.py), the join step of
# our model (as the second test), then tactic runs of real + the four two-fold CPU arms. Same commands as
# scripts/rank/fresh/prep.sh; dropped (secondary in the second test, not used here): ours_hf, leave-one-day-out
# qr/pois tactic runs, closed-loop moments, prep_loo.sh. Every step skips what exists.
set -eu; . /wd/users/s24124/mscl_v2_fresh3/scripts/rank/fresh3/syms.sh; cd $W
export PYTHONPATH=$W/python FLOWSIM=$W/bin/flow-sim NUMBA_CACHE_DIR=/var/tmp/s24124/numba_${SLURM_JOB_ID} NNOUT=$W/neural
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
read -r -a A <<< "$FRESH"; S=${A[$SLURM_ARRAY_TASK_ID]}; P=".venv/bin/python -u"; echo "$S $(hostname) $(date)"
[ -f logs/pre_$S.ok ] || { $P -c "import sys; sys.path.insert(0, 'python'); from mscl_v2.exp import m0_screen, m1_screen; m0_screen.prep('$S'); m1_screen.prep('$S')"; touch logs/pre_$S.ok; }
[ -f logs/hf_$S.ok ] || { $P scripts/rank/foldfit2.py $S 12; touch logs/hf_$S.ok; }
export JA_WORK=runs/ja/$S JA_BASE=m3qdrktv; mkdir -p $JA_WORK
if [ ! -f logs/ja_$S.ok ]; then
  for it in 0 1; do
    $P scripts/rank/ja_fit.py hftasks $S | xargs -P 12 -L 1 bash -c "$P scripts/rank/ja_fit.py hfsim $it \$0 \$1 \$2 \$3"
    $P scripts/rank/ja_fit.py hffit $it $S
  done
  $P scripts/rank/ja_fit.py hfparams 2 m3qdrktv_ja_hf $S; touch logs/ja_$S.ok
fi
ARMS=real,ours_ja_hf,hqr_hf,qr_hf,pois_hf
for d in $(cut -d' ' -f2 days.txt); do
  [ -f data/flow/real/$d/$S.line.json ] || continue
  # 8-run rule (runs/rank2/NOTES.md 2026-12-25 10:56): seeds 1-8 on every 4th entry, original entry numbers
  mkdir -p runs/place8
  [ -f runs/place8/${S}_$d.json ] || $P scripts/rank/hyb/place8.py $S $d runs/place8/${S}_$d.json 12 $ARMS 1,2,3,4,5,6,7,8 4 || echo "PLACE FAILED $S $d"
done
echo "task done $(date)"
