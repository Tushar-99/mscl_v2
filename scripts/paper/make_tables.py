"""LaTeX tables and number macros from paper/data/*.json (no number of the paper is typed by hand where a macro exists)."""
import json
from pathlib import Path
import numpy as np
D, O = Path('paper/data'), Path('paper/tables'); O.mkdir(exist_ok=True)
load = lambda n: json.loads((D / n).read_text()) if (D / n).exists() else None
dev, seal = load('dev_tables.json'), load('seal_tables.json'); M = {}
f2 = lambda x: '--' if x is None else (f'{x:.2f}' if x < 10 else f'{x:.1f}' if x < 1000 else (r'$%.0f\times10^{%d}$' % (x / 10 ** int(np.log10(x)), int(np.log10(x)))))
def pv(p): return '--' if p is None else (r'$<0.001$' if p < .001 else f'{p:.3f}')
def Js(T, a, stress=False): return [r['J'][a] for r in (T or {'rows': []})['rows'] if a in r['J'] and (r['sym'] == 'BKNG') == stress]
def t(T, k): return (T or {'tests': {}})['tests'].get(k) or {}
def rat(x): return f"{x['ratio']:.2f} [{x['ci'][0]:.2f}, {x['ci'][1]:.2f}]" if 'ratio' in x else '--'
def inv(x): return f"{1 / x['ratio']:.1f} [{1 / x['ci'][1]:.1f}, {1 / x['ci'][0]:.1f}]" if 'ratio' in x else '--'
def w(x): return f"{x['wins']}/{x['n']}" if 'wins' in x else '--'
def put(n, s): (O / f'{n}.tex').write_text(s + '\n')
NAME = {'m3qdrktv': r'\textbf{Ours}', 'm3qdrkt': 'Ours, before the spread repair', 'm1': 'Queue-reactive', 'm0': 'Poisson', 'm3qdrktv_hf': r'\textbf{Ours}', 'm1_hf': 'Queue-reactive', 'neural': 'Neural generator', 'abides': 'Agent-based, best of 128', 'abides_pub': 'Agent-based, as published'}
P = {}  # Holm over the five primary tests of the sealed study
if seal:
    K = ['m3qdrktv<m1', 'm3qdrktv<m0', 'm3qdrktv_hf<neural', 'm3qdrktv_hf<abides', 'later m3qdrktv_ot<m1_ot']; ps = sorted((t(seal, k).get('p', 1.0) if t(seal, k).get('n', 0) >= 6 else 1.0, k) for k in K); m = 0
    for i, (p, k) in enumerate(ps): m = max(m, min(1, (5 - i) * p)); P[k] = m
    print('Holm', P)
def block(T, ours, others, holm):
    L = [f"{NAME[ours]} & {f2(np.median(Js(T, ours)) if Js(T, ours) else None)} & {f2(max(Js(T, ours), default=None))} & {big(Js(T, ours))} & & & \\\\"]
    for a in others:
        x = t(T, f'{ours}<{a}'); J = Js(T, a); p = pv(P[f'{ours}<{a}']) if holm and f'{ours}<{a}' in P else (pv(x.get('p')) + (r'$^\dagger$' if holm and 'p' in x else ''))
        L.append(f"{NAME[a]} & {f2(np.median(J) if J else None)} & {f2(max(J, default=None))} & {big(J)} & {inv(x)} & {w(x)} & {p} \\\\")
    return '\n'.join(L)
def big(J): return f'{sum(x > 100 for x in J)}/{len(J)}' if J else '--'
def later(T):
    J = {a: [r['J'][a] for r in (T or {'later': []})['later'] if a in r['J'] and r['sym'] != 'BKNG'] for a in ('m3qdrktv_ot', 'm1_ot')}; x = t(T, 'later m3qdrktv_ot<m1_ot'); L = []
    for a, n in (('m3qdrktv_ot', r'\textbf{Ours}'), ('m1_ot', 'Queue-reactive')):
        L.append(f"{n} & {f2(np.median(J[a]) if J[a] else None)} & {f2(max(J[a], default=None))} & {big(J[a])} & " + ('& &' if a[1] == '3' else f"{inv(x)} & {w(x)} & {pv(P.get('later m3qdrktv_ot<m1_ot'))}") + r' \\')
    return '\n'.join(L)
