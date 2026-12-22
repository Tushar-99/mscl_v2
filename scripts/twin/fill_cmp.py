"""Fills of hypothetical passive orders in the static and the anchored twin against the replayed real queue (step 5).

    fill_cmp.py RAW[,RAW...] MODEL_A,MODEL_B [OUT.json]       RAW = a fills directory (RAW/MODEL/SYM_DAY_sIofN.*)

Same orders, same seeds, same cells as the paper (`scripts/paper/fill_an.py`): placement x size x queue-ahead tercile.
Per stock-day and cell: |predicted - replayed| share of orders with a fill within 1, 10 and 60 s; per stock-era the
mean over its days. Added for market making: the markout of a fill (the mid h seconds after the first fill against the
order's price, in basis points, signed so that negative = the price moved against the passive order), replay against
simulation, per cell with at least 20 filled orders on both sides. Only stock-days complete in every model are used."""
import json, sys
from pathlib import Path
import numpy as np
sys.path.insert(0, 'python')
from mscl_v2.exp import exp5_analysis as X  # noqa: E402

H = (1.0, 10.0, 60.0); MK = (10.0, 60.0)


def main(raw, models, out=None):
    raws = [Path(r) for r in raw.split(',')]; MS = models.split(','); D = {}
    for m in MS:
        D[m] = {}
        for r in raws:  # several directories (e.g. one per half hour): a 'day' is then the stock-day of one directory
            d, miss = X.load_arm(r, m); tag = '' if len(raws) == 1 else f'#{r.name}'
            D[m].update({(s, f'{dd}{tag}'): v for (s, dd), v in d.items()})
            print(m, r, len(d), 'complete; incomplete', len(miss))
    common = sorted(set.intersection(*[set(D[m]) for m in MS])); print('common', len(common))
    R = {}
    for m in MS:
        days = {k: X.entry_frame(*D[m][k][:4]) for k in common}; X.assign_cells(days)
        for (s, d), f in days.items():
            k0 = f['keep']; key = (f['place'] * 100 + f['q_idx'] * 10 + f['ahead_t']).astype(int)
            for c in np.unique(key[k0]):
                w = k0 & (key == c)
                if w.sum() < 20: continue
                x = R.setdefault((s, X.era_of(d)), {}).setdefault(d, {}).setdefault(int(c), {'n': int(w.sum())})
                for h in H:
                    x[f'exact_{h:g}'] = float(f[f'exact_any_{h:g}'][w].mean()); x[f'{m}_{h:g}'] = float(f[f'sim_any_{h:g}'][w].mean())
                for h in MK:
                    r = f['mk_ref'][h][w]; r = r[np.isfinite(r)]
                    e, v = f['mk_sim'][h]; sel = w[e] & np.isfinite(v); v = v[sel]
                    if len(r) >= 20 and len(v) >= 20:
                        x[f'mkref_{h:g}'] = float(np.mean(r)); x[f'mk_{m}_{h:g}'] = float(np.mean(v))
    res = []
    for (s, e), days in sorted(R.items()):
        row = {'sym': s, 'era': e, 'days': len(days)}
        for m in MS:
            for h in H:
                row[f'err_{m}_{h:g}'] = float(np.mean([np.mean([abs(c[f'{m}_{h:g}'] - c[f'exact_{h:g}']) for c in x.values() if f'{m}_{h:g}' in c]) for x in days.values()]))
            for h in MK:
                v = [abs(c[f'mk_{m}_{h:g}'] - c[f'mkref_{h:g}']) for x in days.values() for c in x.values() if f'mk_{m}_{h:g}' in c]
                b = [c[f'mk_{m}_{h:g}'] - c[f'mkref_{h:g}'] for x in days.values() for c in x.values() if f'mk_{m}_{h:g}' in c]
                row[f'mkerr_{m}_{h:g}'] = float(np.mean(v)) if v else np.nan; row[f'mkbias_{m}_{h:g}'] = float(np.mean(b)) if b else np.nan
        for h in H:  # another real day of the same stock-era as the reference error (as in the paper)
            v = [np.mean([abs(days[a][c][f'exact_{h:g}'] - days[b][c][f'exact_{h:g}']) for c in days[a] if c in days[b]]) for a in days for b in days if a != b]
            row[f'err_other_day_{h:g}'] = float(np.mean(v)) if v else np.nan
        res.append(row)
    print(f'\nstock-eras {len(res)}')
    for h in H:
        line = '  '.join(f'{m} {np.mean([r[f"err_{m}_{h:g}"] for r in res]):.3f}' for m in MS)
        wins = np.mean([r[f'err_{MS[1]}_{h:g}'] < r[f'err_{MS[0]}_{h:g}'] for r in res])
        print(f'fill share within {h:g} s: mean abs error  {line}  other real day {np.nanmean([r[f"err_other_day_{h:g}"] for r in res]):.3f}   {MS[1]} better in {wins:.0%} of stock-eras')
    for h in MK:
        print(f'markout {h:g} s after the fill (bp): mean abs error  ' + '  '.join(f'{m} {np.nanmean([r[f"mkerr_{m}_{h:g}"] for r in res]):.2f} (bias {np.nanmean([r[f"mkbias_{m}_{h:g}"] for r in res]):+.2f})' for m in MS))
    # difference of the second model's error from the first's, 95 % interval by resampling stock-eras (2 000, seed 0)
    rng = np.random.default_rng(0)
    for h in H:
        dif = np.array([r[f'err_{MS[1]}_{h:g}'] - r[f'err_{MS[0]}_{h:g}'] for r in res])
        bs = [dif[rng.integers(0, len(dif), len(dif))].mean() for _ in range(2000)]
        print(f'fill share within {h:g} s: {MS[1]} - {MS[0]} mean abs error {dif.mean():+.4f} [{np.percentile(bs, 2.5):+.4f}, {np.percentile(bs, 97.5):+.4f}]')
    if out: Path(out).write_text(json.dumps(res, indent=1))


if __name__ == '__main__':
    main(*sys.argv[1:])
