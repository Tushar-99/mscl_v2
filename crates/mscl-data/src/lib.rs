//! Data pipeline steps 1–5 for Nasdaq TotalView-ITCH 5.0 (`data_requirements.md` §3, task T-D1).
//!
//! * `itch`: message framing and field access;
//! * `ingest`: raw file → one Arrow table of messages per symbol (step 1);
//! * `replay`: those tables through the engine from the start of the feed: integrity (step 2), aggressor groups and
//!   trades (steps 3 and 5), book states and LOBSTER rows (step 4 / export);
//! * `export`: LOBSTER CSV files and the trades table;
//! * `source`: a kernel replay source over an ingested table (modes M1 / M2).

pub mod export;
pub mod ingest;
pub mod itch;
pub mod replay;
pub mod source;

use sha2::{Digest, Sha256};
use std::io::Read;

/// A reader that hashes everything read through it (SHA-256 of the raw file while it is decompressed).
pub struct HashingReader<R: Read> {
    inner: R,
    h: Sha256,
    pub bytes: u64,
}

impl<R: Read> HashingReader<R> {
    pub fn new(inner: R) -> Self {
        HashingReader { inner, h: Sha256::new(), bytes: 0 }
    }
    pub fn hex(&self) -> String {
        self.h.clone().finalize().iter().map(|b| format!("{b:02x}")).collect()
    }
}

impl<R: Read> Read for HashingReader<R> {
    fn read(&mut self, buf: &mut [u8]) -> std::io::Result<usize> {
        let n = self.inner.read(buf)?;
        self.h.update(&buf[..n]);
        self.bytes += n as u64;
        Ok(n)
    }
}

/// Open a raw ITCH file (`.gz`, possibly multi-member, or uncompressed). The SHA-256 is of the file as stored:
/// read it with `RawFile::sha256` after the stream is consumed.
pub struct RawFile {
    dec: Box<dyn Read>,
    hash: std::rc::Rc<std::cell::RefCell<HashingReader<std::io::BufReader<std::fs::File>>>>,
}

struct Shared(std::rc::Rc<std::cell::RefCell<HashingReader<std::io::BufReader<std::fs::File>>>>);

impl Read for Shared {
    fn read(&mut self, buf: &mut [u8]) -> std::io::Result<usize> {
        self.0.borrow_mut().read(buf)
    }
}

impl RawFile {
    pub fn open(path: &std::path::Path) -> std::io::Result<Self> {
        let f = std::io::BufReader::with_capacity(1 << 22, std::fs::File::open(path)?);
        let hash = std::rc::Rc::new(std::cell::RefCell::new(HashingReader::new(f)));
        let src = Shared(hash.clone());
        let dec: Box<dyn Read> = if path.extension().is_some_and(|e| e == "gz") {
            Box::new(std::io::BufReader::with_capacity(1 << 22, flate2::read::MultiGzDecoder::new(src)))
        } else {
            Box::new(src)
        };
        Ok(RawFile { dec, hash })
    }
    /// SHA-256 and size of the stored file bytes read so far (the whole file once the stream is consumed).
    pub fn sha256(&self) -> (String, u64) {
        let h = self.hash.borrow();
        (h.hex(), h.bytes)
    }
}

impl Read for RawFile {
    fn read(&mut self, buf: &mut [u8]) -> std::io::Result<usize> {
        self.dec.read(buf)
    }
}
