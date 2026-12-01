//! Print words of one keyed Philox4x64-10 stream (cross-check against NumPy: `python/tests/rng_crosscheck.py`).
//!
//! Usage: rng-dump SEED RUN STREAM SUB N  →  N lines "word_hex u01 normal_pair" where u01 / normal use the kernel's
//! conversions on consecutive words.

use mscl_kernel::rng::{normal_from, u01, Key};

fn main() {
    let a: Vec<u64> = std::env::args().skip(1).map(|s| s.parse().expect("integer argument")).collect();
    let [seed, run, stream, sub, n] = a[..] else { panic!("usage: rng-dump SEED RUN STREAM SUB N") };
    let mut s = Key::new(seed, run).stream(stream, sub);
    let words: Vec<u64> = (0..n).map(|_| s.next_u64()).collect();
    for (i, w) in words.iter().enumerate() {
        let nxt = words.get(i + 1).copied().unwrap_or(0);
        println!("{w:016x} {:.17e} {:.17e}", u01(*w), normal_from(*w, nxt));
    }
}
