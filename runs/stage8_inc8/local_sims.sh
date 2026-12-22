#!/bin/bash
# Stage 8 increment 8, local closed-loop check: background alone on the held-out day 30 Dec 2019 (INTC, AMD), the
# leave-one-day-out parameters of each variant, 09:45-15:45, seeds given. Outputs flow tables to $O.
# Usage: local_sims.sh VARIANT[,VARIANT] SEEDS(e.g. 1,2,3,4) [SYMS]
set -eu
cd "$(dirname "$0")/../.."
O=${O:-/var/tmp/s24124/store/stage8_inc8/sims}
mkdir -p $O
for V in ${1//,/ }; do for S in ${3:-INTC AMD}; do for s in ${2//,/ }; do
  [ -f $O/${V}_${S}_s$s.flow.json ] || echo "$V $S $s"
done; done; done | xargs -P ${P:-12} -L 1 bash -c 'target/release/flow-sim data/nasdaq/itch/2019-12-30 $1 --model m3 \
  --params data/flow/params/$0/$1/loo_2019-12-30.json --from 09:45 --to 15:45 --seed $2 --out '$O'/$0_$1_s$2 > /dev/null && echo "done $0 $1 $2"'
