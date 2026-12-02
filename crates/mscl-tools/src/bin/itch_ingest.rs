//! Pipeline step 1 (T-D1): raw Nasdaq TotalView-ITCH 5.0 file → `OUT/<DATE>/<SYM>.arrow` per symbol, plus
//! `OUT/<DATE>/ingest.json` (raw file name, size and SHA-256; message counts by type; length errors; stock-directory
//! facts per symbol; output files with SHA-256; code and environment).
//!
//! Usage: itch-ingest RAW_FILE DATE OUT_DIR SYM [SYM ...]
//! The raw file is read once (gzip in pure Rust); the raw data stay read-only where they are.

use mscl_data::{ingest, RawFile};
use mscl_io::manifest;
use std::path::Path;
use std::time::Instant;

fn main() {
    let a: Vec<String> = std::env::args().skip(1).collect();
    if a.len() < 4 {
        eprintln!("usage: itch-ingest RAW_FILE DATE OUT_DIR SYM [SYM ...]");
        std::process::exit(2);
    }
    let (raw, date, out) = (Path::new(&a[0]), &a[1], Path::new(&a[2]).join(&a[1]));
    let syms: Vec<String> = a[3..].to_vec();
    if out.join("ingest.json").exists() {
        eprintln!("{} already ingested; refusing to overwrite", out.display());
        std::process::exit(1);
    }
    let t = Instant::now();
    let mut f = RawFile::open(raw).unwrap_or_else(|e| panic!("{}: {e}", raw.display()));
    let s = ingest::ingest(&mut f, &syms, &out, 65_536).unwrap_or_else(|e| panic!("{e}"));
    let (sha, size) = f.sha256();
    let m = serde_json::json!({
        "format": "mscl_v2.itch_ingest/1",
        "date": date,
        "raw": {"path": raw.display().to_string(), "bytes": size, "sha256": sha},
        "summary": s,
        "code": manifest::code_info(),
        "env": manifest::env_info(),
        "created": manifest::now_iso(),
        "seconds": t.elapsed().as_secs_f64(),
    });
    std::fs::write(out.join("ingest.json"), serde_json::to_string_pretty(&m).unwrap() + "\n").unwrap();
    println!(
        "{}",
        serde_json::json!({"date": date, "messages": m["summary"]["messages"], "symbols": m["summary"]["symbols"].as_object().map(|o| o.len()),
            "missing": m["summary"]["missing_symbols"], "length_errors": m["summary"]["length_errors"], "seconds": m["seconds"]})
    );
}
