//! Event-log tests IO-1…IO-6 (`reports/stage6_increment4.md`).

use mscl_core::*;
use mscl_io::manifest::{self, ManifestInput};
use mscl_io::read::{self, ArrivalRec, Arrived};
use mscl_io::{ArrowRecorder, IoOptions};
use mscl_kernel::latency::LatencyProfile;
use mscl_kernel::rng::streams;
use mscl_kernel::testkit::{ChaosAgent, PoissonNoise};
use mscl_kernel::*;
use mscl_profile::Profile;
use serde_json::json;
use std::cell::RefCell;
use std::path::{Path, PathBuf};
use std::rc::Rc;

const T0: TsNs = 34_200_000_000_000;
const SEC: TsNs = 1_000_000_000;
const CENTER: Price = 1_000_000;

fn scratch(name: &str) -> PathBuf {
    let d = Path::new(env!("CARGO_TARGET_TMPDIR")).join("mscl_io_tests").join(name);
    let _ = std::fs::remove_dir_all(&d);
    d
}

/// Everything the kernel tells a recorder, in memory.
#[derive(Default)]
struct Tape {
    arrivals: Vec<ArrivalRec>,
    events: Vec<(u64, Envelope)>,
    batches: Vec<(u64, TsNs, u64, u32)>,
    deliveries: Vec<(OwnerId, TsNs, TsNs, DeliveryKind, u32)>,
    actions: Vec<read::ActionRec>,
    reports: Vec<(OwnerId, TsNs, ExecReport)>,
}

impl Recorder for Tape {
    fn arrival(&mut self, t: TsNs, src: u32, msg: &Inbound) {
        let arrival = self.arrivals.len() as u64;
        self.arrivals.push(ArrivalRec { arrival, t, src, msg: Arrived::Inbound(msg.clone()) });
    }
    fn engine(&mut self, evs: &[Envelope]) {
        let a = self.arrivals.len() as u64 - 1;
        self.events.extend(evs.iter().map(|e| (a, e.clone())));
    }
    fn md_batch(&mut self, b: &Batch, _book: &PublicBook) {
        self.batches.push((b.id, b.ts, self.arrivals.len() as u64 - 1, b.mbo.len() as u32));
    }
    fn delivery(&mut self, owner: OwnerId, t: TsNs, engine_ts: TsNs, kind: DeliveryKind, n: usize) {
        self.deliveries.push((owner, t, engine_ts, kind, n as u32));
    }
    fn action(&mut self, owner: OwnerId, t_local: TsNs, t_sent: TsNs, t_arrive: TsNs, a: &Action) {
        self.actions.push(read::ActionRec { owner, t_local, t_sent, t_arrive, action: a.clone() });
    }
    fn reports(&mut self, owner: OwnerId, t: TsNs, reps: &[ExecReport]) {
        self.reports.extend(reps.iter().map(|r| (owner, t, r.clone())));
    }
}

fn new_order(id: OrderId, side: Side, price: Option<Price>, qty: Qty) -> NewOrder {
    NewOrder {
        id,
        owner: BACKGROUND_OWNER,
        side,
        ord_type: if price.is_some() { OrdType::Limit } else { OrdType::Market },
        price,
        qty,
        display: None,
        tif: Tif::Day,
        post_only: false,
        non_displayed: false,
        elo: false,
        stp: None,
    }
}

/// Scripted messages covering every arrival type and the optional fields.
fn script() -> Vec<TimedInbound> {
    let s = |ts, msg| TimedInbound { ts: T0 + ts, msg };
    vec![
        s(
            1_000,
            Inbound::New(NewOrder { elo: true, display: Some(30), ..new_order(1, Side::Buy, Some(CENTER - 500), 100) }),
        ),
        s(
            2_000,
            Inbound::New(NewOrder {
                non_displayed: true,
                stp: Some(7),
                ..new_order(2, Side::Sell, Some(CENTER + 900), 50)
            }),
        ),
        s(3_000, Inbound::New(new_order(3, Side::Buy, None, 10))),
        s(4_000, Inbound::ModifyQtyDown { owner: BACKGROUND_OWNER, id: 1, qty: 60 }),
        s(5_000, Inbound::Replace { owner: BACKGROUND_OWNER, id: 1, new_id: 4, price: CENTER - 600, qty: 80 }),
        s(6_000, Inbound::MassCancel { owner: BACKGROUND_OWNER, side: Some(Side::Sell) }),
        s(7_000, Inbound::MassCancel { owner: BACKGROUND_OWNER, side: None }),
        s(SEC / 2, Inbound::SetBand { lo: Some(CENTER / 2), hi: Some(CENTER * 2) }),
        s(SEC, Inbound::Session { cmd: SessionCmd::Halt }),
        s(SEC + 30_000_000, Inbound::Session { cmd: SessionCmd::Resume }),
        s(2 * SEC, Inbound::SetBand { lo: None, hi: None }),
    ]
}

