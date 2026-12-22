"""fill_tasks.py SYM,SYM... MODEL,MODEL -> task lines, largest first"""
import sys; sys.path.insert(0, 'python')
from mscl_v2.exp import confirm as C
from mscl_v2.exp.common import DATA
from mscl_v2.exp.m1_screen import days_with_tables
L = []
for s, e in C.stock_eras(sys.argv[1].split(',')):
    for d in days_with_tables(s, e):
        if d == '2025-11-28': continue
        mb = (DATA / 'nasdaq/itch' / d / f'{s}.arrow').stat().st_size / 1e6; n = int(min(8, max(1, -(-mb // 48))))
        L += [(mb / n, f'{m} {s} {d} {i} {n}') for m in sys.argv[2].split(',') for i in range(n)]
print('\n'.join(x[1] for x in sorted(L, key=lambda x: -x[0])))
