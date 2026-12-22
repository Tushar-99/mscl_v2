"""Task lines for the strategy runs (mm.py, execute.py) at the test half hours of the fill days.

    tasks.py ASM_DIR UNITS_FILE ARMS OUT [LIBRARY.json] [FORMAT]

ARMS: comma list of static (knobs 0), asm (the knobs the assimilating twin had at the start of the half hour, i.e.
set from the half hour before) and scn:<class> (asm + the frozen shift of that class from the scenario library).
FORMAT mm (ARM SYM DAY K THETA) or ex (ARM SYM ERA DAY K THETA, default). Test half hours: k = 2, 5, 8, 11 (10:45,
12:15, 13:45, 15:15), the fill test's blocks. Scenario knobs are clipped to the assimilation's range [-2, 2]."""
import json, sys
from pathlib import Path
import numpy as np

KS = (2, 5, 8, 11)


def main(asm_dir, units_file, arms, out, library=None, fmt='ex'):
    lib = json.loads(Path(library).read_text())['shift'] if library else {}
    lines = []
    for u in Path(units_file).read_text().strip().split(','):
        s, e, d = u.split('/'); f = Path(asm_dir) / f'{s}_{d}.json'
        if not f.exists():
            print('no assimilation run for', u); continue
        W = json.loads(f.read_text())['windows']
        for k in KS:
            th = np.array(W[str(k)]['theta'], float)
            for arm in arms.split(','):
                if arm == 'static': t = np.zeros(4)
                elif arm.startswith('asm'): t = th
                elif arm.startswith('scn:'): t = np.clip(th + np.array(lib[arm[4:]], float), -2, 2)
                else: raise ValueError(arm)
                name = arm.replace('scn:', 'scn')
                tt = ','.join(f'{x:.4f}' for x in t)
                lines.append(f'{name} {s} {d} {k} {tt}' if fmt == 'mm' else f'{name} {s} {e} {d} {k} {tt}')
    Path(out).write_text('\n'.join(lines) + '\n'); print(len(lines), 'tasks ->', out)


if __name__ == '__main__':
    main(*sys.argv[1:])
