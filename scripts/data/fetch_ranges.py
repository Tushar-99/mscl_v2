"""Resumable parallel download of large public files by HTTP byte ranges (the Nasdaq sample server allows about
150 KB/s per connection, so one ITCH day of 12 GB takes ~22 h on one connection and ~1 h on 64).

  python fetch_ranges.py OUT_DIR URL [URL ...] [--workers 64] [--chunk-mb 32]

Each URL is split into chunks written as OUT_DIR/<name>.parts/<k>; a chunk counts as done only when its size is
exact. When every chunk of a file is done they are concatenated into OUT_DIR/<name> and the parts are removed.
Progress goes to stdout; rerunning resumes. Only the standard library and curl are used.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed


def head_size(url: str) -> int:
    out = subprocess.run(["curl", "-sIL", "-m", "60", url], capture_output=True, text=True, check=True).stdout
    sizes = [int(l.split(":", 1)[1]) for l in out.splitlines() if l.lower().startswith("content-length:")]
    if not sizes:
        raise RuntimeError(f"no Content-Length for {url}")
    return sizes[-1]


def fetch_chunk(url: str, path: str, lo: int, hi: int, tries: int = 12) -> int:
    want = hi - lo + 1
    for t in range(tries):
        if os.path.exists(path) and os.path.getsize(path) == want:
            return want
        tmp = path + ".tmp"
        r = subprocess.run(["curl", "-s", "-f", "-m", "1800", "-r", f"{lo}-{hi}", "-o", tmp, url])
        if r.returncode == 0 and os.path.exists(tmp) and os.path.getsize(tmp) == want:
            os.replace(tmp, path)
            return want
        time.sleep(min(60, 5 * (t + 1)))
    raise RuntimeError(f"chunk {lo}-{hi} of {url} failed {tries} times")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("urls", nargs="+")
    ap.add_argument("--workers", type=int, default=64)
    ap.add_argument("--chunk-mb", type=int, default=32)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    chunk = a.chunk_mb << 20
    jobs = []
    files = []
    for url in a.urls:
        name = urllib.parse.unquote(url.rsplit("/", 1)[1])
        final = os.path.join(a.out, name)
        if os.path.exists(final):
            print(f"{name}: present ({os.path.getsize(final)} B)", flush=True)
            continue
        size = head_size(url)
        pdir = final + ".parts"
        os.makedirs(pdir, exist_ok=True)
        n = (size + chunk - 1) // chunk
        files.append((name, final, pdir, size, n))
        for k in range(n):
            lo = k * chunk
            hi = min(size, lo + chunk) - 1
            jobs.append((url, os.path.join(pdir, f"{k:06d}"), lo, hi))
        print(f"{name}: {size} B in {n} chunks", flush=True)
    total = sum(h - l + 1 for _, _, l, h in jobs)
    done = 0
    t0 = time.time()
    with ThreadPoolExecutor(a.workers) as ex:
        futs = [ex.submit(fetch_chunk, *j) for j in jobs]
        for i, f in enumerate(as_completed(futs), 1):
            done += f.result()
            if i % 20 == 0 or i == len(futs):
                el = time.time() - t0
                print(f"{i}/{len(futs)} chunks, {done / 2**30:.2f} / {total / 2**30:.2f} GiB, "
                      f"{done / max(el, 1) / 2**20:.2f} MiB/s", flush=True)
    for name, final, pdir, size, n in files:
        tmp = final + ".tmp"
        with open(tmp, "wb") as w:
            for k in range(n):
                with open(os.path.join(pdir, f"{k:06d}"), "rb") as r:
                    while True:
                        b = r.read(1 << 24)
                        if not b:
                            break
                        w.write(b)
        if os.path.getsize(tmp) != size:
            raise RuntimeError(f"{name}: size {os.path.getsize(tmp)} != {size}")
        os.replace(tmp, final)
        for k in range(n):
            os.remove(os.path.join(pdir, f"{k:06d}"))
        os.rmdir(pdir)
        print(f"{name}: complete {size} B", flush=True)
    print("FETCH_DONE", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
