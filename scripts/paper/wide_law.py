"""Wide-spread placement law (EV-28): estimation on training days, held-out likelihood of the nested laws.
At a spread s > CAP = 50 ticks an ADD is inside (δ<0) with odds (s/CAP)^β times the base odds; an inside offset of the base
law is kept in ticks (prob. 1−w) or stretched by s/CAP (prob. w). Adds behind the best keep the base law. Observed adds obey
δ ≤ 200 − s (population window of the tables), which the likelihood conditions on."""
import sys,json,numpy as np
sys.path.insert(0,'python')
from concurrent.futures import ProcessPoolExecutor
from scipy.optimize import minimize_scalar
from mscl_v2.calib import m1
from mscl_v2.bench.tables import load_unit
from mscl_v2.exp.common import real_stem
from mscl_v2.exp.m1_screen import days_with_tables, params_path
from mscl_v2.exp import confirm as C
CAP=m1.S_CAP; LO=m1.OFF_LO; MD=m1.MAX_DIST; KW=100.0; EPS=1e-4
def day(a):
    s,d=a; u=load_unit(real_stem(s,d),parts=('flow',),flow_cols=['off','bid','ask','pop','repl','kind','side','ts'])
    f=u.flow; off=f['off']; sp=(f['ask']-f['bid'])/100.
    k=(f['kind']==1)&~f['repl'].astype(bool)&f['pop'].astype(bool)&np.isfinite(off)&np.isfinite(sp)&(off<=m1.OFF_HI)&(sp>=1)
    side=np.where(f['side'][k]>0,0,1); off=off[k].astype(int); sp=sp[k].astype(int)
    nar=np.zeros((2,CAP,m1.OFF_HI-LO+1)); w=(sp<=CAP)&(off>=LO)
    np.add.at(nar,(side[w],sp[w]-1,off[w]-LO),1)
    out=[]
    for j in (0,1):
        w=(sp>CAP)&(side==j); x,c=np.unique(np.stack([off[w],sp[w]]),axis=1,return_counts=True); out.append((x[0],x[1],c.astype(float)))
    return d,nar,out
def cat(L):
    o=np.concatenate([x[0] for x in L]);s=np.concatenate([x[1] for x in L]);c=np.concatenate([x[2] for x in L])
    if not len(o): return o,s,c
    x,i=np.unique(np.stack([o,s]),axis=1,return_inverse=True); return x[0],x[1],np.bincount(i.ravel(),weights=c)
def pre(o,s):
    """base inside offset u whose stretched value covers o, and the number of offsets it covers"""
    u=np.clip(np.floor(-o*CAP/s+.5),1,CAP-1).astype(int)
    a=np.where(u==1,1,np.ceil((u-.5)*s/CAP)); b=np.where(u==CAP-1,s-1,np.ceil((u+.5)*s/CAP)-1)
    return u,np.maximum(b-a+1,1)
def inside(p,o,s,w):
    """density of inside offset o<0 given inside, base law p normalised over δ<0"""
    q=p[:-LO]/max(p[:-LO].sum(),1e-300); u,n=pre(o,s)
    ab=np.where(o>=LO,q[np.maximum(o,LO)-LO],0.0); st=q[-u-LO]/n
    return (1-w)*ab,w*st
def fit(nar,W,d1,w_fix=None,b_fix=None):
    K=d1-LO+1; lo=np.array([max(0,(1-s)-LO) for s in range(1,CAP+1)])
    o,s,c=W; i=(o<0); w=.5 if w_fix is None else w_fix; p=None; base=nar[:,:K].copy()
    g=(o>=0)&(o<=d1); np.add.at(base[CAP-1],o[g]-LO,c[g])
    for it in range(30):
        cnt=base.copy()
        if i.any():
            if p is None: r=np.full(i.sum(),w)
            else:
                a,b=inside(p,o[i],s[i],w); r=b/np.maximum(a+b,1e-300)
            r=np.where(o[i]<LO,1.0,r); u,_=pre(o[i],s[i])
            np.add.at(cnt[CAP-1],np.maximum(o[i],LO)-LO,c[i]*(1-r)); np.add.at(cnt[CAP-1],-u-LO,c[i]*r)
            if w_fix is None and p is not None: wn=((c[i]*r).sum()+KW*.5)/(c[i].sum()+KW)
            else: wn=w
        else: wn=w
        pn=np.asarray(m1.truncated_categorical(cnt,lo,tol=1e-10))
        done=p is not None and abs(wn-w)<1e-5 and np.abs(pn-p).max()<1e-7; p,w=pn,wn
        if done: break
    beta=0.0
    if b_fix is None and len(o):
        beta=float(minimize_scalar(lambda b:-ll_side(p,w,b,o,s,c,d1,mass_only=True)+b*b/2,bounds=(-3,6),method='bounded').x)
    elif b_fix is not None: beta=b_fix
    return p,float(w),beta
