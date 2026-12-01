//! Latency layers (DR-12, `queue_dynamics_and_execution.md` §5, `mathematical_models.md` §14).
//!
//! * **Layers per strategy:** entry (new / replace), cancel (cancel / modify / mass cancel), ack (execution reports),
//!   feed (market data), compute (decision delay, AS-20).
//! * **Determinism:** each sample consumes exactly one Philox block from the layer's own keyed stream, so a
//!   draw depends only on (seed, run, layer, owner, draw index).
//! * **Profiles are assumptions (AS-10).** No venue publishes participant latency distributions.

use crate::rng::{normal_from, u01};
use serde::{Deserialize, Serialize};

/// Standard-normal 99th percentile.
const Z99: f64 = 2.326_347_874_040_840_8;

/// One latency distribution, as written in configuration files (nanoseconds).
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
pub enum LatencySpec {
    /// L = ns (unit tests and labelled zero-latency ablations only).
    Constant { ns: i64 },
    /// Shifted lognormal L = min + exp(μ + σZ), parameterised by its median and 99th percentile; optional cap.
    Lognormal {
        min_ns: i64,
        median_ns: i64,
        p99_ns: i64,
        #[serde(default)]
        max_ns: Option<i64>,
    },
    /// ABIDES cubic jitter: L = min + a / x³, x ~ U(clip, 1).
    Cubic { min_ns: i64, a_ns: f64, clip: f64 },
    /// Bootstrap from measured latencies (e.g. the user's gateway logs).
    Empirical { samples_ns: Vec<i64> },
    /// Load-dependent congestion term added to a base model (eq. 14):
    /// L = base + κ · max(0, r − r̄) / r̄ · cong, with r the venue message rate over the last 100 ms.
    Load { base: Box<LatencySpec>, kappa: f64, rate_ref_per_s: f64, cong_ns: f64 },
}

/// A validated, ready-to-sample latency model.
#[derive(Clone, Debug)]
pub struct Latency {
    spec: LatencySpec,
    mu: f64,
    sigma: f64,
    base: Option<Box<Latency>>,
}

impl Latency {
    pub fn new(spec: LatencySpec) -> Result<Self, String> {
        let (mut mu, mut sigma, mut base) = (0.0, 0.0, None);
        match &spec {
            LatencySpec::Constant { ns } => {
                if *ns < 0 {
                    return Err("constant latency must be >= 0".into());
                }
            }
            LatencySpec::Lognormal { min_ns, median_ns, p99_ns, max_ns } => {
                if !(0 <= *min_ns && min_ns < median_ns && median_ns < p99_ns) {
                    return Err(format!("lognormal needs 0 <= min < median < p99, got {min_ns}/{median_ns}/{p99_ns}"));
                }
                if max_ns.is_some_and(|m| m < *p99_ns) {
                    return Err("lognormal cap below the 99th percentile".into());
                }
                let m = (median_ns - min_ns) as f64;
                mu = libm::log(m);
                sigma = libm::log((p99_ns - min_ns) as f64 / m) / Z99;
            }
            LatencySpec::Cubic { min_ns, a_ns, clip } => {
                if *min_ns < 0 || *a_ns < 0.0 || !(0.0 < *clip && *clip < 1.0) {
                    return Err("cubic needs min >= 0, a >= 0, 0 < clip < 1".into());
                }
            }
            LatencySpec::Empirical { samples_ns } => {
                if samples_ns.is_empty() || samples_ns.iter().any(|&x| x < 0) {
                    return Err("empirical latency needs non-negative samples".into());
                }
            }
            LatencySpec::Load { base: b, kappa, rate_ref_per_s, cong_ns } => {
                if *kappa < 0.0 || *rate_ref_per_s <= 0.0 || *cong_ns < 0.0 {
                    return Err("load model needs kappa >= 0, rate_ref > 0, cong >= 0".into());
                }
                base = Some(Box::new(Latency::new((**b).clone())?));
            }
        }
        Ok(Latency { spec, mu, sigma, base })
    }

