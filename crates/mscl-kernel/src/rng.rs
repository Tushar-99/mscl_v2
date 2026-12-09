//! Counter-based random streams (DR-16, `reproducibility_protocol.md` §3).
//!
//! * **Generator:** Philox4x64-10 [salmon2011parallel]. It is a keyed bijection of a 256-bit counter, so every draw
//!   is addressable by (key, counter): no hidden state, no order dependence between streams.
//! * **Keying:** key = (master seed, run id); counter = (block index n, 0, stream id, sub-stream id).
//! * **NumPy compatible:** `numpy.random.Philox(key=seed | run << 64, counter=((sub << 192) | (stream << 128) | n) - 1)`
//!   yields exactly the words of `Stream::next_u64` (NumPy increments the counter before each block). Python
//!   strategies and analysis code can therefore reproduce any kernel draw bit for bit.
//! * **Portable floating point:** transcendental functions come from the pure-Rust `libm` crate, never the platform
//!   C library, so glibc and musl builds give identical draws (T-13).
//!
//! Known-answer tests: the Random123 vectors for philox4x64-10, cross-checked against NumPy 1.26.4.

/// Stream registry (`reproducibility_protocol.md` §3). The sub-stream id separates owners within a stream.
pub mod streams {
    /// Background layer L-A arrival times.
    pub const LA_ARRIVALS: u64 = 1;
    /// Background layer L-A marks (type, price, size).
    pub const LA_MARKS: u64 = 2;
    /// Background cancellations.
    pub const CANCELS: u64 = 3;
    pub const LB: u64 = 4;
    pub const LC: u64 = 5;
    /// Same-nanosecond tie keys; sub-stream = source id, counter = the source's message index.
    pub const TIE: u64 = 6;
    /// Order-entry latency; sub-stream = owner · 2 (+1 for cancel-type messages).
    pub const LAT_ENTRY: u64 = 7;
    /// Execution-report (ack) latency; sub-stream = owner.
    pub const LAT_ACK: u64 = 8;
    /// Market-data feed latency; sub-stream = owner.
    pub const LAT_FEED: u64 = 9;
    /// Strategy computation delay; sub-stream = owner (addition to the registry, increment 2).
    pub const LAT_COMPUTE: u64 = 10;
    /// Key of the public order-id permutation (`mscl_md::PublicIds`; one block, Stage 8 increment 2).
    pub const ORDER_IDS: u64 = 11;
    /// Strategy k's own stream is `STRATEGY_BASE + k`.
    pub const STRATEGY_BASE: u64 = 100;
}

const M0: u64 = 0xD2E7_470E_E14C_6C93;
const M1: u64 = 0xCA5A_8263_9512_1157;
const W0: u64 = 0x9E37_79B9_7F4A_7C15;
const W1: u64 = 0xBB67_AE85_84CA_A73B;

#[inline(always)]
fn mulhilo(a: u64, b: u64) -> (u64, u64) {
    let p = (a as u128) * (b as u128);
    ((p >> 64) as u64, p as u64)
}

/// Philox4x64 with 10 rounds: the block for counter `c` under key `k`.
#[inline]
pub fn philox4x64_10(c: [u64; 4], k: [u64; 2]) -> [u64; 4] {
    let mut c = c;
    let mut k = k;
    for r in 0..10 {
        if r > 0 {
            k[0] = k[0].wrapping_add(W0);
            k[1] = k[1].wrapping_add(W1);
        }
        let (hi0, lo0) = mulhilo(M0, c[0]);
        let (hi1, lo1) = mulhilo(M1, c[2]);
        c = [hi1 ^ c[1] ^ k[0], lo1, hi0 ^ c[3] ^ k[1], lo0];
    }
    c
}

/// Run-level key: (master seed, run id).
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub struct Key {
    pub seed: u64,
    pub run: u64,
}

