//! Build information for run manifests (`reproducibility_protocol.md` §4):
//! * MSCL_GIT_COMMIT / MSCL_GIT_DIRTY: HEAD of the repository and whether code paths differ from it;
//! * MSCL_SOURCE_SHA256: SHA-256 over every source file that goes into the build (crates, configs, manifests),
//!   so a run identifies its exact code even when it is not committed;
//! * MSCL_RUSTC, MSCL_TARGET, MSCL_PROFILE.

use std::path::{Path, PathBuf};
use std::process::Command;

fn git(root: &Path, args: &[&str]) -> Option<String> {
    let out = Command::new("git").arg("-C").arg(root).args(args).output().ok()?;
    out.status.success().then(|| String::from_utf8_lossy(&out.stdout).trim().to_string())
}

fn collect(dir: &Path, out: &mut Vec<PathBuf>) {
    let Ok(rd) = std::fs::read_dir(dir) else { return };
    for e in rd.flatten() {
        let p = e.path();
        if p.is_dir() {
            collect(&p, out);
        } else if matches!(p.extension().and_then(|x| x.to_str()), Some("rs" | "toml" | "json" | "lock")) {
            out.push(p);
        }
    }
}

fn sha256(data: &[u8]) -> [u8; 32] {
    use sha2::Digest;
    sha2::Sha256::digest(data).into()
}

fn main() {
    let manifest = PathBuf::from(std::env::var("CARGO_MANIFEST_DIR").unwrap());
    let root = manifest.join("../..").canonicalize().unwrap();
    for p in ["crates", "configs", "Cargo.toml", "Cargo.lock", ".git/HEAD", ".git/index"] {
        println!("cargo:rerun-if-changed={}", root.join(p).display());
    }

    let mut files = Vec::new();
    collect(&root.join("crates"), &mut files);
    collect(&root.join("configs"), &mut files);
    files.push(root.join("Cargo.toml"));
    files.push(root.join("Cargo.lock"));
    let mut rel: Vec<(String, PathBuf)> =
        files.into_iter().map(|p| (p.strip_prefix(&root).unwrap().to_string_lossy().into_owned(), p)).collect();
    rel.sort();
    let mut all = Vec::new();
    for (name, p) in &rel {
        all.extend_from_slice(name.as_bytes());
        all.push(0);
        all.extend_from_slice(&sha256(&std::fs::read(p).unwrap_or_default()));
    }
    let src: String = sha256(&all).iter().map(|b| format!("{b:02x}")).collect();

    let commit = git(&root, &["rev-parse", "HEAD"]).unwrap_or_else(|| "unknown".into());
    let dirty = git(
        &root,
        &["status", "--porcelain", "--", "crates", "configs", "python", "Cargo.toml", "Cargo.lock", "pyproject.toml"],
    )
    .map(|s| !s.is_empty())
    .unwrap_or(true);
    let rustc = std::env::var("RUSTC").unwrap_or_else(|_| "rustc".into());
    let rv = Command::new(rustc)
        .arg("--version")
        .output()
        .map(|o| String::from_utf8_lossy(&o.stdout).trim().to_string())
        .unwrap_or_default();

    println!("cargo:rustc-env=MSCL_GIT_COMMIT={commit}");
    println!("cargo:rustc-env=MSCL_GIT_DIRTY={dirty}");
    println!("cargo:rustc-env=MSCL_SOURCE_SHA256={src}");
    println!("cargo:rustc-env=MSCL_RUSTC={rv}");
    println!("cargo:rustc-env=MSCL_TARGET={}", std::env::var("TARGET").unwrap_or_default());
    println!("cargo:rustc-env=MSCL_PROFILE={}", std::env::var("PROFILE").unwrap_or_default());
}
