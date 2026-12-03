//! Background order flow (Stage 7, `order_flow_models.md`, `background_agents.md`).
//!
//! * `observe`: the flow observer, one implementation turning a real replay or a simulation into the event,
//!   order-lifetime and book-grid tables used by the estimators and the benchmark metrics;
//! * `tables`: their Arrow files;
//! * `m0`: the Poisson baseline M0 (B-POI);
//! * `m1`: the order-level queue-reactive baseline M1 (B-QR) with seasonality, cancellation C2, replace marks and
//!   hidden adds.
//!
//! The generators implement `mscl_kernel::Background`, so they read the true book (AS-05) and never reach
//! strategies.

pub mod m0;
pub mod m1;
pub mod observe;
pub mod tables;