struct Run {
    tape: Rc<RefCell<Tape>>,
    stats: KernelStats,
    hash: String,
}

fn run(dir: &Path, seed: u64, seconds: TsNs, opts: IoOptions, profile: Profile) -> Run {
    let mut sim = Sim::new(profile.clone(), SimConfig { seed, run: 1, start_ns: T0, first_order_id: 1000 });
    let k = sim.key();
    sim.add_background(Box::new(PoissonNoise::new(
        k.stream(streams::LA_ARRIVALS, 0),
        k.stream(streams::LA_MARKS, 0),
        8_000.0,
        CENTER,
    )));
    let subs = [Subscription::Mbo, Subscription::L1, Subscription::Snapshot { depth: 3, every_ns: 2_000_000 }];
    let lats = ["colo_fast", "colo_typical", "remote"];
    for (sub, lat) in subs.iter().zip(lats) {
        let a = ChaosAgent::new(1_000_000.0, CENTER, 100, 0.3, false);
        sim.add_agent(Box::new(a), AgentCfg { latency: LatencyProfile::builtin(lat).unwrap(), sub: *sub });
    }
    sim.add_script(script());
    let tape = Rc::new(RefCell::new(Tape::default()));
    let arrow = Rc::new(RefCell::new(ArrowRecorder::create(dir, opts).unwrap()));
    let hash = Rc::new(RefCell::new(HashRecorder::default()));
    sim.set_recorder(Box::new(Fanout(vec![Box::new(tape.clone()), Box::new(arrow.clone()), Box::new(hash.clone())])));
    sim.run_until(T0 + seconds * SEC);
    sim.finish();
    let outputs = arrow.borrow_mut().finish().unwrap();
    let config = json!({"seed": seed, "run": 1, "start_ns": T0, "profile": profile, "test": "mscl-io"});
    let h = hash.borrow().hex();
    let stats = serde_json::to_value(&sim.stats).unwrap();
    manifest::write_manifest(
        dir,
        ManifestInput {
            config: &config,
            outputs: &outputs,
            event_log_sha256: Some(&h),
            stats: &stats,
            extra: json!({}),
        },
    )
    .unwrap();
    Run { tape, stats: sim.stats.clone(), hash: h }
}

/// IO-1: every table decodes back to exactly what the kernel reported (many small record batches).
#[test]
fn io01_round_trip_all_tables() {
    let dir = scratch("io01");
    let r = run(&dir, 2026, 6, IoOptions { batch_rows: 1_000, compress: true }, Profile::nasdaq_equity());
    let t = r.tape.borrow();
    assert!(t.arrivals.len() > 50_000 && t.reports.len() > 10_000 && t.batches.len() > 10_000, "too little traffic");
    // every arrival type and both MassCancel forms occurred
    for k in ["New", "Cancel", "ModifyQtyDown", "Replace", "MassCancel", "Session", "SetBand"] {
        assert!(
            t.arrivals.iter().any(|a| matches!(&a.msg, Arrived::Inbound(m) if format!("{m:?}").starts_with(k))),
            "no {k} arrival"
        );
    }
    assert_eq!(read::arrivals(&dir).unwrap(), t.arrivals);
    assert_eq!(read::events(&dir).unwrap(), t.events);
    assert_eq!(read::batches(&dir).unwrap(), t.batches);
    assert_eq!(read::deliveries(&dir).unwrap(), t.deliveries);
    assert_eq!(read::actions(&dir).unwrap(), t.actions);
    assert_eq!(read::reports(&dir).unwrap(), t.reports);
    assert_eq!(r.stats.arrivals as usize, t.arrivals.len());
    // more than one record batch per large table
    assert!(read::read_table(&dir, "events").unwrap().len() > 10);
}

