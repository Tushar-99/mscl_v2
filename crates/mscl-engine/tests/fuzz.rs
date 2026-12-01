//! T-13 (determinism), T-14 (message completeness), T-15 (invariants and conservation under random streams).
//!
//! A shadow model tracks every accepted order's remaining quantity from the emitted events alone. After every
//! message the book must contain exactly the shadow's live orders with exactly their quantities: no liquidity is
//! created or destroyed without an event (INV-7, INV-8), and every report carries consistent `leaves`.

use mscl_core::*;
use mscl_engine::testgen::{GenCfg, StreamGen};
use mscl_engine::Engine;
use mscl_profile::{Profile, StpMode};
use sha2::{Digest, Sha256};
use std::collections::HashMap;

fn check_message(e: &Engine, msg: &Inbound, evs: &[Envelope], shadow: &mut HashMap<OrderId, Qty>, next_seq: &mut Seq) {
    // consecutive sequence numbers
    for env in evs {
        *next_seq += 1;
        assert_eq!(env.seq, *next_seq, "sequence gap");
    }
    // new acceptances
    for env in evs {
        match (&env.ev, msg) {
            (Event::Ack { id, .. }, Inbound::New(o)) => {
                assert_eq!(*id, o.id);
                assert!(shadow.insert(o.id, o.qty).is_none(), "ack of a live id");
            }
            (Event::ReplaceAck { id, new_id, .. }, Inbound::Replace { qty, .. }) => {
                assert!(shadow.remove(id).is_some(), "replace of an unknown order acknowledged");
                assert!(shadow.insert(*new_id, *qty).is_none());
            }
            _ => {}
        }
    }
    // per-trade completeness
    let mut trades: HashMap<TradeId, (u32, u32, u32, Price, Qty)> = HashMap::new();
    for env in evs {
        match &env.ev {
            Event::MdExecute { trade, price, qty, .. } | Event::MdHiddenTrade { trade, price, qty, .. } => {
                let t = trades.entry(*trade).or_insert((0, 0, 0, *price, *qty));
                t.0 += 1;
                assert_eq!((t.3, t.4), (*price, *qty));
            }
            Event::Fill { id, trade, price, qty, leaves, liq, .. } => {
                let t = trades.entry(*trade).or_insert((0, 0, 0, *price, *qty));
                if *liq == Liquidity::Remove {
                    t.1 += 1;
                } else {
                    t.2 += 1;
                }
                assert_eq!((t.3, t.4), (*price, *qty), "fill price/qty differ from the trade print");
                let r = shadow.get_mut(id).expect("fill for an unknown order");
                assert!(*r >= *qty, "overfill of {id}");
                *r -= qty;
                assert_eq!(*r, *leaves, "leaves mismatch for {id}");
            }
            Event::CancelAck { id, qty, .. } => {
                let r = shadow.get_mut(id).expect("cancel ack for an unknown order");
                assert!(*r >= *qty);
                *r -= qty;
            }
            Event::Expired { id, qty, .. } => {
                let r = shadow.get_mut(id).expect("expiry for an unknown order");
                assert_eq!(*r, *qty, "expiry must cover the whole remainder of {id}");
                *r = 0;
            }
            _ => {}
        }
    }
    for (tr, (np, nr, na, _, _)) in trades {
        assert_eq!((np, nr, na), (1, 1, 1), "trade {tr}: public/aggressor/resting counts");
    }
    shadow.retain(|_, q| *q > 0);
    // the book holds exactly the shadow's live orders
    assert_eq!(e.book().len(), shadow.len(), "book and shadow disagree on live orders");
    for (id, q) in shadow.iter() {
        let idx = e.book().get(*id).unwrap_or_else(|| panic!("order {id} missing from book"));
        assert_eq!(e.book().node(idx).total(), *q, "quantity of {id}");
    }
}

fn run_stream(seed: u64, profile: Profile, cfg: GenCfg, n: usize, check_every: usize) -> Engine {
    let mut g = StreamGen::new(seed, profile.clone(), cfg);
    let mut e = Engine::new(profile);
    let mut shadow = HashMap::new();
    let mut seq = 0;
    for i in 0..n {
        let m = g.next_msg();
        let evs = e.process(m.ts, &m.msg).to_vec();
        check_message(&e, &m.msg, &evs, &mut shadow, &mut seq);
        if i % check_every == 0 {
            e.check_invariants().unwrap_or_else(|err| panic!("seed {seed} msg {i}: {err}\n{m:?}"));
        }
    }
    e.check_invariants().unwrap();
    e
}

fn profiles() -> Vec<(Profile, GenCfg)> {
    let base = Profile::nasdaq_equity();
    let mut slide = base.clone();
    slide.post_only_slide = true;
    let mut oldest = base.clone();
    oldest.stp_mode = StpMode::CancelOldest;
    let mut both = base.clone();
    both.stp_mode = StpMode::CancelBoth;
    both.track_done_ids_for_background = true;
    vec![
        (base.clone(), GenCfg::default()),
        (slide, GenCfg::default()),
        (oldest, GenCfg::default()),
        (both, GenCfg::default()),
        // sub-dollar grid ($0.0001 ticks)
        (base.clone(), GenCfg { center: 5_000, width_ticks: 8, ..GenCfg::default() }),
        // straddling the $1 tick-band boundary
        (base.clone(), GenCfg { center: 10_000, width_ticks: 3, ..GenCfg::default() }),
        // deep book, no edge cases, no sessions
        (base, GenCfg { width_ticks: 30, edge_cases: false, sessions: false, ..GenCfg::default() }),
    ]
}

