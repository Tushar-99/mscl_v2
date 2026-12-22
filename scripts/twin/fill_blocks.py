"""Fill test of the assimilating twin (live intraday twin, step 5).

    fill_blocks.py prep ASM_DIR UNITS_FILE TASKS_OUT [ARM]     ARM asm (first design, default) or asm2 (second)

For four half hours of every development fill day (from 10:45, 12:15, 13:45 and 15:15), the paper's fill tool places
the same 300 hypothetical passive orders (its own deterministic draw for the stock, day and window) into two simulated
books: the paper model (arm static) and the assimilating twin with the knobs it had at the start of that half hour
(arm asm; `live.knobs`, set from its own errors on the earlier half hours of the day). The clock changes cancellation
timing for the whole run, so each half hour has its own parameter file and its own run. Writes the asm parameter
files to data/flow/params/m3{ARM}_k{K}/SYM/loo_DAY.json and one task per line: ARM SYM DAY K FROM TO PARAMS."""
import json, sys
from pathlib import Path
import numpy as np
sys.path.insert(0, 'python')
from mscl_v2.exp.m1_screen import params_path  # noqa: E402
from mscl_v2.twin import live as T  # noqa: E402
from mscl_v2.twin.winstats import NS, hm  # noqa: E402

MODEL = 'm3qdrktv'; L = 30 * 60 * NS; BLOCKS = (2, 5, 8, 11)


def fmt(t):
    s = t // NS; return f'{s // 3600:02d}:{s % 3600 // 60:02d}'


def prep(asm_dir, units_file, tasks_out, arm='asm'):
    """parameter files of the assimilating twin: the knobs theta_k it had at the start of each test half hour (set from
    its own errors on the half hours before, `scripts/twin/assim.py run`)"""
    lines, miss = [], []
    for u in Path(units_file).read_text().strip().split(','):
        sym, era, day = u.split('/'); f = Path(asm_dir) / f'{sym}_{day}.json'
        if not f.exists():
            miss.append(u); continue
        W = json.loads(f.read_text())['windows']
        for k in BLOCKS:
            t = hm('09:45') + k * L; th = W[str(k)]['theta']
            p = T.knobs(T.base_params(MODEL, sym, day), th, t, t + L)
            o = Path('data/flow/params') / f'm3{arm}_k{k}' / sym / f'loo_{day}.json'; o.parent.mkdir(parents=True, exist_ok=True)
            o.write_text(json.dumps(p))
            to = min(t + L, hm('15:38'))
            lines += [f'static {sym} {day} {k} {fmt(t)} {fmt(to)} {params_path(MODEL, sym, day)}', f'{arm} {sym} {day} {k} {fmt(t)} {fmt(to)} {o}']
    Path(tasks_out).write_text('\n'.join(lines) + '\n')
    print('tasks', len(lines), 'stock-days missing', len(miss), miss[:5])


if __name__ == '__main__':
    prep(*sys.argv[2:])