/// IO-2: replaying the logged arrivals through the engine reproduces every logged event; a wrong profile in the
/// manifest is detected (negative control).
#[test]
fn io02_verify_log_and_control() {
    let dir = scratch("io02");
    run(&dir, 7, 4, IoOptions::default(), Profile::nasdaq_equity());
    let v = read::verify_log(&dir).unwrap();
    assert!(v.events > 100_000, "{v:?}");
    assert_eq!(v.mismatches, 0, "{v:?}");
    // control: the same log checked against a profile with a lower maximum order size
    let mut m = manifest::read_manifest(&dir).unwrap();
    m["config"]["profile"]["max_order_qty"] = json!(100);
    std::fs::write(dir.join("manifest.json"), serde_json::to_string(&m).unwrap()).unwrap();
    let v2 = read::verify_log(&dir).unwrap();
    assert!(v2.mismatches > 0, "wrong profile not detected: {v2:?}");
}

/// IO-3: the manifest lists every output with a correct SHA-256; a changed byte is detected.
#[test]
fn io03_manifest_outputs_and_tamper_detection() {
    let dir = scratch("io03");
    let r = run(&dir, 3, 2, IoOptions::default(), Profile::nasdaq_equity());
    let m = manifest::read_manifest(&dir).unwrap();
    assert_eq!(m["format"], manifest::FORMAT);
    assert_eq!(m["event_log_sha256"], r.hash.as_str());
    assert_eq!(manifest::check_outputs(&dir).unwrap(), mscl_io::TABLES.len());
    let code = &m["code"];
    assert_eq!(code["source_sha256"].as_str().unwrap().len(), 64);
    let head = std::process::Command::new("git")
        .args(["-C", env!("CARGO_MANIFEST_DIR"), "rev-parse", "HEAD"])
        .output()
        .map(|o| String::from_utf8_lossy(&o.stdout).trim().to_string())
        .unwrap();
    assert_eq!(code["commit"].as_str().unwrap(), head);
    assert!(m["env"]["cpu"].is_string() && m["run_id"].as_str().unwrap().len() == 36);
    // tamper with one byte of the events file
    let p = dir.join("events.arrow");
    let mut b = std::fs::read(&p).unwrap();
    let i = b.len() / 2;
    b[i] ^= 0xff;
    std::fs::write(&p, b).unwrap();
    let err = manifest::check_outputs(&dir).unwrap_err();
    assert!(err.contains("events.arrow"), "{err}");
}

/// IO-4: the log files are a deterministic function of (seed, run): byte-identical across runs; config hash too.
#[test]
fn io04_byte_identical_logs() {
    let (a, b, c) = (scratch("io04a"), scratch("io04b"), scratch("io04c"));
    for (d, seed) in [(&a, 11), (&b, 11), (&c, 12)] {
        run(d, seed, 2, IoOptions::default(), Profile::nasdaq_equity());
    }
    let ma = manifest::read_manifest(&a).unwrap();
    let mb = manifest::read_manifest(&b).unwrap();
    let mc = manifest::read_manifest(&c).unwrap();
    assert_eq!(ma["outputs"], mb["outputs"]);
    assert_eq!(ma["config_sha256"], mb["config_sha256"]);
    assert_ne!(ma["run_id"], mb["run_id"]);
    assert_ne!(ma["outputs"], mc["outputs"]);
    assert_ne!(ma["config_sha256"], mc["config_sha256"]);
}

/// IO-5: uncompressed logs decode to the same records; compression saves space.
#[test]
fn io05_compression_is_transparent() {
    let (a, b) = (scratch("io05a"), scratch("io05b"));
    run(&a, 5, 2, IoOptions::default(), Profile::nasdaq_equity());
    run(&b, 5, 2, IoOptions { compress: false, ..IoOptions::default() }, Profile::nasdaq_equity());
    assert_eq!(read::events(&a).unwrap(), read::events(&b).unwrap());
    assert_eq!(read::arrivals(&a).unwrap(), read::arrivals(&b).unwrap());
    let size = |d: &Path| std::fs::metadata(d.join("events.arrow")).unwrap().len();
    assert!(size(&a) * 2 < size(&b), "compressed {} vs plain {}", size(&a), size(&b));
}

/// IO-6: runs are never overwritten.
#[test]
fn io06_refuses_non_empty_directory() {
    let dir = scratch("io06");
    run(&dir, 1, 1, IoOptions::default(), Profile::nasdaq_equity());
    let e = ArrowRecorder::create(&dir, IoOptions::default()).err().unwrap();
    assert!(e.contains("refusing to overwrite"), "{e}");
}
