#!/bin/bash
# Tree of the fresh-stock test (n65), made at the freeze: frozen code, its own empty data directory. Run from anywhere.
set -eu; . /wd/users/s24124/mscl_v2_rank2/scripts/rank/fresh/syms.sh
R=/wd/users/s24124/mscl_v2_rank2; S=/wd/users/s24124/mscl_v2_seal
[ -e $W ] && { echo "exists"; exit 1; }
mkdir -p $W/{data/nasdaq/itch,data/flow/real,bin,logs,neural,runs/snap,runs/place}
cp -rL $R/python $W/python; find $W/python -name __pycache__ -prune -exec rm -r {} +
mkdir -p $W/scripts; cp -r $R/scripts/rank $W/scripts/rank; cp -r $R/scripts/paper $W/scripts/paper
find $W/scripts -name __pycache__ -prune -exec rm -r {} +
cp /wd/users/s24124/mscl_v2_fix/bin/flow-sim-ja $W/bin/flow-sim; cp $S/bin/{itch-ingest,flow-extract} $W/bin/
ln -s $(readlink -f $R/.venv) $W/.venv
cp $S/days.txt $W/days.txt
for s in $FRESH; do echo "$s A"; echo "$s C"; done > $W/units.txt
(cd $W && find python scripts -name '*.py' -o -name '*.sh' -o -name '*.so' | sort | xargs sha256sum; sha256sum bin/* days.txt) > $W/CODE.sha256
echo "tree $W ready, $(wc -l < $W/CODE.sha256) hashed files"
