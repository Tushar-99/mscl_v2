"""Does real order flow remember past prices? f_c(y) = observed / expected arrivals of child type c by the displacement
of the mid from its exponential average (time scale tau), expected = fitted state-dependent + excited intensity.
Held-out: f from the training days, gain Σ N log f − Σ (f − 1) Λ on the left-out day. Bid/ask and buy/sell pooled by symmetry."""
import sys,json,numpy as np
sys.path.insert(0,'python')
from concurrent.futures import ProcessPoolExecutor
from numba import njit
from mscl_v2.calib import hawkes as H, m1
from mscl_v2.bench.tables import load_unit
from mscl_v2.exp.common import real_stem, DATA
from mscl_v2.exp.m1_screen import days_with_tables, params_path, bins_path
TAUS=np.array([30.,600.]); Q=[.25,.5,.75,.9,.97,.995]
@njit(cache=True)
def disp(ts,mid,taus):
    n=len(ts);k=len(taus);A=np.full(k,mid[0]);X=np.zeros((k,n));last=mid[0]
    for i in range(n):
        if i>0:
            dt=(ts[i]-ts[i-1])*1e-9; m=mid[i] if mid[i]==mid[i] else last
            for j in range(k): A[j]+=(m-A[j])*(1-np.exp(-dt/taus[j]))
            last=m
        for j in range(k): X[j,i]=last-A[j]
    return X
@njit(cache=True)
def tab(ts,ptype,ctype,cell,sbin,base,alpha,om,bins,nb):
    nc=base.shape[0];np_=alpha.shape[1];nm=len(om);K=bins.shape[0]
    N=np.zeros((K,nc,nb));L=np.zeros((K,nc,nb));R=np.zeros((np_,nm))
    for i in range(len(ts)):
        if i>0:
            dt=(ts[i]-ts[i-1])*1e-9
            p=ptype[i-1]
            if p>=0:
                for m in range(nm): R[p,m]+=1
            if dt>0:
                for c in range(nc):
                    x=base[c,cell[i],sbin[i]]*dt
                    for m in range(nm):
                        g=1-np.exp(-om[m]*dt)
                        for q in range(np_): x+=alpha[c,q,m]*R[q,m]*g
                    for k in range(K): L[k,c,bins[k,i]]+=x
                for m in range(nm):
                    e=np.exp(-om[m]*dt)
                    for q in range(np_): R[q,m]*=e
        c=ctype[i]
        if c>=0:
            for k in range(K): N[k,c,bins[k,i]]+=1
    return N,L
def day(a):
    s,e,d,edges=a
    B=json.loads(bins_path(s,e).read_text())['bins']; u=load_unit(real_stem(s,d),parts=('flow',)); f=u.flow
    ev=H.events(u,B); mid=(f['bid']+f['ask'])/200.; ok=np.isfinite(mid); mid[0]=mid[ok][0] if not ok[0] else mid[0]
    X=disp(ev['ts'],mid,TAUS)
    if edges is None: return d,[np.quantile(np.abs(x[::7]),Q) for x in X]
    nq=len(Q); bn=np.stack([np.where(X[k]>=0,nq+1+np.searchsorted(edges[k],X[k]),nq-np.searchsorted(edges[k],-X[k])) for k in range(2)]).astype(np.int64)
    nb=2*nq+2; jb=(bn[0]*nb+bn[1])[None]
    P=json.loads(params_path('m3qdr',s,d).read_text())
    mu=np.array([P['add_rate'][0],P['add_rate'][1],P['mkt_rate'][0],P['mkt_rate'][1]]); se=np.array([P['season']['add'][0],P['season']['add'][1],P['season']['mkt'][0],P['season']['mkt'][1]])
    N,L=tab(ev['ts'],ev['ptype'].astype(np.int64),ev['ctype'].astype(np.int64),ev['cell'].astype(np.int64),ev['sbin'].astype(np.int64),mu[:,:,None]*se[:,None,:],np.asarray(P['hawkes']['alpha']),H.DECAYS,jb,nb*nb)
    g=lambda Z:(Z[0,2]+Z[0,3][::-1]).reshape(nb,nb)
    return d,g(N),g(L)
def fit(N,L,k=200.,sweeps=200):
    L=L*N.sum()/L.sum(); f=[np.ones(len(N)),np.ones(len(N))]
    for _ in range(sweeps):
        o=[x.copy() for x in f]
        f[0]=(N.sum(1)+k)/((L*f[1][None]).sum(1)+k); f[1]=(N.sum(0)+k)/((L*f[0][:,None]).sum(0)+k)
        f[1]*=L.sum()/(L*f[0][:,None]*f[1][None]).sum()
        if max(abs(a-b).max() for a,b in zip(o,f))<1e-9: break
    return f
def gain(N,L,f):
    L=L*N.sum()/L.sum(); F=f[0][:,None]*f[1][None]; F=F*L.sum()/(F*L).sum(); return float((N*np.log(F)).sum())
if __name__=='__main__':
    src,dst=sys.argv[1:3]; U=[u.split('/') for u in sys.argv[3].split(',')]; out={}
    for s,e in U:
        ds=days_with_tables(s,e)
        with ProcessPoolExecutor(4) as ex:
            E=dict(ex.map(day,[(s,e,d,None) for d in ds])); G=[]; A=[]
            for d in ds:   # edges from all days' |x| quantiles of the stock-era (scale only)
                pass
            edges=[np.maximum.accumulate(np.mean([E[d][k] for d in ds],0)+1e-6*np.arange(1,len(Q)+1)) for k in range(2)]
            D={r[0]:r[1:] for r in ex.map(day,[(s,e,d,edges) for d in ds])}
        for d in ds:
            N=sum(D[x][0] for x in ds if x!=d); L=sum(D[x][1] for x in ds if x!=d); f=fit(N,L); N1,L1=D[d]
            one=np.ones(len(N)); r0=(N.sum(1)+200)/(L.sum(1)*N.sum()/L.sum()+200); r1=(N.sum(0)+200)/(L.sum(0)*N.sum()/L.sum()+200)
            G.append([gain(N1,L1,[r0,one]),gain(N1,L1,[one,r1]),gain(N1,L1,f),N1.sum()]); A.append([f[0][0]/f[0][-1],f[1][0]/f[1][-1],f[1][1]/f[1][-2]])
            P=json.loads(params_path(src,s,d).read_text()); P['anchor']={'tau':TAUS.tolist(),'edges':[x.tolist() for x in edges],'mult':[x.tolist() for x in f]}
            P['provenance'][dst]={'from':src,'anchor':'anchor2.py, training days '+','.join(x for x in ds if x!=d)}
            o=params_path(dst,s,d); o.parent.mkdir(parents=True,exist_ok=True); o.write_text(json.dumps(P))
        G=np.array(G); n=G[:,3].sum(); out[f'{s}/{e}']={'gain':G.tolist(),'against_over_with':np.array(A).tolist()}
        print(f'{s:5s} {e} gain/1000 market orders: 30s {1e3*G[:,0].sum()/n:+.2f} 600s {1e3*G[:,1].sum()/n:+.2f} both {1e3*G[:,2].sum()/n:+.2f} days+ {(G[:,2]>0).sum()}/{len(ds)}; against/with ratio far bins 30s {np.mean(A,0)[0]:.2f}, 600s {np.mean(A,0)[1]:.2f} {np.mean(A,0)[2]:.2f}',flush=True)
    json.dump(out,open('logs/anchor2_'+U[0][0]+U[0][1]+'.json','w'))
