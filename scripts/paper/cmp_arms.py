import sys,numpy as np
sys.path.insert(0,'python')
from mscl_v2.exp import confirm as C
from mscl_v2.exp.m1_screen import days_with_tables
from mscl_v2.exp.common import OOI
arms=sys.argv[1].split(',')
R={a:[] for a in arms}
for s,e in C.stock_eras(OOI):
    ds=days_with_tables(s,e); real={d:C.real_mom(s,d) for d in ds}
    X=np.array(list(real.values())); sd=X.std(axis=0,ddof=1)
    row=[]
    for a in arms:
        J,z=C._J({d:C._load_mom(a,s,d) for d in ds},real,sd); R[a].append(J if J is not None else np.nan)
        row.append('   --' if J is None else f'{J:9.2f} (spread z {z[8]:+8.1f})')
    print(f'{s:6}{e} real spread {X[:,8].mean():6.1f} |',' | '.join(row))
b=np.array(R[arms[0]])
for a in arms:
    x=np.array(R[a]); ok=np.isfinite(x)&np.isfinite(b)
    print(a,'n',ok.sum(),'median J',round(float(np.median(x[ok])),2),'max',round(float(x[ok].max()),1),'J>100:',int((x[ok]>100).sum()),'lower than',arms[0],int((x[ok]<b[ok]-1e-12).sum()),'higher',int((x[ok]>b[ok]+1e-12).sum()))
