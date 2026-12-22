#!/bin/bash
# Separate tree for the live twin's sealed test (run only after the protocol is frozen, reports/live_twin_protocol.md).
# Data and fitted models of the paper's sealed study are linked and only read; the sealed study's tree is not changed.
# The twin's own code, binaries, response matrix, scenario library and the persistence weights' development headroom are
# copied from the development tree at the freeze; CODE.sha256 records them.
set -eu
R=/wd/users/s24124/mscl_v2_run; S=/wd/users/s24124/mscl_v2_seal; T=/wd/users/s24124/mscl_v2_twintest
[ -e $T ] && { echo "exists"; exit 1; }
mkdir -p $T/{data/nasdaq,data/flow/params,bin,logs,twin/asm}
ln -s $S/data/nasdaq/itch $T/data/nasdaq/itch
ln -s $S/data/flow/real $T/data/flow/real
ln -s $S/data/flow/params/m3qdrktv $T/data/flow/params/m3qdrktv
cp -rL $R/python $T/python; find $T/python -name __pycache__ -prune -exec rm -r {} +
cp $R/bin/flow-sim-a $R/bin/exp5_final $T/bin/
cp $R/twin/{headroom,forecast,score,assim,fill_blocks,fill_cmp,mm,execute,tasks,scenarios}.py $R/twin/fillblk.sh $T/twin/
cp $R/twin/asm/jacobian.json $T/twin/asm/jacobian.json            # the selected (first) design's response matrix
cp $R/twin/scenario_library.json $T/twin/scenario_library.json    # frozen thresholds and shifts
cp $R/twin/headroom_dev.json $T/twin/headroom_dev_frozen.json     # development weights of the persistence forecast only
ln -s "$(readlink -f $R/.venv)" $T/.venv
sed -i "s#/wd/users/s24124/mscl_v2_run#$T#g" $T/twin/fillblk.sh
(cd $T && find python twin bin -type f -exec sha256sum {} + | sort -k2 > CODE.sha256)
echo "tree ready: $T"
