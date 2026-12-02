//! Replay tests on real data (R-1…R-3): Nasdaq ITCH 30 Dec 2019, ingested with `itch-ingest` into
//! `data/nasdaq/itch/2019-12-30/` (licensed data, not in git). Each test is skipped when its file is absent.

use mscl_core::*;
use mscl_data::source::ItchSource;
use mscl_engine::{Engine, ReplayMsg};
use mscl_io::manifest::{self, ManifestInput};
use mscl_io::{read, ArrowRecorder, IoOptions};
use mscl_kernel::latency::LatencyProfile;
use mscl_kernel::testkit::{digest_hash, AuditRecorder, ChaosAgent};
use mscl_kernel::*;
use mscl_profile::Profile;
use std::cell::RefCell;
use std::path::{Path, PathBuf};
use std::rc::Rc;

const OPEN: TsNs = 34_200_000_000_000;
const MIN: TsNs = 60_000_000_000;

fn day_file(sym: &str) -> Option<PathBuf> {
    let p =
        Path::new(env!("CARGO_MANIFEST_DIR")).join("../../data/nasdaq/itch/2019-12-30").join(format!("{sym}.arrow"));
    if p.exists() {
        Some(p)
    } else {
        eprintln!("skipped: {} not found", p.display());
        None
    }
}

fn items(path: &Path) -> Vec<(TsNs, ReplayItem)> {
    let mut s = ItchSource::open(path, None).unwrap();
    let mut v = Vec::new();
    while let Some(x) = s.next_item() {
        v.push(x);
    }
    assert_eq!(s.unknown_refs, 0);
    assert!(s.error.is_none());
    v
}

#[derive(Default)]
struct Events(Vec<Envelope>);
impl Recorder for Events {
    fn engine(&mut self, evs: &[Envelope]) {
        self.0.extend_from_slice(evs);
    }
}

/// R-1: a real day through the kernel (no strategies) gives exactly the engine's pure-replay output.
#[test]
fn r01_kernel_replay_equals_pure_replay() {
    let Some(f) = day_file("AMD") else { return };
    let mut direct = Engine::new(Profile::nasdaq_equity());
    let mut want = Vec::new();
    for (ts, it) in items(&f) {
        match it {
            ReplayItem::Msg(m) => want.extend_from_slice(direct.replay(ts, &m)),
            ReplayItem::Inbound(m) => want.extend_from_slice(direct.process(ts, &m)),
        }
    }
    assert_eq!(direct.stats.seed_orders + direct.stats.replay_anomalies, 0);
    let mut sim = Sim::new(Profile::nasdaq_equity(), SimConfig::default());
    sim.add_replay(Box::new(ItchSource::open(&f, None).unwrap()));
    let rec = Rc::new(RefCell::new(Events::default()));
    sim.set_recorder(Box::new(rec.clone()));
    sim.run_until(TsNs::MAX);
    assert!(want.len() > 1_000_000);
    assert_eq!(rec.borrow().0, want);
    assert_eq!(sim.engine().stats.replay_anomalies, 0);
}

/// R-2: warm start at 09:30 on a real day; four strategies trade through M2 for 30 minutes. Every view equals
/// the publisher's after the same feed batch (including the Glimpse), the book stays valid, and the logged run
/// verifies.
#[test]
fn r02_warm_start_m2_views_and_log() {
    let Some(f) = day_file("PEP") else { return };
    let mut sim = Sim::new(Profile::nasdaq_equity(), SimConfig { seed: 3, run: 1, start_ns: 0, first_order_id: 1 });
    sim.add_replay(Box::new(ItchSource::open(&f, Some(OPEN + 30 * MIN)).unwrap()));
    sim.set_warm_start(OPEN);
    let subs = [
        Subscription::Mbo,
        Subscription::Mbp { depth: 5 },
        Subscription::L1,
        Subscription::Snapshot { depth: 3, every_ns: 50_000_000 },
    ];
    let mut logs = Vec::new();
    for (k, sub) in subs.iter().enumerate() {
        let a = ChaosAgent::new(20_000_000.0, 1_370_000, 100, 0.05, true);
        logs.push((*sub, a.log.clone()));
        let lat = ["colo_fast", "colo_typical", "remote", "colo_typical"][k];
        sim.add_agent(Box::new(a), AgentCfg { latency: LatencyProfile::builtin(lat).unwrap(), sub: *sub });
    }
    let mut au = AuditRecorder::new((1..=4).zip(subs).collect());
    au.skip_warm = true;
    let audit = Rc::new(RefCell::new(au));
    let dir = Path::new(env!("CARGO_TARGET_TMPDIR")).join("replay_real_r02");
    let _ = std::fs::remove_dir_all(&dir);
    let arrow = Rc::new(RefCell::new(ArrowRecorder::create(&dir, IoOptions::default()).unwrap()));
    sim.set_recorder(Box::new(Fanout(vec![Box::new(audit.clone()), Box::new(arrow.clone())])));
    sim.run_until(OPEN + 30 * MIN);
    sim.finish();
    sim.engine().check_invariants().unwrap();
    let st = &sim.engine().stats;
    assert!(st.m2_redirected_qty + st.m2_crossing_qty > 0, "no M2 interaction: {st:?}");
    let a = audit.borrow();
    for (k, (sub, log)) in logs.iter().enumerate() {
        let l = log.borrow();
        assert!(l.violations.is_empty(), "{sub:?}: {:?}", &l.violations[..1]);
        let owner = k as OwnerId + 1;
        let mut checked = 0;
        for (seq, has_snap, d) in &l.views {
            if matches!(sub, Subscription::Snapshot { .. }) && !has_snap {
                continue;
            }
            assert_eq!(a.expected.get(&(owner, *seq)), Some(&digest_hash(d)), "{sub:?} feed batch {seq}");
            checked += 1;
        }
        assert!(checked > 100, "{sub:?}: {checked} views");
        assert!(l.fills > 0, "{sub:?} never filled");
    }
    // the logged run (warm phase included) replays exactly through the engine
    let outs = arrow.borrow_mut().finish().unwrap();
    let cfg = serde_json::json!({"profile": Profile::nasdaq_equity(), "test": "r02"});
    manifest::write_manifest(
        &dir,
        ManifestInput {
            config: &cfg,
            outputs: &outs,
            event_log_sha256: None,
            stats: &serde_json::json!({}),
            extra: serde_json::json!({}),
        },
    )
    .unwrap();
    let v = read::verify_log(&dir).unwrap();
    assert_eq!(v.mismatches, 0, "{v:?}");
    assert!(read::deliveries(&dir).unwrap().iter().any(|d| matches!(d.3, DeliveryKind::Glimpse { .. })));
    eprintln!("r02: {v:?}; engine {st:?}");
}

