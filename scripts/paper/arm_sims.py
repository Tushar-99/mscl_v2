import json,sys
sys.path.insert(0,'python')
from mscl_v2.exp import confirm as C
from mscl_v2.exp.m1_screen import params_path, days_with_tables
sym,jobs,arms,seeds=sys.argv[1],int(sys.argv[2]),sys.argv[3].split(','),[int(x) for x in sys.argv[4].split(',')]; T=[]
for s,e in C.stock_eras([sym]):
    for d in days_with_tables(s,e):
        o=params_path('m3qdrktu',s,d)
        if 'm3qdrktu' in arms:
            p=json.loads(params_path('m3qdrktv',s,d).read_text()); p['wide']['beta']=[0.0,0.0]; p['provenance']['m3qdrktu']={'from':'m3qdrktv','beta':0}
            o.parent.mkdir(parents=True,exist_ok=True); o.write_text(json.dumps(p))
        T+=[(a,a,'m3qdr',s,d,k,None,1.5,None) for a in arms for k in seeds]
C.run_tasks(T,jobs)
