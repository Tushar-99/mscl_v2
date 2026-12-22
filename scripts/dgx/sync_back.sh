#!/bin/bash
# Copy the DGX OOT moments (oot_* arms only) into the n65 tree; never overwrite a file that exists there.
M=/home/s24124/mscl_v2_dgx
while true; do
  rsync -a --ignore-existing $M/data/flow/stats/confirm/mom/ --include='oot_*/***' --exclude='*' \
    n65:/wd/users/s24124/mscl_v2_conf/data/flow/stats/confirm/mom/ 2>&1 | tail -2
  if ! squeue -u s24124 -n mscl2-ootdgx -h | grep -q .; then
    rsync -a --ignore-existing $M/data/flow/stats/confirm/mom/ --include='oot_*/***' --exclude='*' \
      n65:/wd/users/s24124/mscl_v2_conf/data/flow/stats/confirm/mom/ && echo "final sync $(date)"; break
  fi
  sleep 60
done
