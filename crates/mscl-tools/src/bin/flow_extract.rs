//! Flow tables of one real symbol-day (Stage 7): replay the ingested ITCH table from the feed start through the
//! engine (pure replay) and record it with the flow observer, the same code that records simulations.
//!
//! Usage: flow-extract DAY_DIR SYM OUT_DIR
//! Writes OUT_DIR/<SYM>.{flow,orders,grid}.arrow and OUT_DIR/<SYM>.flow.json (configuration, counts, exposure over
//! 09:45–15:45, input table SHA-256); prints one JSON line. Exit status 1 when the replay or the observer reports an
//! inconsistency.

use mscl_data::source::ItchSource;
use mscl_data::RawFile;
use mscl_engine::Engine;
use mscl_flow::observe::{FlowObserver, ObsConfig};
use mscl_flow::tables::{write_summary, ArrowSink};
use mscl_kernel::{ReplayItem, ReplaySource};
use mscl_profile::Profile;
use std::path::PathBuf;
use std::time::Instant;

fn main() {
    let a: Vec<String> = std::env::args().skip(1).collect();
    if a.len() != 3 {
        eprintln!("usage: flow-extract DAY_DIR SYM OUT_DIR");
        std::process::exit(2);
    }
    let (day, sym, out) = (PathBuf::from(&a[0]), a[1].clone(), PathBuf::from(&a[2]));
    let date = day.file_name().unwrap().to_string_lossy().into_owned();
    let table = day.join(format!("{sym}.arrow"));
    let t = Instant::now();
    let sha = {
        let mut r = RawFile::open(&table).unwrap_or_else(|e| panic!("{}: {e}", table.display()));
        std::io::copy(&mut r, &mut std::io::sink()).unwrap();
        r.sha256()
    };
    let profile = Profile::nasdaq_equity();
    let mut src = ItchSource::open(&table, None).unwrap_or_else(|e| panic!("{e}"));
    let mut eng = Engine::new(profile.clone());
    let stem = out.join(&sym);
    let mut obs = FlowObserver::new(profile, ObsConfig::default(), ArrowSink::create(&stem).unwrap());
    let mut last = 0;
    while let Some((ts, it)) = src.next_item() {
        let evs = match &it {
            ReplayItem::Msg(m) => eng.replay(ts, m),
            ReplayItem::Inbound(m) => eng.process(ts, m),
        };
        obs.on_events(evs);
        last = ts;
    }
    obs.finish(last + 1);
    let mut summary = obs.summary();
    let clean = obs.counts.anomalies == 0
        && src.unknown_refs == 0
        && src.error.is_none()
        && eng.stats.replay_anomalies + eng.stats.seed_orders == 0;
    obs.into_sink().finish().unwrap();
    let extra = serde_json::json!({
        "symbol": sym, "date": date, "source": "real", "clean": clean,
        "input": {"path": table.display().to_string(), "sha256": sha.0, "bytes": sha.1},
        "replay": {"unknown_refs": src.unknown_refs, "error": src.error, "replay_anomalies": eng.stats.replay_anomalies,
                   "seed_orders": eng.stats.seed_orders, "last_ts": last},
        "seconds": t.elapsed().as_secs_f64(),
    });
    summary.as_object_mut().unwrap().extend(extra.as_object().unwrap().clone());
    write_summary(&stem, &summary).unwrap();
    let mut line = summary.clone();
    line.as_object_mut().unwrap().remove("exposure");
    println!("{line}");
    if !clean {
        std::process::exit(1);
    }
}
