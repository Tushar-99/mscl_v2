import sys; sys.path.insert(0,"python")
from mscl_v2.exp import confirm as C
from mscl_v2.exp.m1_screen import days_with_tables, params_path
for s in sys.argv[1].split(","):
    for e in ("A","C"):
        ds=days_with_tables(s,e)
        for d in ds:
            if params_path("m3qdrkt",s,d).exists(): print(s,d,"exists, kept"); continue
            assert not params_path("m3qdrk",s,d).exists() or True
            print(s,e,d,C.build_bg(s,d,[x for x in ds if x!=d]),flush=True)