def ll_side(p,w,b,o,s,c,d1,mass_only=False):
    I=p[:-LO].sum(); cum=np.cumsum(p[-LO:]); hi=np.minimum(d1,MD-s); O=np.where(hi>=0,cum[np.clip(hi,0,d1)],0.0)
    gI=I*(s/CAP)**b; Z=gI+O; inn=o<0; ok=(o<=d1)
    f=np.empty(len(o)); 
    if mass_only: return float((c*ok*np.log(np.where(inn,gI,np.maximum(O,1e-300))/Z)).sum())
    a,bb=inside(p,np.minimum(o,-1),s,w)
    f=np.where(inn,(a+bb)*gI/Z,np.where(ok,p[np.clip(o,0,d1)-LO],0)/Z)
    f=(1-EPS)*f+EPS/(s-1+np.minimum(d1,MD-s).clip(0)+1)   # the same small uniform floor for every law
    return float((c*ok*np.log(f)).sum())
if __name__=='__main__':
    sel=sys.argv[1].split(',') if len(sys.argv)>1 else C.OOI
    res={}
    for s in sel:
        for _,e in C.stock_eras([s]):
            ds=days_with_tables(s,e)
            with ProcessPoolExecutor(4) as ex: D={r[0]:r[1:] for r in ex.map(day,[(s,d) for d in ds])}
            tot=np.zeros(4); n=0; bet=0; nd=0; ws=[];bs=[]
            for d in ds:
                tr=[x for x in ds if x!=d]; P=json.loads(params_path('m3qdrkt',s,d).read_text()); d1=len(P['off_probs'][0])+LO-1
                v=np.zeros(4); F=[]; m=0
                for k in (0,1):
                    nar=sum(D[x][0][k] for x in tr); W=cat([D[x][1][k] for x in tr]); H=D[d][1][k]
                    f=fit(nar,W,d1); F.append(f)
                    if H[2].sum()>=25:
                        A=fit(nar,W,d1,0.0,0.0); B=fit(nar,W,d1,1.0,0.0); M=fit(nar,W,d1,None,0.0)
                        v+=[ll_side(*x,*H,d1) for x in (A,B,M,f)]; m+=H[2][H[0]<=d1].sum()
                if m: tot+=v; n+=m; nd+=1; bet+=v[3]>v[0]
                ws.append([f[1] for f in F]); bs.append([f[2] for f in F])
                P['off_probs']=[(f[0]/f[0].sum()).tolist() for f in F]; P['pop_slide']=True; P['wide']={'stretch':[f[1] for f in F],'beta':[f[2] for f in F]}
                P['provenance']['m3qdrktv']={'from':'m3qdrkt','pop_slide':True,'wide':'wide_law.py, training days '+','.join(tr)}
                o=params_path('m3qdrktv',s,d); o.parent.mkdir(parents=True,exist_ok=True); o.write_text(json.dumps(P))
            x=(tot-tot[0])/max(n,1); res[f'{s}/{e}']={'n':float(n),'ll_per_add_vs_fixed':x.tolist(),'days_better':int(bet),'days':nd,'w':ws,'beta':bs}
            print(f'{s:5s} {e} held-out adds {int(n):8d}; vs fixed: stretch {x[1]:+.4f} mixture {x[2]:+.4f} mixture+inside odds {x[3]:+.4f}; days better {bet}/{nd}; w {np.mean(ws):.2f} beta {np.mean(bs):+.2f}',flush=True)
    json.dump(res,open(f'logs/wide_law_{sel[0]}_{len(sel)}.json','w'))
