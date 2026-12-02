//! Run manifests (`reproducibility_protocol.md` §4), written as `manifest.json` next to the event log.
//!
//! * `config_sha256`: SHA-256 of the canonical JSON of the run configuration (sorted keys). Two runs with the same
//!   configuration share it: it is the idempotency key for merging results.
//! * `run_id`: a random UUID for this execution.
//! * `code`: commit, dirty flag and a SHA-256 over every source file of the build (from `build.rs`), so a run
//!   identifies its code even when it was not committed.
//! * `outputs`: every file with rows, bytes and SHA-256; `check_outputs` re-verifies them.

use crate::write::OutputFile;
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::io::Read;
use std::path::Path;

pub const FORMAT: &str = "mscl_v2.run_manifest/1";
pub const FILE: &str = "manifest.json";

fn hex(b: &[u8]) -> String {
    b.iter().map(|x| format!("{x:02x}")).collect()
}

pub fn sha256_bytes(b: &[u8]) -> String {
    hex(&Sha256::digest(b))
}

pub fn sha256_file(path: &Path) -> std::io::Result<String> {
    let mut f = std::fs::File::open(path)?;
    let mut h = Sha256::new();
    let mut buf = vec![0u8; 1 << 20];
    loop {
        let n = f.read(&mut buf)?;
        if n == 0 {
            break;
        }
        h.update(&buf[..n]);
    }
    Ok(hex(&h.finalize()))
}

/// Canonical JSON: serde_json's default map keeps keys sorted, so equal values give equal strings.
pub fn canonical(v: &Value) -> String {
    serde_json::to_string(v).expect("serialisable")
}

/// The code that produced the run (captured at build time).
pub fn code_info() -> Value {
    json!({
        "commit": env!("MSCL_GIT_COMMIT"),
        "dirty": env!("MSCL_GIT_DIRTY") == "true",
        "source_sha256": env!("MSCL_SOURCE_SHA256"),
        "rustc": env!("MSCL_RUSTC"),
        "target": env!("MSCL_TARGET"),
        "profile": env!("MSCL_PROFILE"),
        "version": env!("CARGO_PKG_VERSION"),
    })
}

fn read_trim(p: &str) -> Option<String> {
    std::fs::read_to_string(p).ok().map(|s| s.trim().to_string())
}

/// The machine that ran it.
pub fn env_info() -> Value {
    let cpu = std::fs::read_to_string("/proc/cpuinfo").ok().and_then(|s| {
        s.lines().find(|l| l.starts_with("model name")).map(|l| l.split(':').nth(1).unwrap_or("").trim().to_string())
    });
    let os = std::fs::read_to_string("/etc/os-release")
        .ok()
        .and_then(|s| s.lines().find(|l| l.starts_with("PRETTY_NAME=")).map(|l| l[12..].trim_matches('"').to_string()));
    json!({
        "host": read_trim("/proc/sys/kernel/hostname"),
        "cpu": cpu,
        "cpus": std::thread::available_parallelism().map(|n| n.get()).ok(),
        "os": os,
        "kernel": read_trim("/proc/sys/kernel/osrelease"),
    })
}

/// Random UUID (version 4) from the operating system's entropy source.
pub fn new_run_id() -> String {
    let mut b = [0u8; 16];
    let ok = std::fs::File::open("/dev/urandom").and_then(|mut f| f.read_exact(&mut b)).is_ok();
    if !ok {
        // fall back to time and process id; still unique enough to label one execution
        let t = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap_or_default();
        let h = Sha256::digest(format!("{}:{}", t.as_nanos(), std::process::id()));
        b.copy_from_slice(&h[..16]);
    }
    b[6] = (b[6] & 0x0f) | 0x40;
    b[8] = (b[8] & 0x3f) | 0x80;
    let h = hex(&b);
    format!("{}-{}-{}-{}-{}", &h[..8], &h[8..12], &h[12..16], &h[16..20], &h[20..])
}