    pub fn constant(ns: i64) -> Self {
        Latency::new(LatencySpec::Constant { ns }).expect("valid constant")
    }

    pub fn spec(&self) -> &LatencySpec {
        &self.spec
    }

    /// Does the sample depend on the venue message rate?
    pub fn uses_load(&self) -> bool {
        matches!(self.spec, LatencySpec::Load { .. })
    }

    /// Smallest value the model can return (used by the causality checks).
    pub fn min_ns(&self) -> i64 {
        match &self.spec {
            LatencySpec::Constant { ns } => *ns,
            LatencySpec::Lognormal { min_ns, .. } => *min_ns,
            LatencySpec::Cubic { min_ns, a_ns, .. } => *min_ns + *a_ns as i64,
            LatencySpec::Empirical { samples_ns } => *samples_ns.iter().min().unwrap(),
            LatencySpec::Load { .. } => self.base.as_ref().unwrap().min_ns(),
        }
    }

    /// One sample from one Philox block; `rate_per_s` is the current venue message rate (load model only).
    pub fn sample(&self, b: [u64; 4], rate_per_s: f64) -> i64 {
        match &self.spec {
            LatencySpec::Constant { ns } => *ns,
            LatencySpec::Lognormal { min_ns, max_ns, .. } => {
                let z = normal_from(b[0], b[1]);
                let l = *min_ns + libm::round(libm::exp(self.mu + self.sigma * z)) as i64;
                max_ns.map_or(l, |m| l.min(m))
            }
            LatencySpec::Cubic { min_ns, a_ns, clip } => {
                let x = clip + (1.0 - clip) * u01(b[0]);
                *min_ns + libm::round(a_ns / (x * x * x)) as i64
            }
            LatencySpec::Empirical { samples_ns } => {
                let i = ((b[0] as u128 * samples_ns.len() as u128) >> 64) as usize;
                samples_ns[i]
            }
            LatencySpec::Load { kappa, rate_ref_per_s, cong_ns, .. } => {
                let base = self.base.as_ref().unwrap().sample(b, rate_per_s);
                let excess = (rate_per_s - rate_ref_per_s).max(0.0) / rate_ref_per_s;
                base + libm::round(kappa * excess * cong_ns) as i64
            }
        }
    }
}

/// The latency layers of one strategy (a named profile).
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct LatencyProfile {
    pub name: String,
    pub entry: LatencySpec,
    pub cancel: LatencySpec,
    pub ack: LatencySpec,
    pub feed: LatencySpec,
    #[serde(default = "zero_spec")]
    pub compute: LatencySpec,
    /// Provenance and status of the numbers (assumption ids).
    #[serde(default)]
    pub note: String,
}

fn zero_spec() -> LatencySpec {
    LatencySpec::Constant { ns: 0 }
}

/// Layer indices.
pub const ENTRY: usize = 0;
pub const CANCEL: usize = 1;
pub const ACK: usize = 2;
pub const FEED: usize = 3;
pub const COMPUTE: usize = 4;

impl LatencyProfile {
    /// Same constant latency on every network layer, zero compute delay (tests and labelled ablations).
    pub fn constant(ns: i64) -> Self {
        let c = LatencySpec::Constant { ns };
        LatencyProfile {
            name: format!("constant_{ns}ns"),
            entry: c.clone(),
            cancel: c.clone(),
            ack: c.clone(),
            feed: c,
            compute: zero_spec(),
            note: "constant latency: unit tests and labelled ablations only".into(),
        }
    }

    pub fn from_json(s: &str) -> Result<Self, String> {
        let p: LatencyProfile = serde_json::from_str(s).map_err(|e| e.to_string())?;
        p.build()?;
        Ok(p)
    }

    /// Built-in profiles of `queue_dynamics_and_execution.md` §5.3, embedded from `configs/latency/`.
    pub fn builtin(name: &str) -> Result<Self, String> {
        let s = match name {
            "colo_fast" => include_str!("../../../configs/latency/colo_fast.json"),
            "colo_typical" => include_str!("../../../configs/latency/colo_typical.json"),
            "remote" => include_str!("../../../configs/latency/remote.json"),
            _ => return Err(format!("unknown latency profile {name}")),
        };
        Self::from_json(s)
    }

