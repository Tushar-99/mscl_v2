"""Differential test: Rust engine (`mscl-run`) vs the pure-Python reference engine on identical random streams.

Each case generates a stream with `mscl-gen`, runs both engines, and requires the two outbound event streams to be
identical (every envelope: ts, seq, kind and all fields). Exits non-zero on the first difference and prints context.

Usage (from mscl_v2/):  python3 python/tests/diff_engines.py [--quick]
Requires: cargo build --release -p mscl-tools
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "python"))
from mscl_v2.ref_engine.engine import run_jsonl  # noqa: E402

GEN = ROOT / "target/release/mscl-gen"
RUN = ROOT / "target/release/mscl-run"
BASE = json.load(open(ROOT / "configs/profiles/nasdaq_equity.json"))

# (name, seed, n, center, width_ticks, flags, profile overrides)
CASES = [
    ("default", 1, 200_000, 1_000_000, 6, [], {}),
    ("post_only_slide", 2, 100_000, 1_000_000, 6, [], {"post_only_slide": True}),
    ("stp_cancel_oldest", 3, 100_000, 1_000_000, 6, [], {"stp_mode": "CancelOldest"}),
    ("stp_cancel_both_track_bg", 4, 100_000, 1_000_000, 6, [], {"stp_mode": "CancelBoth",
                                                                 "track_done_ids_for_background": True}),
    ("sub_dollar_grid", 5, 100_000, 5_000, 8, [], {}),
    ("dollar_boundary", 6, 100_000, 10_000, 3, [], {}),
    ("deep_book_clean", 7, 100_000, 1_000_000, 30, ["--no-edge", "--no-sessions"], {}),
    ("starts_closed_low_collar", 8, 100_000, 1_000_000, 6, [], {"start_open": False, "market_collar_bps": 20}),
    ("long_default", 9, 1_000_000, 1_000_000, 6, [], {}),
]


def run_case(name, seed, n, center, width, flags, over, tmp: Path) -> tuple[int, int, float, float]:
    prof = dict(BASE, **over)
    ppath = tmp / f"{name}.json"
    ppath.write_text(json.dumps(prof))
    stream = subprocess.run([str(GEN), str(seed), str(n), str(center), str(width), *flags, "--profile", str(ppath)],
                            check=True, capture_output=True, text=True).stdout
    t0 = time.time()
    rust = subprocess.run([str(RUN), "--profile", str(ppath)], input=stream, check=True, capture_output=True,
                          text=True).stdout.splitlines()
    t_rust = time.time() - t0
    t0 = time.time()
    py = list(run_jsonl(str(ppath), stream.splitlines()))
    t_py = time.time() - t0
    for k, (a, b) in enumerate(zip(rust, py)):
        ra = json.loads(a)
        if ra != b:
            print(f"[{name}] FIRST DIFFERENCE at event {k}:\n  rust:   {ra}\n  python: {b}")
            for j in range(max(0, k - 5), min(len(py), k + 3)):
                print(f"   {j:>8} rust {rust[j] if j < len(rust) else None}\n            py   {json.dumps(py[j])}")
            sys.exit(1)
    if len(rust) != len(py):
        print(f"[{name}] LENGTH DIFFERENCE: rust {len(rust)} events, python {len(py)}")
        sys.exit(1)
    return n, len(py), t_rust, t_py


def main():
    quick = "--quick" in sys.argv
    if not GEN.exists() or not RUN.exists():
        sys.exit("build first: cargo build --release -p mscl-tools")
    total_msgs = total_events = n_cases = 0
    with tempfile.TemporaryDirectory() as d:
        for case in CASES:
            if quick and case[0] == "long_default":
                continue
            n, ne, tr, tp = run_case(*case, Path(d))
            total_msgs += n
            total_events += ne
            n_cases += 1
            print(f"[{case[0]}] identical: {n:,} messages, {ne:,} events "
                  f"(rust {tr:.1f} s incl. JSON, python {tp:.1f} s)", flush=True)
    print(f"ALL IDENTICAL: {total_msgs:,} messages, {total_events:,} events across {n_cases} cases")


if __name__ == "__main__":
    main()