impl Key {
    pub fn new(seed: u64, run: u64) -> Self {
        Key { seed, run }
    }
    pub fn stream(&self, stream: u64, sub: u64) -> Stream {
        Stream { key: [self.seed, self.run], stream, sub, ctr: 0, buf: [0; 4], pos: 4 }
    }
    /// Block `n` of (stream, sub) without creating a stream.
    #[inline]
    pub fn block(&self, stream: u64, sub: u64, n: u64) -> [u64; 4] {
        philox4x64_10([n, 0, stream, sub], [self.seed, self.run])
    }
}

/// u64 → uniform double in the open interval (0, 1): 52 random bits plus a half step, so both ends are exactly
/// representable (2⁻⁵³ … 1 − 2⁻⁵³). With 53 bits the half step would round the top value up to 1.0.
#[inline]
pub fn u01(w: u64) -> f64 {
    ((w >> 12) as f64 + 0.5) * (1.0 / 4_503_599_627_370_496.0)
}

/// Standard normal from two words (Box–Muller, cosine branch).
#[inline]
pub fn normal_from(w0: u64, w1: u64) -> f64 {
    let r = libm::sqrt(-2.0 * libm::log(u01(w0)));
    r * libm::cos(std::f64::consts::TAU * u01(w1))
}

/// One keyed stream. `block(n)` is addressable; the `next_*` helpers walk the counter.
#[derive(Clone, Debug)]
pub struct Stream {
    key: [u64; 2],
    stream: u64,
    sub: u64,
    ctr: u64,
    buf: [u64; 4],
    pos: usize,
}

impl Stream {
    #[inline]
    pub fn block(&self, n: u64) -> [u64; 4] {
        philox4x64_10([n, 0, self.stream, self.sub], self.key)
    }

    /// Next whole block (one block per draw keeps draws addressable by index).
    #[inline]
    pub fn next_block(&mut self) -> [u64; 4] {
        let b = self.block(self.ctr);
        self.ctr += 1;
        self.pos = 4;
        b
    }

    /// Blocks consumed so far.
    pub fn position(&self) -> u64 {
        self.ctr
    }

    #[inline]
    pub fn next_u64(&mut self) -> u64 {
        if self.pos == 4 {
            self.buf = self.block(self.ctr);
            self.ctr += 1;
            self.pos = 0;
        }
        let w = self.buf[self.pos];
        self.pos += 1;
        w
    }

    /// Uniform on (0, 1).
    #[inline]
    pub fn uniform(&mut self) -> f64 {
        u01(self.next_u64())
    }

    /// Exponential with the given rate (mean 1 / rate).
    #[inline]
    pub fn exponential(&mut self, rate: f64) -> f64 {
        -libm::log(self.uniform()) / rate
    }

    #[inline]
    pub fn normal(&mut self) -> f64 {
        let (a, b) = (self.next_u64(), self.next_u64());
        normal_from(a, b)
    }

    /// Exactly uniform integer in [0, n) (Lemire's method with rejection).
    pub fn below(&mut self, n: u64) -> u64 {
        assert!(n > 0);
        let thresh = n.wrapping_neg() % n;
        loop {
            let m = (self.next_u64() as u128) * (n as u128);
            if (m as u64) >= thresh {
                return (m >> 64) as u64;
            }
        }
    }

