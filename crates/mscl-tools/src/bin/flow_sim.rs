//! Closed-loop background-flow run (Stage 7, design D-W / D-D of `benchmark_design.md`): the real day builds the
//! book until T0 (warm start; the real stream stops there), then the background model generates the flow until T1.
//! The flow observer records the whole stream, so the simulated part (T0…T1) is measured with the same code as
//! the real day (`flow-extract`).
//!
//! Usage: flow-sim DAY_DIR SYM --model m0|m1|m2|m3 --params PARAMS.json --from T0 --to T1 --seed N [--run R]
//!        [--agents AGENTS.json] [--hash] --out STEM
//! `--agents`: the agent layers L-B (metaorder executors) and L-C (market makers) of `background_agents.md`, acting
//! from T0 through the engine beside the background (`mscl_agents::AgentsConfig`); their statistics go to the summary.
//! `--hash`: also keep the kernel's event-log hash (`log_sha256` in the summary), which a Python run built the same way
//! (`mscl_v2.scenario.closed_loop`) must reproduce (Stage 8 increment 3, twin test).
//! T0 / T1 in ns since midnight or as HH:MM. Writes STEM.{flow,orders,grid}.arrow and STEM.flow.json (exposure over
//! T0…T1, model statistics, kernel and engine statistics, the parameter file's SHA-256).

use mscl_data::source::ItchSource;
use mscl_data::RawFile;
use mscl_flow::m0::{M0Params, M0};
use mscl_flow::m1::{M1Params, M1};
use mscl_flow::observe::{FlowObserver, ObsConfig};
use mscl_flow::tables::{write_summary, ArrowSink};
use mscl_kernel::rng::{streams, Key};
use mscl_kernel::{Fanout, HashRecorder, Recorder, Sim, SimConfig};
use mscl_profile::Profile;
use std::cell::RefCell;
use std::path::{Path, PathBuf};
use std::rc::Rc;
use std::time::Instant;

fn parse_t(s: &str) -> i64 {
    if let Some((h, m)) = s.split_once(':') {
        (h.parse::<i64>().unwrap() * 3600 + m.parse::<i64>().unwrap() * 60) * 1_000_000_000
    } else {
        s.parse().unwrap()
    }
}

fn sha(p: &Path) -> String {
    let mut r = RawFile::open(p).unwrap_or_else(|e| panic!("{}: {e}", p.display()));
    std::io::copy(&mut r, &mut std::io::sink()).unwrap();
    r.sha256().0
}

