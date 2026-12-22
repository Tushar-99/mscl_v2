import sys; sys.path.insert(0,'python'); sys.path.insert(0,'.')
import numpy as np, neural as N
from numba import njit
from mscl_v2.bench.tables import load_unit
from mscl_v2.exp.common import real_stem
from mscl_v2.exp import confirm as C
@njit
def loop(rb,ra,purged,qty,head,tail,osz,nx,pv,free,nfree,best,t,act,dt,ty,px,size,ref,GB,GA,GQ,gi,cnt,sg,nsg,av,X,t1):
    off=np.zeros(1,np.int64);hi=np.zeros(1,np.int64)
    for i in range(len(dt)):
        # the real book before the event shows nothing better than its best quotes: clear stale volume there
        for sd,r in ((0,rb[i]-ref[0]),(1,ra[i]-ref[0])):
            if r<0 or r>=N.W: continue
            while (sd==0 and best[0,0]>r) or (sd==1 and best[0,1]<r):
                p=best[0,sd]
                while head[0,sd,p]>=0:
                    purged[0]+=osz[0,head[0,sd,p]]; purged[1]+=1; N.drop(qty[0],head[0],tail[0],osz[0],nx[0],pv[0],free[0],nfree[0:1],sd,p,head[0,sd,p])
                best[0,sd]=N.nxt(qty[0],p,sd)
        s=ty[i]&1; p=px[i]-ref[0]; off[0]=best[0,s]-p if s==0 else p-best[0,s]; hi[0]=off[0]+1
        N.step_all(qty,head,tail,osz,nx,pv,free,nfree,best,t,act,dt[i:i+1],ty[i:i+1],off,hi,size[i:i+1],ref,GB,GA,GQ,gi,cnt,sg,nsg,av,X,t1,False)
for s,d in [('AMD','2019-08-30'),('NVDA','2019-08-30'),('MSFT','2025-12-09')]:
  for binned in (False,):
    u=load_unit(real_stem(s,d),parts=('flow','grid')); f,g=u.flow,u.grid
    w=np.isin(f['kind'],(1,2,4))&(f['side']!=0); k=f['kind'][w]; side=(f['side'][w]<0).astype(int); ty={1:0,2:2,4:4}; typ=np.vectorize(ty.get)(k)+side
    sz=np.where(k==4,f['vis_qty'][w],f['qty'][w]).astype(np.int64)
    if binned:
        b=N.buck(N.SZ_E,sz); r=np.random.default_rng(0); 
        for c in range(3):
            for j in range(N.NSZ):
                q=np.flatnonzero((typ//2==c)&(b==j)); 
                if len(q): sz[q]=r.permutation(sz[q])
    dt=np.diff(f['ts'][w].astype(np.int64),prepend=N.T0); bk=N.Books(1); b0,a0=int(g['bid'][0])//100,int(g['ask'][0])//100; ref=np.array([(a0+b0)//2-N.W//2])
    arr=(bk.qty[0],bk.head[0],bk.tail[0],bk.osz[0],bk.nx[0],bk.pv[0],bk.free[0],bk.nfree[0:1])
    bk.best[0]=b0-ref[0],a0-ref[0]; N.opening(s,d,arr,ref[0],b0,a0)
    GB,GA,GQ=np.zeros((1,N.SG),np.int64),np.zeros((1,N.SG),np.int64),np.zeros((1,N.SG,2),np.int64); gi,cnt,sg,nsg=np.zeros(1,np.int64),np.zeros((1,6),np.int64),np.zeros((1,4000000),np.int8),np.zeros(1,np.int64)
    t,act,av,X=np.full(1,N.T0,np.int64),np.ones(1,bool),np.zeros((1,3)),np.zeros((1,N.NF),np.float32)
    pg=np.zeros(2,np.int64); rb=np.nan_to_num(f['bid'][w],nan=0).astype(np.int64)//100; ra=np.nan_to_num(f['ask'][w],nan=1e12).astype(np.int64)//100
    loop(rb,ra,pg,bk.qty,bk.head,bk.tail,bk.osz,bk.nx,bk.pv,bk.free,bk.nfree,bk.best,t,act,dt,typ,(f['price'][w]//100).astype(np.int64),sz,ref,GB,GA,GQ,gi,cnt,sg,nsg,av,X,N.T1)
    n=gi[0]; m=N.moments(GB[0,:n],GA[0,:n],GQ[0,:n],cnt[0],sg[0,:nsg[0]])
    print(s,d,'binned sizes' if binned else 'exact','applied',int(cnt.sum()),'/',len(dt),'stale orders cleared',int(pg[1]),'shares',int(pg[0]),'of',int(sz[typ<2].sum()),'\n  sim ',m.round(2).tolist(),'\n  real',C.real_mom(s,d).round(2).tolist(),flush=True)
