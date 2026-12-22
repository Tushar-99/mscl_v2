#!/bin/bash
# Stage 8 increment 8: submit the EXP-5 main-arm shards of one stock-era (lines of runs/stage8_inc8/tasks.txt) with
# the current selection. Run on n65 from the m7 tree. Prints the array job id.  Usage: submit_main.sh SYM ERA
set -eu
W=/wd/users/s24124/mscl_v2_m7
cd $W
SYM=$1; ERA=$2
T=runs/stage8_inc8/tasks_main_${SYM}_$ERA.txt
PYTHONPATH=python .venv/bin/python - "$SYM" "$ERA" "$T" <<'PY'
import sys
from mscl_v2.exp.exp5 import ERAS, HALF_DAYS
sym, era, out = sys.argv[1:]
days = [d for d in ERAS[era] if d not in HALF_DAYS]
lines = [l for l in open("runs/stage8_inc8/tasks.txt") if l.startswith(f"main {sym} ") and l.split()[2] in days]
assert lines, (sym, era)
open(out, "w").writelines(lines)
PY
N=$(wc -l < $T)
sbatch --parsable -c 8 --array=0-$((N - 1)) \
  --export=ALL,W=$W,BIN=bin/exp5_m7,RAW=runs/stage8_inc8/raw,TASKS=$T,EXP5_SELECTION=$W/runs/stage8_inc8/selection.json,EXP5_BG_MODEL=m3qdrxt \
  scripts/cluster/n65_exp5.sh