    /// Bernoulli(p).
    #[inline]
    pub fn chance(&mut self, p: f64) -> bool {
        self.uniform() < p
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Random123 known-answer vectors for philox4x64-10 (kat_vectors), identical to NumPy 1.26.4 output.
    #[test]
    fn kat_random123_and_numpy() {
        let cases: [([u64; 4], [u64; 2], [u64; 4]); 4] = [
            ([0; 4], [0; 2], [0x16554d9eca36314c, 0xdb20fe9d672d0fdc, 0xd7e772cee186176b, 0x7e68b68aec7ba23b]),
            (
                [u64::MAX; 4],
                [u64::MAX; 2],
                [0x87b092c3013fe90b, 0x438c3c67be8d0224, 0x9cc7d7c69cd777b6, 0xa09caebf594f0ba0],
            ),
            (
                [0x243f6a8885a308d3, 0x13198a2e03707344, 0xa4093822299f31d0, 0x082efa98ec4e6c89],
                [0x452821e638d01377, 0xbe5466cf34e90c6c],
                [0xa528f45403e61d95, 0x38c72dbd566e9788, 0xa5a1610e72fd18b5, 0x57bd43b5e52b7fe6],
            ),
            // NumPy: Philox(key=20261201 | 42 << 64, counter=((3 << 192) | (7 << 128) | 5) - 1).random_raw(4)
            (
                [5, 0, 7, 3],
                [20261201, 42],
                [0xb3f9ef10baf63877, 0x1526ed39f3530aed, 0x9fe9c31f0b15085d, 0xea0e2afcf977dce3],
            ),
        ];
        for (c, k, want) in cases {
            assert_eq!(philox4x64_10(c, k), want, "counter {c:x?} key {k:x?}");
        }
        assert_eq!(Key::new(20261201, 42).stream(7, 3).block(5), cases[3].2);
    }

    #[test]
    fn uniform_open_interval_and_moments() {
        assert!(u01(0) > 0.0 && u01(u64::MAX) < 1.0);
        assert_eq!((u01(0), 1.0 - u01(u64::MAX)), (2f64.powi(-53), 2f64.powi(-53)));
        let mut s = Key::new(1, 2).stream(3, 4);
        let n = 400_000;
        let (mut m, mut v) = (0.0, 0.0);
        for _ in 0..n {
            let u = s.uniform();
            m += u;
            v += (u - 0.5) * (u - 0.5);
        }
        m /= n as f64;
        v /= n as f64;
        assert!((m - 0.5).abs() < 4.0 * (1.0f64 / 12.0 / n as f64).sqrt(), "mean {m}");
        assert!((v - 1.0 / 12.0).abs() < 0.001, "var {v}");
    }

    #[test]
    fn normal_moments_and_ks() {
        let mut s = Key::new(7, 0).stream(9, 1);
        let n = 200_000;
        let mut xs: Vec<f64> = (0..n).map(|_| s.normal()).collect();
        let m = xs.iter().sum::<f64>() / n as f64;
        let v = xs.iter().map(|x| (x - m) * (x - m)).sum::<f64>() / n as f64;
        assert!(m.abs() < 0.01 && (v - 1.0).abs() < 0.01, "mean {m} var {v}");
        xs.sort_by(|a, b| a.partial_cmp(b).unwrap());
        // Kolmogorov–Smirnov distance against Φ (erf from libm)
        let d = xs
            .iter()
            .enumerate()
            .map(|(i, &x)| {
                let f = 0.5 * (1.0 + libm::erf(x / std::f64::consts::SQRT_2));
                (f - i as f64 / n as f64).abs().max((f - (i + 1) as f64 / n as f64).abs())
            })
            .fold(0.0, f64::max);
        assert!(d < 1.63 / (n as f64).sqrt(), "KS distance {d} (1 % critical value {})", 1.63 / (n as f64).sqrt());
    }

    #[test]
    fn below_is_uniform() {
        let mut s = Key::new(3, 3).stream(1, 1);
        let mut c = [0u32; 7];
        let n = 700_000;
        for _ in 0..n {
            c[s.below(7) as usize] += 1;
        }
        let e = n as f64 / 7.0;
        let chi2: f64 = c.iter().map(|&o| (o as f64 - e).powi(2) / e).sum();
        assert!(chi2 < 22.46, "chi2 {chi2} (df 6, 0.1 % critical 22.46)");
    }

    #[test]
    fn streams_are_independent_of_each_other() {
        let k = Key::new(99, 1);
        let a: Vec<u64> = {
            let mut s = k.stream(1, 0);
            (0..10).map(|_| s.next_u64()).collect()
        };
        // interleaving another stream's draws does not change stream 1
        let mut s1 = k.stream(1, 0);
        let mut s2 = k.stream(streams::STRATEGY_BASE, 1);
        let b: Vec<u64> = (0..10)
            .map(|_| {
                s2.next_u64();
                s1.next_u64()
            })
            .collect();
        assert_eq!(a, b);
        assert_ne!(k.block(1, 0, 0), k.block(1, 1, 0));
        assert_ne!(k.block(1, 0, 0), Key::new(99, 2).block(1, 0, 0));
    }
}
