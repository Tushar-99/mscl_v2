#!/bin/bash
# Tree of the third test (n65), made at the freeze: the second test's frozen tree (mscl_v2_fresh: code, binaries,
# day list) with these scripts added and its own empty data directory. Run from anywhere.
set -eu; . /wd/users/s24124/mscl_v2_rank2/scripts/rank/fresh3/syms.sh
R=/wd/users/s24124/mscl_v2_fresh; Q=/wd/users/s24124/mscl_v2_rank2
[ -e $W ] && { echo "exists"; exit 1; }
mkdir -p $W/{data/nasdaq/itch,data/flow/real,bin,logs,neural,runs/snap,runs/place}
cp -rL $R/python $W/python; find $W/python -name __pycache__ -prune -exec rm -r {} +
mkdir -p $W/scripts; cp -r $R/scripts/rank $W/scripts/rank; cp -r $R/scripts/paper $W/scripts/paper
cp -r $Q/scripts/rank/fresh3 $W/scripts/rank/fresh3
find $W/scripts -name __pycache__ -prune -exec rm -r {} +
cp $R/bin/{flow-sim,itch-ingest,flow-extract} $W/bin/
ln -s $(readlink -f $R/.venv) $W/.venv
cp $R/days.txt $W/days.txt
for s in $FRESH; do echo "$s A"; echo "$s C"; done > $W/units.txt
(cd $W && find python scripts -name '*.py' -o -name '*.sh' -o -name '*.so' | sort | xargs sha256sum; sha256sum bin/* days.txt) > $W/CODE.sha256
echo "tree $W ready, $(wc -l < $W/CODE.sha256) hashed files"
