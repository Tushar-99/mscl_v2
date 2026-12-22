"""Remove one mechanism at a time from the final order flow (m3qdrktv); every variant is estimated from the same training days."""
import json,sys
sys.path.insert(0,'python')
from mscl_v2.exp import confirm as C
from mscl_v2.exp.m1_screen import params_path, days_with_tables, m1_params_path, daystats_path, load_pickle, bins_path
from mscl_v2.calib import m1
sym,jobs=sys.argv[1],int(sys.argv[2]); T=[]
for s,e in C.stock_eras([sym]):
    days=days_with_tables(s,e); ds={x:load_pickle(daystats_path(s,x)) for x in days}; bins=json.loads(bins_path(s,e).read_text())['bins']
    for d in days:
        L=lambda m:json.loads(params_path(m,s,d).read_text())
        F=L('m3qdrktv'); V={}
        def mk(n,f):
            p=json.loads(json.dumps(F)); f(p); p['provenance'][n]={'from':'m3qdrktv'}; V[n]=p
        mk('m3abmkt',lambda p:p.pop('mkt_take',None))
        if F.get('refill'): mk('m3abrefill',lambda p:(p.pop('refill',None),p.pop('refill_cancel',None)))
        mk('m3abprior',lambda p:p.update(cancel=L('m3qdr')['cancel']))
        def oneage(p):
            c=json.loads(m1_params_path(s,d).read_text())['cancel']; b=p['cancel']['best']; a=p['cancel']['away']
            c['best']={'planned':c['planned'],'mult':[[1.0]*len(x) for x in b['mult']]}; c['away']=[[1.0]*len(x) for x in a]; p['cancel']=c
        mk('m3abqueue',oneage)
        q=params_path('m2qdr',s,d)
        if not q.exists():
            q.parent.mkdir(parents=True,exist_ok=True); m1.save(m1.fit([ds[x] for x in days if x!=d],bins,model='m2qdr',provenance={'left_out':d,'era':e,'symbol':s}),q)
        b=L('m2qdr'); g=L('m3qdr'); assert b['mkt']==g['mkt'] if 'mkt' in b else True
        if b['cancel']!=g['cancel']: print('warn: cancel law of the refit differs',s,d,flush=True)
        def noexc(p):
            p['hawkes']['alpha']=[[[0.0]*len(y) for y in x] for x in p['hawkes']['alpha']]; p['add_rate']=b['add_rate']; p['mkt_rate']=b['mkt_rate']
            for k in ('add','mkt'): p['season'][k]=b['season'][k]
        mk('m3abexc',noexc)
        for n,p in V.items():
            o=params_path(n,s,d); o.parent.mkdir(parents=True,exist_ok=True); o.write_text(json.dumps(p))
            T+=[(n,n,'m3qdr',s,d,k,None,1.5,None) for k in (1,2)]
import os
if not os.environ.get('PREP'): C.run_tasks(T,jobs)