/// Independent exact-queue tracker (variant *exact*), as in the engine's M2 tests.
fn tracker(s: &[(TsNs, ReplayMsg)], i0: usize, side: Side, p: Price, q0: Qty) -> Vec<(usize, Qty)> {
    let mut rem = q0;
    let mut after = std::collections::HashSet::new();
    let mut out = Vec::new();
    for (k, (_, m)) in s.iter().enumerate().skip(i0) {
        if rem == 0 {
            break;
        }
        let f = match *m {
            ReplayMsg::Add { id, side: s2, price, .. } if s2 == side && price == p => {
                after.insert(id);
                0
            }
            ReplayMsg::Add { side: s2, price, qty, .. } if s2 != side && s2.crosses(price, p) => qty,
            ReplayMsg::Execute { id, side: s2, price, qty } if s2 == side && price == p && after.contains(&id) => qty,
            ReplayMsg::Execute { side: s2, price, qty, .. } if s2 == side && side.better(p, price) => qty,
            _ => 0,
        };
        if f > 0 {
            let x = f.min(rem);
            rem -= x;
            out.push((k, x));
        }
    }
    out
}

/// R-3: on a real day, a single resting simulated order gets exactly the exact-queue reference's fills.
#[test]
fn r03_m2_passive_orders_match_exact_queue_on_real_data() {
    let Some(f) = day_file("PEP") else { return };
    let s: Vec<(TsNs, ReplayMsg)> = items(&f)
        .into_iter()
        .filter_map(|(t, it)| if let ReplayItem::Msg(m) = it { Some((t, m)) } else { None })
        .collect();
    let from = s.iter().position(|x| x.0 >= OPEN + 30 * MIN).unwrap();
    let to = s.iter().position(|x| x.0 >= OPEN + 330 * MIN).unwrap();
    let mut rng = 777u64;
    let mut next = || {
        rng ^= rng << 13;
        rng ^= rng >> 7;
        rng ^= rng << 17;
        rng
    };
    let (mut tested, mut filled) = (0, 0);
    let mut base = Engine::new(Profile::nasdaq_equity());
    let mut pos = 0usize;
    let mut entries: Vec<usize> = (0..200).map(|_| from + (next() % (to - from) as u64) as usize).collect();
    entries.sort_unstable();
    for i0 in entries {
        while pos < i0 {
            base.replay_m2(s[pos].0, &s[pos].1);
            pos += 1;
        }
        let side = if next() % 2 == 0 { Side::Buy } else { Side::Sell };
        let Some(p) = base.book().best_displayed(side) else { continue };
        let q0 = 1 + next() % 500;
        // clone the real book state by replaying the prefix into a fresh engine
        let mut e = Engine::new(Profile::nasdaq_equity());
        for (ts, m) in &s[..i0] {
            e.replay_m2(*ts, m);
        }
        let o = NewOrder {
            id: 1 << 50,
            owner: 1,
            side,
            ord_type: OrdType::Limit,
            price: Some(p),
            qty: q0,
            display: None,
            tif: Tif::Day,
            post_only: false,
            non_displayed: false,
            elo: false,
            stp: None,
        };
        e.process(s[i0].0, &Inbound::New(o));
        let mut got: Vec<(usize, Qty)> = Vec::new();
        for (k, (ts, m)) in s.iter().enumerate().skip(i0) {
            let q: Qty = e
                .replay_m2(*ts, m)
                .iter()
                .filter_map(|x| match x.ev {
                    Event::Fill { owner: 1, qty, .. } => Some(qty),
                    _ => None,
                })
                .sum();
            if q > 0 {
                got.push((k, q));
            }
            if e.book().get(1 << 50).is_none() {
                break;
            }
        }
        let want = tracker(&s, i0, side, p, q0);
        assert_eq!(got, want, "entry {i0} {side:?} {p} {q0}");
        tested += 1;
        filled += (!want.is_empty()) as u32;
    }
    assert!(tested > 150 && filled > 50, "tested {tested}, filled {filled}");
    eprintln!("r03: {tested} entries, {filled} filled");
}