H = r'& median $J$ & worst $J$ & $J>100$ & error ratio [95\%] & ours better & $p$ \\'
put('main', r'\begin{tabular}{@{}lcccccc@{}}\toprule ' + H + r'\midrule \multicolumn{7}{@{}l}{\emph{Sealed stocks (24 stocks, 48 stock-eras)}}\\' + '\n' + block(seal, 'm3qdrktv', ['m3qdrkt', 'm1', 'm0'], True) +
    '\n' + r'\addlinespace \multicolumn{7}{@{}l}{\emph{Sealed stocks, 16--18 December 2025, fitted on the other days of 2025--26}}\\' + '\n' + later(seal) +
    '\n' + r'\addlinespace \multicolumn{7}{@{}l}{\emph{Development stocks (24 stocks, 48 stock-eras)}}\\' + '\n' + block(dev, 'm3qdrktv', ['m3qdrkt', 'm1', 'm0'], False) + r'\bottomrule\end{tabular}')
put('base', r'\begin{tabular}{@{}lcccccc@{}}\toprule ' + H + r'\midrule \multicolumn{7}{@{}l}{\emph{Sealed stocks (8)}}\\' + '\n' + block(seal, 'm3qdrktv_hf', ['m1_hf', 'neural', 'abides', 'abides_pub'], True) +
    '\n' + r'\addlinespace \multicolumn{7}{@{}l}{\emph{Development stocks (4 for the neural generator, 8 otherwise)}}\\' + '\n' + block(dev, 'm3qdrktv_hf', ['m1_hf', 'neural', 'abides', 'abides_pub'], False) + r'\bottomrule\end{tabular}')
A = [('m3abexc', 'no excitation'), ('m3abrefill', 'no refill on one-tick books'), ('m3abqueue', 'one cancellation age curve'), ('m3abmkt', 'market-order size ignores the queue'), ('m3abprior', 'uncapped prior of the hazards'), ('m3qdrkt', 'no wide-spread placement law'), ('m3qdrktm', r'\emph{added:} memory of past prices')]
L = []
for a, n in A:
    x = t(dev, f'm3qdrktv<{a}'); J = Js(dev, a); L.append(f"{n} & {len(J)} & {f2(np.median(J) if J else None)} & {f2(max(J, default=None))} & {inv(x)} & {w(x)} & {pv(x.get('p'))} \\\\")
if t(dev, 'agents<agents_ref'):
    x = t(dev, 'agents<agents_ref'); J = Js(dev, 'agents'); L.append(r"\emph{added:} agents & " + f"{len(J)} & {f2(np.median(J) if J else None)} & {f2(max(J, default=None))} & {x.get('ratio', float('nan')):.1f} [{x.get('ci', [np.nan])[0]:.1f}, {x.get('ci', [0, np.nan])[1]:.1f}] & {x['n'] - x.get('wins', 0)}/{x['n']} & -- \\\\")
