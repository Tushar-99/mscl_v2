//! Inspect and verify a run directory written by `ArrowRecorder` (+ `manifest.json`).
//!
//! Usage:
//!   mscl-log summary DIR   rows, bytes and bytes per row of each table; manifest identity
//!   mscl-log check DIR     re-hash every output listed in the manifest
//!   mscl-log verify DIR    replay the logged arrivals through the engine; compare with the logged events
//! Prints one JSON object; exit status 1 when a check fails.

use mscl_io::{manifest, read};
use std::path::Path;

fn main() {
    let a: Vec<String> = std::env::args().skip(1).collect();
    let (cmd, dir) = match a.as_slice() {
        [c, d] => (c.as_str(), Path::new(d)),
        _ => {
            eprintln!("usage: mscl-log summary|check|verify DIR");
            std::process::exit(2)
        }
    };
    let (out, ok) = match cmd {
        "summary" => {
            let m = manifest::read_manifest(dir).unwrap_or_else(|e| panic!("{e}"));
            let outs: Vec<serde_json::Value> = m["outputs"]
                .as_array()
                .cloned()
                .unwrap_or_default()
                .into_iter()
                .map(|o| {
                    let (r, b) = (o["rows"].as_f64().unwrap_or(0.0), o["bytes"].as_f64().unwrap_or(0.0));
                    serde_json::json!({"name": o["name"], "rows": o["rows"], "bytes": o["bytes"],
                        "bytes_per_row": if r > 0.0 { b / r } else { 0.0 }})
                })
                .collect();
            let v = serde_json::json!({"run_id": m["run_id"], "created": m["created"],
                "config_sha256": m["config_sha256"], "code": m["code"], "tables": outs});
            (v, true)
        }
        "check" => match manifest::check_outputs(dir) {
            Ok(n) => (serde_json::json!({"files_ok": n}), true),
            Err(e) => (serde_json::json!({"error": e}), false),
        },
        "verify" => {
            let v = read::verify_log(dir).unwrap_or_else(|e| panic!("{e}"));
            let ok = v.mismatches == 0;
            (serde_json::to_value(v).unwrap(), ok)
        }
        c => {
            eprintln!("unknown command {c}");
            std::process::exit(2)
        }
    };
    println!("{out}");
    if !ok {
        std::process::exit(1);
    }
}
