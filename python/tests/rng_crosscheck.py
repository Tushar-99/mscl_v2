"""Cross-check the kernel's keyed Philox4x64-10 streams against NumPy (DR-16, rng.rs).

For several (seed, run, stream, sub) keys, `rng-dump` prints the stream's words with the kernel's u01 and Box-Muller
conversions. NumPy's Philox, keyed as documented in rng.rs, must give the same words bit for bit. The u01 values
must agree exactly (pure IEEE arithmetic); the normals agree to rounding of the platform's log / cos (the kernel uses
the portable libm crate, Python uses the C library), which is reported.

Usage: python rng_crosscheck.py [path/to/rng-dump]
"""
import math
import subprocess
import sys

import numpy as np

EXE = sys.argv[1] if len(sys.argv) > 1 else "target/release/rng-dump"
KEYS = [(0, 0, 0, 0), (2026, 1, 6, 3), (20261201, 42, 7, 3), (2**64 - 1, 2**64 - 1, 100, 2**32), (5, 3, 2, 0)]
N = 1003  # not a multiple of 4: crosses block boundaries and ends mid-block


def numpy_words(seed, run, stream, sub, n):
    bg = np.random.Philox(key=seed | (run << 64), counter=(((sub << 192) | (stream << 128)) - 1) % 2**256)
    return [int(x) for x in bg.random_raw(n)]


def u01(w):
    return ((w >> 12) + 0.5) * (1.0 / 4503599627370496.0)


worst_normal = 0.0
for key in KEYS:
    out = subprocess.run([EXE, *map(str, key), str(N)], capture_output=True, text=True, check=True).stdout.split("\n")
    rows = [r.split() for r in out if r]
    rust_words = [int(r[0], 16) for r in rows]
    np_words = numpy_words(*key, N)
    assert rust_words == np_words, f"words differ for key {key}"
    for i, r in enumerate(rows):
        assert float(r[1]) == u01(np_words[i]), f"u01 differs at {i} for key {key}"
        w1 = np_words[i + 1] if i + 1 < N else 0
        z = math.sqrt(-2.0 * math.log(u01(np_words[i]))) * math.cos(2 * math.pi * u01(w1))
        worst_normal = max(worst_normal, abs(float(r[2]) - z))
    print(f"key {key}: {N} words identical, u01 identical")
print(f"Box-Muller normals: max |rust - python| = {worst_normal:.3e}")
assert worst_normal < 1e-12
print("RNG CROSS-CHECK PASSED")