put('ablation', r'\begin{tabular}{@{}lcccccc@{}}\toprule  & cases & median $J$ & worst $J$ & error ratio [95\%] & full better & $p$ \\\midrule' + '\n' + '\n'.join(L) + r'\bottomrule\end{tabular}')
F = {'seal': load('fills_seal.json'), 'dev': load('fills_dev.json')}; L = []
for k, n in (('seal', 'Sealed stocks (8)'), ('dev', 'Development stocks (4)')):
    if not F[k]: continue
    L.append(r'\multicolumn{7}{@{}l}{\emph{%s}}\\' % n)
    for p, q in (('other_day', 'another real day'), ('m3qdrktv', r'\textbf{Ours}'), ('m1', 'Queue-reactive'), ('through', 'rule: price traded through (replay)'), ('touch', 'rule: price touched (replay)')):
        c = []
        for h in ('1', '10', '60'):
            r = [x for x in F[k] if x['h'] == h]; e = np.mean([x['err'][p] for x in r]); b = np.mean([x['bias'][p] for x in r]) if p in r[0]['bias'] else None; c += [f'{e:.3f}', '--' if b is None else f'{b:+.3f}']; M.setdefault(f'fill{k}{p}{h}'.replace('_', ''), f'{e:.3f}')
        L.append(q + ' & ' + ' & '.join(c) + r' \\')
put('fills', r'\begin{tabular}{@{}lcccccc@{}}\toprule & \multicolumn{2}{c}{within 1 s} & \multicolumn{2}{c}{within 10 s} & \multicolumn{2}{c}{within 60 s}\\ & error & bias & error & bias & error & bias\\\midrule ' + '\n' + '\n'.join(L) + r'\bottomrule\end{tabular}')
G = {'seal': load('dist_seal.json'), 'dev': load('dist_dev.json')}
if G['dev']:
    nm = {'M-BS-01': 'spread by time of day', 'M-BS-02': 'size of the best queues', 'M-BS-03': 'book shape', 'M-BS-04': 'imbalance', 'M-BS-10': 'time with an empty side', 'M-OF-05': 'placement by spread', 'M-OF-07': 'queue position of cancellations', 'M-OF-11': 'levels consumed', 'M-OF-01': 'event rates', 'M-OF-01s': 'intraday shape of rates', 'M-OF-03': 'waiting times', 'M-OF-04': 'order sizes', 'M-OF-06': 'lifetimes', 'M-TM-02': 'sign memory, lags 1--1000'}
    S = [k for k in ('seal', 'dev') if G[k]]; ms = ['real_day', 'm3qdrktv', 'm1', 'm0']; L = []
    for mid, n in nm.items(): L.append(n + ' & ' + ' & '.join(f"{100 * np.mean([r['models'][m][mid]['in_band'] for r in G[k]['rows'] if r['sym'] != 'BKNG' and m in r['models'] and mid in r['models'][m]]):.0f}" for k in S for m in ms) + r' \\')
    L.append(r'\midrule all & ' + ' & '.join(f"{100 * np.mean([v['in_band'] for r in G[k]['rows'] if r['sym'] != 'BKNG' and m in r['models'] for v in r['models'][m].values()]):.0f}" for k in S for m in ms) + r' \\')
    put('dist', r'\begin{tabular}{@{}l' + 'cccc' * len(S) + r'@{}}\toprule ' + ''.join(r' & \multicolumn{4}{c}{%s}' % {'seal': 'Sealed stocks', 'dev': 'Development stocks'}[k] for k in S) + r'\\ & ' + ' & '.join(['real & ours & QR & Poisson'] * len(S)) + r'\\\midrule ' + '\n' + '\n'.join(L) + r'\bottomrule\end{tabular}')
for k, T in (('dev', dev), ('seal', seal)):
    if not T: continue
    for a in sorted({a for r in T['rows'] for a in r['J']}):
        J = Js(T, a); M[f'med:{k}:{a}'] = f2(np.median(J)); M[f'max:{k}:{a}'] = f2(max(J)); M[f'n:{k}:{a}'] = str(len(J)); M[f'below2:{k}:{a}'] = str(sum(x <= 2 for x in J)); M[f'below4:{k}:{a}'] = str(sum(x <= 4 for x in J))
    for c, x in T['tests'].items():
        if 'ratio' not in x: continue
        c = c.replace('later ', 'later:').replace('<', ':'); M[f'ratio:{k}:{c}'] = f"{1 / x['ratio']:.1f}"; M[f'ci:{k}:{c}'] = f"[{1 / x['ci'][1]:.1f}, {1 / x['ci'][0]:.1f}]"; M[f'wins:{k}:{c}'] = f"{x['wins']} of {x['n']}"; M[f'p:{k}:{c}'] = pv(x['p'])