    /// Validated models in layer order [entry, cancel, ack, feed, compute].
    pub fn build(&self) -> Result<[Latency; 5], String> {
        Ok([
            Latency::new(self.entry.clone())?,
            Latency::new(self.cancel.clone())?,
            Latency::new(self.ack.clone())?,
            Latency::new(self.feed.clone())?,
            Latency::new(self.compute.clone())?,
        ])
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::rng::Key;

    fn quantiles(l: &Latency, n: usize, rate: f64) -> (f64, f64, i64) {
        let k = Key::new(11, 0);
        let mut v: Vec<i64> = (0..n as u64).map(|i| l.sample(k.block(7, 2, i), rate)).collect();
        v.sort_unstable();
        (v[n / 2] as f64, v[n * 99 / 100] as f64, v[0])
    }

    #[test]
    fn lognormal_hits_configured_median_and_p99() {
        let l = Latency::new(LatencySpec::Lognormal {
            min_ns: 20_000,
            median_ns: 100_000,
            p99_ns: 1_000_000,
            max_ns: None,
        })
        .unwrap();
        let (med, p99, lo) = quantiles(&l, 200_000, 0.0);
        assert!((med / 100_000.0 - 1.0).abs() < 0.02, "median {med}");
        assert!((p99 / 1_000_000.0 - 1.0).abs() < 0.05, "p99 {p99}");
        assert!(lo >= l.min_ns());
    }

    #[test]
    fn cubic_matches_closed_form_quantile() {
        // P(L <= min + a / q³) = P(x >= q) = (1 - q) / (1 - clip)  →  median at x = (1 + clip) / 2
        let (min, a, clip) = (1_000, 500.0, 0.1);
        let l = Latency::new(LatencySpec::Cubic { min_ns: min, a_ns: a, clip }).unwrap();
        let (med, _, lo) = quantiles(&l, 100_000, 0.0);
        let x = (1.0 + clip) / 2.0;
        let want = min as f64 + a / (x * x * x);
        assert!((med / want - 1.0).abs() < 0.01, "median {med} vs {want}");
        assert!(lo >= l.min_ns());
    }

    #[test]
    fn empirical_bootstrap_frequencies() {
        let l = Latency::new(LatencySpec::Empirical { samples_ns: vec![10, 20, 20, 40] }).unwrap();
        let k = Key::new(5, 5);
        let n = 100_000u64;
        let c20 = (0..n).filter(|&i| l.sample(k.block(8, 1, i), 0.0) == 20).count() as f64 / n as f64;
        assert!((c20 - 0.5).abs() < 0.01, "share of 20 ns: {c20}");
    }

    #[test]
    fn load_term_is_zero_below_reference_and_linear_above() {
        let spec = LatencySpec::Load {
            base: Box::new(LatencySpec::Constant { ns: 1_000 }),
            kappa: 2.0,
            rate_ref_per_s: 10_000.0,
            cong_ns: 5_000.0,
        };
        let l = Latency::new(spec).unwrap();
        let b = [1, 2, 3, 4];
        assert_eq!(l.sample(b, 5_000.0), 1_000);
        assert_eq!(l.sample(b, 20_000.0), 1_000 + 10_000); // κ·(20k−10k)/10k·5 µs
        assert!(l.uses_load());
    }

    #[test]
    fn builtin_profiles_parse_and_are_ordered() {
        let med = |n: &str| match LatencyProfile::builtin(n).unwrap().entry {
            LatencySpec::Lognormal { median_ns, .. } => median_ns,
            _ => panic!("profiles use lognormal layers"),
        };
        assert!(med("colo_fast") < med("colo_typical") && med("colo_typical") < med("remote"));
        assert!(LatencyProfile::builtin("nope").is_err());
        assert!(Latency::new(LatencySpec::Lognormal { min_ns: 5, median_ns: 5, p99_ns: 9, max_ns: None }).is_err());
    }
}
