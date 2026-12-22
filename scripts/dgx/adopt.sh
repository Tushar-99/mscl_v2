#!/bin/bash
# adopt.sh SYM FOLD: use the DGX calibration of SYM era C fold FOLD on n65 (confirmation study, scheduling only).
# If the n65 task already COMPLETED, the DGX result is discarded (nothing is copied). Otherwise the n65 task is
# cancelled first, then the DGX outputs (calibration.json + evaluation statistics of the fold's test days) are copied
# in, and the n65 oot-sims job of SYM gets a dependency on its remaining n65 calibration task (or none).
set -eu
S=$1; F=$2
C=/home/s24124/mscl_v2_dgxcal; N=/wd/users/s24124/mscl_v2_conf
declare -A IDX=([AVGO]=3 [TSLA]=19); declare -A OOT=([AVGO]=183457 [TSLA]=183466)
i=${IDX[$S]}; A=$([ $F = 0 ] && echo 183237 || echo 183238); O=$([ $F = 0 ] && echo 183238 || echo 183237)
grep -q "cal $S C $F done" $C/logs/caldgx_*.log || { echo "DGX $S C $F not done"; exit 1; }
[ -f $C/data/flow/abm/${S}_C_${F}_labc_m3qdrkt_wide/calibration.json ] || { echo "no DGX calibration.json"; exit 1; }
n=$(ls $C/data/flow/stats/sim2_abm_labc_m3qdrkt_wide/$S/ $C/data/flow/stats/sim2_abm_m3qdr_m3qdrkt_wide/$S/ | grep -c pkl)
echo "DGX $S C $F: calibration.json + $n evaluation pickles"
st=$(ssh n65 "sacct -j ${A}_$i -n -X -o State%12 | head -1 | tr -d ' '")
if [ "$st" = COMPLETED ]; then echo "n65 ${A}_$i already COMPLETED: DGX result discarded"; exit 0; fi
so=$(ssh n65 "sacct -j ${O}_$i -n -X -o State%12 | head -1 | tr -d ' '")
case $so in COMPLETED|CANCELLED*) dep="";; *) dep="afterok:${O}_$i";; esac
# first hold the oot-sims job and drop its dependency on the task about to be cancelled (else it is never satisfied)
ssh n65 "scontrol hold ${OOT[$S]}; scontrol update JobId=${OOT[$S]} Dependency='$dep'" && echo "oot-sims ${OOT[$S]} held, dependency '${dep:-none}' (other fold $so)"
ssh n65 "scancel ${A}_$i" && echo "n65 ${A}_$i ($st) cancelled $(date)"
sleep 15
rsync -a $C/data/flow/abm/${S}_C_${F}_labc_m3qdrkt_wide/calibration.json n65:$N/data/flow/abm/${S}_C_${F}_labc_m3qdrkt_wide/
for tag in abm_labc_m3qdrkt_wide abm_m3qdr_m3qdrkt_wide; do
  rsync -a $C/data/flow/stats/sim2_$tag/$S/ n65:$N/data/flow/stats/sim2_$tag/$S/
done
echo "copied $(date)"
ssh n65 "scontrol release ${OOT[$S]}" && echo "oot-sims ${OOT[$S]} released"