fn main() {
    let a: Vec<String> = std::env::args().skip(1).collect();
    let opt = |k: &str| a.iter().position(|x| x == k).map(|i| a[i + 1].clone());
    let need = |k: &str| opt(k).unwrap_or_else(|| panic!("missing {k}"));
    if a.len() < 2 {
        eprintln!(
            "usage: flow-sim DAY_DIR SYM --model m0|m1|m2|m3 --params P.json --from T0 --to T1 --seed N [--run R] [--agents A.json] [--hash] --out STEM"
        );
        std::process::exit(2);
    }
    let (day, sym) = (PathBuf::from(&a[0]), a[1].clone());
    let model = need("--model");
    let params_path = PathBuf::from(need("--params"));
    let (t0, t1) = (parse_t(&need("--from")), parse_t(&need("--to")));
    let seed: u64 = need("--seed").parse().unwrap();
    let run: u64 = opt("--run").map_or(0, |r| r.parse().unwrap());
    let stem = PathBuf::from(need("--out"));
    assert!(t1 > t0, "--to must be after --from");
    let t = Instant::now();
    let table = day.join(format!("{sym}.arrow"));
    let profile = Profile::nasdaq_equity();
    let mut sim = Sim::new(profile.clone(), SimConfig { seed, run, start_ns: 0, first_order_id: 1 });
    sim.add_replay(Box::new(ItchSource::open(&table, Some(t0 - 1)).unwrap_or_else(|e| panic!("{e}"))));
    sim.set_warm_start(t0);
    let key = Key::new(seed, run);
    let text = std::fs::read_to_string(&params_path).unwrap();
    let bad = |e: serde_json::Error| -> ! { panic!("{}: {e}", params_path.display()) };
    // model statistics, read after the run
    let stats: Box<dyn Fn() -> serde_json::Value> = match model.as_str() {
        "m0" => {
            let p: M0Params = serde_json::from_str(&text).unwrap_or_else(|e| bad(e));
            let g = M0::new(p, key.stream(streams::LA_ARRIVALS, 0), key.stream(streams::LA_MARKS, 0)).unwrap();
            let s = g.stats.clone();
            sim.add_background(Box::new(g));
            Box::new(move || serde_json::to_value(&*s.borrow()).unwrap())
        }
        // M2 and M3 are the M1 generator with optional parameter blocks; the name must match the blocks present
        "m1" | "m2" | "m3" => {
            let p: M1Params = serde_json::from_str(&text).unwrap_or_else(|e| bad(e));
            let blocks = (p.cancel.best.is_some(), p.hawkes.is_some());
            let expect = match model.as_str() {
                "m1" => (false, false),
                "m2" => (true, false),
                _ => (true, true),
            };
            assert!(
                blocks == expect,
                "{}: --model {model} but (at-best hazard, excitation) present = {blocks:?}",
                params_path.display()
            );
            let g = M1::new(
                p,
                profile.clone(),
                key.stream(streams::LA_ARRIVALS, 0),
                key.stream(streams::LA_MARKS, 0),
                key.stream(streams::LA_MARKS, 1),
                key.stream(streams::LA_MARKS, 2),
                [key.stream(streams::LA_MARKS, 3), key.stream(streams::LA_MARKS, 4)],
            )
            .unwrap_or_else(|e| panic!("{}: {e}", params_path.display()));
            let s = g.stats.clone();
            sim.add_background(Box::new(g));
            Box::new(move || serde_json::to_value(&*s.borrow()).unwrap())
        }
        m => panic!("unknown model {m}"),
    };
    let agents_path = opt("--agents").map(PathBuf::from);
    let agents = agents_path.as_ref().map(|p| {
        let c: mscl_agents::AgentsConfig = serde_json::from_str(&std::fs::read_to_string(p).unwrap())
            .unwrap_or_else(|e| panic!("{}: {e}", p.display()));
        mscl_agents::install(&c, &mut sim).unwrap_or_else(|e| panic!("{}: {e}", p.display()))
    });
    let cfg = ObsConfig { acc_from: t0, acc_to: t1, ..ObsConfig::default() };
    let obs = Rc::new(RefCell::new(FlowObserver::new(profile, cfg, ArrowSink::create(&stem).unwrap())));
    let hash = a.iter().any(|x| x == "--hash").then(|| Rc::new(RefCell::new(HashRecorder::default())));
    match &hash {
        Some(h) => {
            let recs: Vec<Box<dyn Recorder>> = vec![Box::new(obs.clone()), Box::new(h.clone())];
            sim.set_recorder(Box::new(Fanout(recs)))
        }
        None => sim.set_recorder(Box::new(obs.clone())),
    }
    sim.run_until(t1);
    sim.finish();
    sim.engine().check_invariants().unwrap();
    let kstats = serde_json::to_value(&sim.stats).unwrap();
    let estats = serde_json::to_value(&sim.engine().stats).unwrap();
    drop(sim);
    let mut obs = Rc::try_unwrap(obs).ok().expect("recorder released").into_inner();
    obs.finish(t1);
    let clean = obs.counts.anomalies == 0;
    let mut summary = obs.summary();
    obs.into_sink().finish().unwrap();
    let date = day.file_name().unwrap().to_string_lossy().into_owned();
    let extra = serde_json::json!({
        "symbol": sym, "date": date, "source": "sim", "model": model, "clean": clean,
        "seed": seed, "run": run, "from": t0, "to": t1,
        "params": {"path": params_path.display().to_string(), "sha256": sha(&params_path)},
        "input": {"path": table.display().to_string(), "sha256": sha(&table)},
        "model_stats": stats(), "kernel": kstats, "engine": estats,
        "agents": agents.as_ref().map(|a| a.summary()),
        "agents_config": agents_path.as_ref().map(|p| serde_json::json!({"path": p.display().to_string(), "sha256": sha(p)})),
        "seconds": t.elapsed().as_secs_f64(),
        "log_sha256": hash.as_ref().map(|h| h.borrow().hex()),
    });
    summary.as_object_mut().unwrap().extend(extra.as_object().unwrap().clone());
    write_summary(&stem, &summary).unwrap();
    let mut line = summary.clone();
    for k in ["exposure", "kernel", "engine"] {
        line.as_object_mut().unwrap().remove(k);
    }
    println!("{line}");
    if !clean {
        std::process::exit(1);
    }
}