/// Current UTC time as ISO 8601 (seconds).
pub fn now_iso() -> String {
    let s = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs() as i64).unwrap_or(0);
    let (days, rem) = (s.div_euclid(86_400), s.rem_euclid(86_400));
    // civil date from days since 1970-01-01 (H. Hinnant)
    let z = days + 719_468;
    let era = z.div_euclid(146_097);
    let doe = z - era * 146_097;
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    let y = yoe + era * 400 + i64::from(m <= 2);
    format!("{y:04}-{m:02}-{d:02}T{:02}:{:02}:{:02}Z", rem / 3600, rem % 3600 / 60, rem % 60)
}

/// What a run contributes to its manifest besides code and environment.
pub struct ManifestInput<'a> {
    pub config: &'a Value,
    pub outputs: &'a [OutputFile],
    pub event_log_sha256: Option<&'a str>,
    pub stats: &'a Value,
    /// Extra fields (e.g. `python`), merged at the top level.
    pub extra: Value,
}

/// Write `dir/manifest.json`; returns the manifest.
pub fn write_manifest(dir: &Path, inp: ManifestInput) -> Result<Value, String> {
    let mut m = json!({
        "format": FORMAT,
        "run_id": new_run_id(),
        "created": now_iso(),
        "config_sha256": sha256_bytes(canonical(inp.config).as_bytes()),
        "config": inp.config,
        "seeds": {"master": inp.config.get("seed"), "run": inp.config.get("run"), "streams": "default registry"},
        "mode": inp.config.get("mode").cloned().unwrap_or(Value::Null),
        "code": code_info(),
        "env": env_info(),
        "outputs": inp.outputs,
        "event_log_sha256": inp.event_log_sha256,
        "stats": inp.stats,
        "deviations": [],
    });
    if let Value::Object(extra) = inp.extra {
        for (k, v) in extra {
            m[k] = v;
        }
    }
    let path = dir.join(FILE);
    let text = serde_json::to_string_pretty(&m).map_err(|e| e.to_string())? + "\n";
    std::fs::write(&path, text).map_err(|e| format!("{}: {e}", path.display()))?;
    Ok(m)
}

pub fn read_manifest(dir: &Path) -> Result<Value, String> {
    let p = dir.join(FILE);
    let s = std::fs::read_to_string(&p).map_err(|e| format!("{}: {e}", p.display()))?;
    serde_json::from_str(&s).map_err(|e| e.to_string())
}

/// Re-hash every output listed in the manifest; Err lists the files that differ or are missing.
pub fn check_outputs(dir: &Path) -> Result<usize, String> {
    let m = read_manifest(dir)?;
    let outs: Vec<OutputFile> = serde_json::from_value(m["outputs"].clone()).map_err(|e| e.to_string())?;
    let mut bad = Vec::new();
    for o in &outs {
        match sha256_file(&dir.join(&o.path)) {
            Ok(h) if h == o.sha256 => {}
            Ok(_) => bad.push(format!("{}: SHA-256 differs", o.path)),
            Err(e) => bad.push(format!("{}: {e}", o.path)),
        }
    }
    if bad.is_empty() {
        Ok(outs.len())
    } else {
        Err(bad.join("; "))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn uuid_and_time_format() {
        let a = new_run_id();
        assert_eq!(a.len(), 36);
        assert_eq!(&a[14..15], "4");
        assert_ne!(a, new_run_id());
        let t = now_iso();
        assert!(t.len() == 20 && t.ends_with('Z') && t.starts_with("20"), "{t}");
    }

    #[test]
    fn canonical_json_sorts_keys() {
        let a: Value = serde_json::from_str(r#"{"b":1,"a":{"d":2,"c":3}}"#).unwrap();
        let b: Value = serde_json::from_str(r#"{"a":{"c":3,"d":2},"b":1}"#).unwrap();
        assert_eq!(canonical(&a), canonical(&b));
        assert_eq!(canonical(&a), r#"{"a":{"c":3,"d":2},"b":1}"#);
    }

    #[test]
    fn sha256_known_answer() {
        assert_eq!(sha256_bytes(b"abc"), "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad");
    }
}
