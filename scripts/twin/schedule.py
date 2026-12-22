"""Day-long parameter files of the anchored twin, for the fill test with the paper's fill tool (live intraday twin, step 5).

    schedule.py HEADROOM.json FCDIR[,FCDIR...] OUT_MODEL UNIT[,UNIT...]      UNIT = SYM/ERA/DAY

For every half hour k >= 1 (10:15 to 15:45) the season bins of limit orders (displayed and hidden) and market orders are
multiplied by exp(gap_k), gap_k = persistence forecast of window k (known at its start: window k-1 of the day and the
usual window k of the other days) minus the mean of the static runs from the real book at the start of window k (pass 1
of forecast.py). Cancellation hazards are not time-binned in the model and stay as fitted (arm tgt). 09:45 to 10:15 is
unchanged. Writes data/flow/params/OUT_MODEL/SYM/loo_DAY.json; the base is the paper model fitted without the day."""
import json, sys
from pathlib import Path
import numpy as np
sys.path.insert(0, 'python')
from mscl_v2.twin import live as T  # noqa: E402
from mscl_v2.twin.winstats import NS, hm  # noqa: E402

MODEL = 'm3qdrktv'; L = 30 * 60 * NS


def main(hpath, fcdirs, out_model, units):
    H = json.loads(Path(hpath).read_text()); B, _ = T.persist_fit(H); dirs = [Path(x) for x in fcdirs.split(',')]
    for u in units.split(','):
        sym, era, day = u.split('/'); p = T.base_params(MODEL, sym, day); gaps = {}
        for k in range(1, 12):
            t = hm('09:45') + k * L; name = f'{sym}_{day}_{t // NS}.json'
            f = next((d / name for d in dirs if (d / name).exists()), None)
            if f is None:
                continue
            st = np.array([v for v in json.loads(f.read_text())['arms']['static'].values() if isinstance(v, list)], float)
            if len(st) < 3:
                continue
            gap = T.persist_forecast(H, f'{sym}/{era}', day, k, B)[:6] - np.nanmean(st, 0)[:6]
            if not np.all(np.isfinite(gap)):
                continue
            p = T.anchor(p, gap, t, t + L, None); gaps[k] = gap.round(4).tolist()
        p['provenance'] = {**p.get('provenance', {}), 'twin_schedule': {'base': MODEL, 'gaps': gaps, 'beta': B.tolist()}}
        p['provenance'].pop('twin_anchor', None)
        o = Path('data/flow/params') / out_model / sym / f'loo_{day}.json'; o.parent.mkdir(parents=True, exist_ok=True)
        o.write_text(json.dumps(p)); print(u, 'windows anchored', len(gaps), 'mean |gap|', round(float(np.mean(np.abs(list(gaps.values())))), 3) if gaps else '-')


if __name__ == '__main__':
    main(*sys.argv[1:])
