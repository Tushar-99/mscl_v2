"""The 13 closed-loop moments (`abm_calib.moments`) of the real day and the background simulations, as z = (sim −
real) / sd, sd the real across-day sd over the era's 16 days (computed on n65, `real_sd_eraA.json`); J = mean of z² as in
`heldout_J.py`. Background only, in sample.
Usage: m6_moments.py SYM[,SYM] RUN[,RUN]."""
import json
import sys
import warnings

import numpy as np

from mscl_v2.exp import abm_calib as A

warnings.filterwarnings("ignore")
W = "/var/tmp/s24124/store/lone"
short = ["addB", "addA", "canB", "canA", "mktB", "mktS", "L1b", "L1a", "sprd", "C1", "C10", "midch", "rv"]
for S in sys.argv[1].split(","):
    sd = np.array(json.load(open("runs/stage7_inc9/real_sd_eraA.json"))[S])
    real = A.moments(f"{W}/real/{S}")
    print(f"{S:<12}  " + " ".join(f"{s:>6}" for s in short) + "      J")
    for r in sys.argv[2].split(","):
        z = (A.moments(f"{W}/{r}_{S}") - real) / sd
        print(f"  {r:>10}  " + " ".join(f"{x:6.2f}" for x in z) + f"  {np.mean(z * z):5.2f}")
