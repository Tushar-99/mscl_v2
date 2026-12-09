//! Event logs and run manifests (`software_architecture.md` §5, `reproducibility_protocol.md` §4).
//!
//! * `write::ArrowRecorder`: a kernel `Recorder` that writes the run's event log as Arrow IPC files;
//! * `manifest`: `manifest.json` with configuration hash, code (commit, dirty flag, source hash), environment,
//!   outputs and their SHA-256;
//! * `read`: decoders back to the kernel's types, and `verify_log`, which replays the logged arrivals through the
//!   engine and compares the result with the logged events.
//!
//! Order ids: `arrivals` and `events` hold engine ids; `reports` holds what each strategy received, with public ids
//! (`mscl_md::PublicIds`, a keyed permutation of engine ids; `Sim::publisher().public_ids()` converts).

pub mod manifest;
pub mod names;
pub mod read;
pub mod write;

pub use write::{ArrowRecorder, IoOptions, OutputFile};

/// The tables of an event log, in file order.
pub const TABLES: [&str; 6] = ["arrivals", "events", "batches", "deliveries", "actions", "reports"];
