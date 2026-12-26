import json, glob, os, collections, statistics as st
from scipy.stats import spearmanr
T=["cross","join_10","join_30","join_120","static_30","static_120","behind_30","behind_120","improve_30","imb_30"]
# per stock: per tactic list of per-day means, by seed
acc=collections.defaultdict(lambda: collections.defaultdict(list))
for f in sorted(glob.glob("runs/rank2/hyb/dev_out/*.json")):
    b=os.path.basename(f); sym=b.split("_")[0]
    h1=json.load(open(f))["rows"]; h2=json.load(open("runs/rank2/hyb2/dev_out/"+b))["rows"]
    P=json.load(open("/var/tmp/s24124/rank2/fresh_work/primary/"+b))["rows"]
    es={r["e"] for r in h1}
    for R,name in ((P,None),(h1,"hyb1"),(h2,"hyb2")):
        day=collections.defaultdict(list)
        for r in R:
            if r["e"] not in es: continue
            a=name or r["arm"]
            if a=="real": 
                for s in (1,2,0): day[(a,s,r["tac"])].append(r["is"])
            else:
                day[(a,r["seed"],r["tac"])].append(r["is"]); day[(a,0,r["tac"])].append(r["is"])
        for (a,s,t),v in day.items(): acc[(sym,a,s)][t].append(st.mean(v))
syms=sorted({k[0] for k in acc})
def vec(sym,a,s): return [st.mean(acc[(sym,a,s)][t]) for t in T]
print("%-6s %13s %15s %16s"%("arm","seed vs seed","1 seed vs real","2 seeds vs real"))
for a in ["ours","hyb1","hyb2","tfx","hqr","qr"]:
    ss=[];one=[];two=[]
    for sym in syms:
        r=vec(sym,"real",0)
        ss.append(spearmanr(vec(sym,a,1),vec(sym,a,2))[0])
        one.append((spearmanr(vec(sym,a,1),r)[0]+spearmanr(vec(sym,a,2),r)[0])/2)
        two.append(spearmanr(vec(sym,a,0),r)[0])
    print("%-6s %13.3f %15.3f %16.3f"%(a,st.mean(ss),st.mean(one),st.mean(two)))
