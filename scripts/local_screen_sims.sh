#!/bin/bash
# Closed-loop screen runs on a workstation instead of n65: the same steps as scripts/cluster/n65_m1_sims.sh for the
# lines of a task file ("MODEL SYM DATE SEED"), N at a time. Needs locally the ITCH replay tables
# (data/nasdaq/itch/DATE/SYM.arrow), the leave-one-day-out parameter files, the m1 bins and the stock edges.
#   scripts/local_screen_sims.sh runs/stage7_inc3/screen_tasks_v2.txt 24 [SYM ...]
set -eu
cd "$(dirname "$0")/.."
TASKS=$1; N=${2:-8}; shift 2 || true
SYMS="${*:-AMD MSFT INTC NVDA}"
one() {
  read -r MODEL S D SEED <<< "$1"
  local stats=data/flow/stats/sim2_$MODEL/$S/${D}_s$SEED.pkl
  [ -f "$stats" ] && return 0
  mkdir -p data/flow/sim2_$MODEL/$S
  local STEM=data/flow/sim2_$MODEL/$S/${D}_s$SEED
  target/release/flow-sim data/nasdaq/itch/$D $S --model ${MODEL:0:2} --params data/flow/params/$MODEL/$S/loo_$D.json \
    --from 09:45 --to 15:45 --seed $SEED --out $STEM > $STEM.line.json.tmp && mv $STEM.line.json.tmp $STEM.line.json
  PYTHONPATH=python .venv/bin/python -m mscl_v2.exp.m1_screen sim-stats $MODEL $S $D $SEED $STEM
  rm -f $STEM.flow.arrow $STEM.orders.arrow $STEM.grid.arrow
  echo "done $1"
}
export -f one
grep -E " ($(echo $SYMS | tr ' ' '|')) " "$TASKS" | xargs -P "$N" -I{} bash -c 'one "$@" || echo "FAILED $@"' _ {}