for c, p in P.items(): M['holm:' + c.replace('later ', 'later:').replace('<', ':')] = pv(p)
# stronger baselines added after the sealed run (runs/paper/ADDENDUM_BASELINES.md): post hoc, Holm over A1-A3
AD = {'seal': load('addendum_seal.json'), 'dev': load('addendum_dev.json')}
NAME.update({'m3': 'Hawkes queue-reactive', 'tf': 'Pretrained transformer', 'abides3': 'Agent-based, evolution strategy'})
def ablock(T, ours, others):
    J0 = [r['J'][ours] for r in T['rows'] if ours in r['J'] and r['sym'] != 'BKNG']
    L = [f"{NAME[ours]} & {f2(np.median(J0) if J0 else None)} & {f2(max(J0, default=None))} & {big(J0)} & & & \\\\"]
    for a in others:
        x = T['tests'].get(f'{ours}<{a}', {}); J = [r['J'][a] for r in T['rows'] if a in r['J'] and r['sym'] != 'BKNG']
        if not J: continue
        L.append(f"{NAME[a]} & {f2(np.median(J))} & {f2(max(J))} & {big(J)} & {inv(x)} & {w(x)} & {pv(x.get('p_holm', x.get('p')))} \\\\")
    return '\n'.join(L)
if AD['seal']:
    B = r'\begin{tabular}{@{}lcccccc@{}}\toprule ' + H + r'\midrule \multicolumn{7}{@{}l}{\emph{Sealed stocks (24), leave-one-day-out fits}}\\' + '\n' + ablock(AD['seal'], 'm3qdrktv', ['m3'])
    if any(k in r['J'] for r in AD['seal']['rows'] for k in ('tf', 'abides3')):
        B += '\n' + r'\addlinespace \multicolumn{7}{@{}l}{\emph{Sealed stocks (8), half fits}}\\' + '\n' + ablock(AD['seal'], 'm3qdrktv_hf', ['tf', 'abides3'])
    if AD['dev']:
        B += '\n' + r'\addlinespace \multicolumn{7}{@{}l}{\emph{Development stocks (24), leave-one-day-out fits}}\\' + '\n' + ablock(AD['dev'], 'm3qdrktv', ['m3'])
    put('strong', B + r'\bottomrule\end{tabular}')
    for k, T in AD.items():
        if not T: continue
        for a in ('m3', 'tf', 'abides3'):
            J = [r['J'][a] for r in T['rows'] if a in r['J'] and r['sym'] != 'BKNG']
            if J: M[f'med:{k}:{a}'] = f2(np.median(J)); M[f'big:{k}:{a}'] = str(sum(x > 100 for x in J)); M[f'n:{k}:{a}'] = str(len(J))
        for c, x in T['tests'].items():
            if 'ratio' not in x: continue
            c = c.replace('<', ':'); M[f'ratio:{k}:{c}'] = f"{1 / x['ratio']:.1f}"; M[f'ci:{k}:{c}'] = f"[{1 / x['ci'][1]:.1f}, {1 / x['ci'][0]:.1f}]"; M[f'wins:{k}:{c}'] = f"{x['wins']} of {x['n']}"; M[f'p:{k}:{c}'] = pv(x['p']); M[f'holm:{k}:{c}'] = pv(x.get('p_holm', x['p']))
(D / 'numbers.json').write_text(json.dumps(M, indent=1)); Path('paper/numbers.tex').write_text(''.join('\\expandafter\\def\\csname %s\\endcsname{%s}\n' % kv for kv in M.items()) + '\\newcommand{\\num}[1]{\\csname #1\\endcsname}\n')
print('tables written')
