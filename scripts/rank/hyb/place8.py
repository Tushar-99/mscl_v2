"""8-run rule (runs/rank2/NOTES.md 2026-12-25 10:56): tactic runs of place.py on every k-th entry only, with the
original entry numbers (the random numbers of a run are keyed by entry number, so seeds 1-2 reproduce a full run's
rows). place.py itself is unchanged.
    python scripts/rank/hyb/place8.py SYM DAY OUT.json PROCS ARMS SEEDS STRIDE"""
import json
import sys
from pathlib import Path

sys.path.insert(0, "python")
from mscl_v2.rank import place as P  # noqa: E402

sym, day, out, procs, arms, seeds, stride = sys.argv[1:8]
stride = int(stride)
full = P.entries(sym, day)
idx = {t: i for i, t in enumerate(full)}
sub = full[::stride]
P.entries = lambda s, d: list(sub)
_child = P.child_run
P.child_run = lambda sim, arm, t_e, eid, name, side, seed: _child(sim, arm, t_e, idx[t_e], name, side, seed)
P.run_day(sym, day, out, int(procs), tuple(arms.split(",")), tuple(int(s) for s in seeds.split(",")))
d = json.loads(Path(out).read_text())
d["entries"], d["stride"] = full, stride
Path(out).write_text(json.dumps(d, default=lambda x: None))
print("rows", len(d["rows"]), "crashed", d["crashed"], "entries kept", len({r["e"] for r in d["rows"]}))