#[test]
fn t15_invariants_and_conservation_many_seeds() {
    for (k, (p, c)) in profiles().into_iter().enumerate() {
        for seed in 0..25u64 {
            run_stream(1000 * k as u64 + seed, p.clone(), c.clone(), 3_000, 1);
        }
    }
}

#[test]
fn t15_long_stream() {
    let e =
        run_stream(424242, Profile::nasdaq_equity(), GenCfg { edge_cases: true, ..GenCfg::default() }, 300_000, 997);
    assert!(e.stats.trades > 10_000, "stream should trade a lot (got {})", e.stats.trades);
}

fn stream_hash(seed: u64, n: usize) -> String {
    let p = Profile::nasdaq_equity();
    let mut g = StreamGen::new(seed, p.clone(), GenCfg::default());
    let mut e = Engine::new(p);
    let mut h = Sha256::new();
    for _ in 0..n {
        let m = g.next_msg();
        for env in e.process(m.ts, &m.msg) {
            h.update(serde_json::to_vec(env).unwrap());
            h.update(b"\n");
        }
    }
    h.finalize().iter().map(|b| format!("{b:02x}")).collect()
}

#[test]
fn t13_determinism() {
    let a = stream_hash(7, 50_000);
    let b = stream_hash(7, 50_000);
    assert_eq!(a, b);
    assert_ne!(a, stream_hash(8, 50_000));
}

#[test]
fn json_schema_roundtrip() {
    let p = Profile::nasdaq_equity();
    let mut g = StreamGen::new(3, p.clone(), GenCfg::default());
    let mut e = Engine::new(p);
    for _ in 0..5_000 {
        let m = g.next_msg();
        let s = serde_json::to_string(&m).unwrap();
        let back: TimedInbound = serde_json::from_str(&s).unwrap();
        assert_eq!(back, m);
        for env in e.process(m.ts, &m.msg) {
            let s = serde_json::to_string(env).unwrap();
            let back: Envelope = serde_json::from_str(&s).unwrap();
            assert_eq!(&back, env);
        }
    }
}

/// The random streams must exercise every event kind and every reject / expiry / cancel-reject reason, otherwise
/// the fuzz tests above could pass vacuously.
#[test]
fn fuzz_coverage() {
    let mut seen: std::collections::BTreeMap<String, u64> = Default::default();
    for (k, (p, c)) in profiles().into_iter().enumerate() {
        let mut g = StreamGen::new(77 + k as u64, p.clone(), c);
        let mut e = Engine::new(p);
        for _ in 0..40_000 {
            let m = g.next_msg();
            for env in e.process(m.ts, &m.msg) {
                let v = serde_json::to_value(&env.ev).unwrap();
                let kind = v["kind"].as_str().unwrap().to_string();
                let detail = v.get("reason").and_then(|r| r.as_str()).map(|r| format!("{kind}:{r}"));
                *seen.entry(kind).or_default() += 1;
                if let Some(d) = detail {
                    *seen.entry(d).or_default() += 1;
                }
                if let Event::Fill { liq, .. } = &env.ev {
                    *seen.entry(format!("Fill:{liq:?}")).or_default() += 1;
                }
            }
        }
    }
    let required = [
        "Ack",
        "Reject",
        "Fill",
        "CancelAck",
        "CancelReject",
        "ReplaceAck",
        "Expired",
        "MdAdd",
        "MdExecute",
        "MdReduce",
        "MdDelete",
        "MdHiddenTrade",
        "MdSession",
        "Reject:InvalidPrice",
        "Reject:Tick",
        "Reject:Size",
        "Reject:MaxSize",
        "Reject:PriceBand",
        "Reject:Session",
        "Reject:PostOnlyWouldTake",
        "Reject:FokUnfillable",
        "Reject:DuplicateId",
        "CancelReject:Unknown",
        "CancelReject:TooLate",
        "CancelReject:InvalidQty",
        "Expired:Ioc",
        "Expired:MarketRemainder",
        "Expired:NoLiquidity",
        "Expired:Stp",
        "Expired:SessionClose",
        "Fill:Add",
        "Fill:HiddenAdd",
        "Fill:Remove",
    ];
    let missing: Vec<_> = required.iter().filter(|r| !seen.contains_key(**r)).collect();
    assert!(missing.is_empty(), "not exercised: {missing:?}\nseen: {seen:?}");
    eprintln!("coverage: {seen:?}");
}

/// Long fuzz run for the T-15 target (10^8 messages): `MSCL_FUZZ_MSGS=100000000 cargo test --release --test fuzz
/// -- --ignored t15_long_fuzz`. Splits the messages over `MSCL_FUZZ_THREADS` threads (default 12), cycling through
/// the profile variants, with the shadow-model check after every message and full invariants every 1,000.
#[test]
#[ignore]
fn t15_long_fuzz() {
    let total: usize = std::env::var("MSCL_FUZZ_MSGS").ok().and_then(|s| s.parse().ok()).unwrap_or(100_000_000);
    let threads: usize = std::env::var("MSCL_FUZZ_THREADS").ok().and_then(|s| s.parse().ok()).unwrap_or(12);
    let chunk = 1_000_000usize;
    let n_chunks = total.div_ceil(chunk);
    let next = std::sync::atomic::AtomicUsize::new(0);
    let t0 = std::time::Instant::now();
    std::thread::scope(|s| {
        for _ in 0..threads {
            s.spawn(|| {
                let variants = profiles();
                loop {
                    let k = next.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
                    if k >= n_chunks {
                        break;
                    }
                    let (p, c) = variants[k % variants.len()].clone();
                    run_stream(9_000_000 + k as u64, p, c, chunk, 1000);
                }
            });
        }
    });
    eprintln!("t15_long_fuzz: {} messages in {:.0} s, all checks passed", n_chunks * chunk, t0.elapsed().as_secs_f64());
}
