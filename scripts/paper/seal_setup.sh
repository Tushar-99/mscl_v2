#!/bin/bash
# Separate tree for the sealed study: the frozen code and binary, its own (empty) data directory, the 24 sealed stocks.
set -eu
R=/wd/users/s24124/mscl_v2_run; T=/wd/users/s24124/mscl_v2_seal
[ -e $T ] && { echo "exists"; exit 1; }
mkdir -p $T/{data/nasdaq/itch,data/flow/real,bin,logs,baselines/abides}
cp -rL $R/python $T/python; find $T/python -name __pycache__ -prune -exec rm -r {} +; cp $R/bin/flow-sim-a $T/bin/flow-sim; cp $R/bin/exp5_final $T/bin/; cp $R/{seal_run,seal_extract,seal_base,abs,dist,fr,fills}.sh $T/; cp /wd/users/s24124/mscl_v2/bin/{itch-ingest,flow-extract} $T/bin/
ln -s $(readlink -f $R/.venv) $T/.venv; cp $R/{foldfit,wide_law,arm_sims,abides_v2,neural,paper_tables,dist_sims,flow_response,fill_tasks,fill_an,abides_test}.py $T/
sed -i '/^OOI = \[/,/\]/c\OOI = ["CSX", "EBAY", "EXC", "MDLZ", "GILD", "MNST", "FAST", "XEL", "AMAT", "ADI", "TXN", "AMGN", "PAYX", "ROST", "MAR", "MCHP",\n       "IDXX", "ISRG", "REGN", "VRTX", "INTU", "LRCX", "KLAC", "ORLY"]' $T/python/mscl_v2/exp/common.py
cp /wd/users/s24124/mscl_v2/scripts/cluster/itch_days.txt $T/days.txt
grep -v 2025-11-28 $T/days.txt > $T/d && mv $T/d $T/days.txt
find $T -name '*.py' -path '*mscl_v2*' -o -name '*.py' -maxdepth 1 | sort | xargs sha256sum > $T/CODE.sha256; sha256sum $T/bin/* $T/*.sh >> $T/CODE.sha256
