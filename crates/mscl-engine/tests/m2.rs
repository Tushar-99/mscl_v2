//! Replay with injection (M2) tests M2-1…M2-8 (`reports/stage6_increment5.md`).

use mscl_core::*;
use mscl_engine::testgen::{GenCfg, StreamGen};
use mscl_engine::{Engine, ReplayMsg};
use mscl_profile::Profile;
use rustc_hash::FxHashMap;

const S1: OwnerId = 1; // a simulated (strategy) owner

/// Turn a matching-mode run into a real-looking replay stream (the public MBO events, as ITCH would publish them).
fn simulated_itch(seed: u64, n: usize) -> Vec<(TsNs, ReplayMsg)> {
    let p = Profile::nasdaq_equity();
    let mut g = StreamGen::new(seed, p.clone(), GenCfg { edge_cases: false, sessions: false, ..GenCfg::default() });
    let mut e = Engine::new(p);
    let mut disp: FxHashMap<OrderId, Qty> = FxHashMap::default();
    let mut out = Vec::new();
    for _ in 0..n {
        let m = g.next_msg();
        for ev in e.process(m.ts, &m.msg) {
            let r = match ev.ev {
                Event::MdAdd { id, side, price, qty } => {
                    *disp.entry(id).or_default() += qty;
                    ReplayMsg::Add { id, side, price, qty }
                }
                Event::MdExecute { id, side, price, qty, .. } => {
                    let d = disp.get_mut(&id).unwrap();
                    *d -= qty;
                    if *d == 0 {
                        disp.remove(&id);
                    }
                    ReplayMsg::Execute { id, side, price, qty }
                }
                Event::MdReduce { id, side, price, qty } => {
                    *disp.get_mut(&id).unwrap() -= qty;
                    ReplayMsg::Reduce { id, side, price, qty }
                }
                Event::MdDelete { id, side, price } => {
                    let q = disp.remove(&id).unwrap();
                    ReplayMsg::Delete { id, side, price, qty: q }
                }
                Event::MdHiddenTrade { side, price, qty, .. } => ReplayMsg::HiddenTrade { side, price, qty },
                _ => continue,
            };
            out.push((m.ts, r));
        }
    }
    out
}

fn limit(id: OrderId, side: Side, price: Price, qty: Qty) -> Inbound {
    Inbound::New(NewOrder {
        id,
        owner: S1,
        side,
        ord_type: OrdType::Limit,
        price: Some(price),
        qty,
        display: None,
        tif: Tif::Day,
        post_only: false,
        non_displayed: false,
        elo: false,
        stp: None,
    })
}

fn fills(evs: &[Envelope]) -> Vec<(OrderId, Qty, Qty)> {
    evs.iter()
        .filter_map(|e| match e.ev {
            Event::Fill { id, owner: S1, qty, leaves, .. } => Some((id, qty, leaves)),
            _ => None,
        })
        .collect()
}

/// M2-1: with no simulated orders, `replay_m2` produces exactly `replay`'s events (several streams).
#[test]
fn m2_01_equivalent_to_pure_replay_without_injection() {
    for seed in [1, 2, 3, 4] {
        let s = simulated_itch(seed, 60_000);
        assert!(s.len() > 50_000);
        let (mut a, mut b) = (Engine::new(Profile::nasdaq_equity()), Engine::new(Profile::nasdaq_equity()));
        for (ts, m) in &s {
            let x = a.replay(*ts, m).to_vec();
            let y = b.replay_m2(*ts, m).to_vec();
            assert_eq!(x, y, "seed {seed} message {m:?}");
        }
        assert_eq!(a.stats.replay_anomalies + a.stats.seed_orders, 0);
        assert_eq!(b.stats.replay_anomalies, 0);
        assert_eq!(b.real_orders(), b.book().len());
        b.check_invariants().unwrap();
    }
}

fn add(id: OrderId, side: Side, price: Price, qty: Qty) -> ReplayMsg {
    ReplayMsg::Add { id, side, price, qty }
}
fn exe(id: OrderId, side: Side, price: Price, qty: Qty) -> ReplayMsg {
    ReplayMsg::Execute { id, side, price, qty }
}

/// M2-2: a real execution of an order behind a simulated order fills the simulated order first; the real order
/// keeps its volume until the real stream ends it, then the leftover is removed.
#[test]
fn m2_02_redirect_same_price_and_phantom_removal() {
    let mut e = Engine::new(Profile::nasdaq_equity());
    e.replay_m2(1, &add(1, Side::Buy, 1_000_000, 100));
    e.process(2, &limit(900, Side::Buy, 1_000_000, 50));
    e.replay_m2(3, &add(2, Side::Buy, 1_000_000, 100));
    let ev = e.replay_m2(4, &exe(2, Side::Buy, 1_000_000, 30)).to_vec();
    assert_eq!(fills(&ev), vec![(900, 30, 20)]);
    assert_eq!(e.book().node(e.book().get(2).unwrap()).disp, 100); // real order 2 untouched
                                                                   // an execution of real order 1 (ahead of the simulated order) is not redirected
    let ev = e.replay_m2(5, &exe(1, Side::Buy, 1_000_000, 100)).to_vec();
    assert!(fills(&ev).is_empty());
    assert!(e.book().get(1).is_none());
    // the rest of real order 2's life: 70 executed; 20 of them reach the simulated order first
    let ev = e.replay_m2(6, &exe(2, Side::Buy, 1_000_000, 70)).to_vec();
    assert_eq!(fills(&ev), vec![(900, 20, 0)]);
    // the real stream ended order 2: its 50 leftover shares are removed with a public delete
    assert!(e.book().get(2).is_none() && e.book().get(900).is_none());
    assert!(ev.iter().any(|x| matches!(x.ev, Event::MdDelete { id: 2, .. })));
    assert_eq!((e.stats.m2_redirected_qty, e.stats.m2_phantom_removed_qty), (50, 50));
    e.check_invariants().unwrap();
}

/// M2-3: a real sweep through a worse price fills a simulated order at a better price first (rule (b)).
#[test]
fn m2_03_trade_through_redirect() {
    let mut e = Engine::new(Profile::nasdaq_equity());
    e.replay_m2(1, &add(1, Side::Sell, 1_000_100, 100));
    e.process(2, &limit(900, Side::Sell, 1_000_000, 40)); // better (lower) ask
    let ev = e.replay_m2(3, &exe(1, Side::Sell, 1_000_100, 60)).to_vec();
    assert_eq!(fills(&ev), vec![(900, 40, 0)]);
    assert_eq!(e.book().node(e.book().get(1).unwrap()).disp, 80); // only 20 reached the real order
}

/// M2-4: a simulated aggressor consumes a real order; the later real execution of it moves on to the next order
/// in the queue; a later real cancel of it is dropped.
#[test]
fn m2_04_consumed_order_excess_moves_and_cancel_dropped() {
    let mut e = Engine::new(Profile::nasdaq_equity());
    e.replay_m2(1, &add(1, Side::Buy, 1_000_000, 100));
    e.replay_m2(2, &add(2, Side::Buy, 1_000_000, 100));
    let mut ioc = limit(900, Side::Sell, 1_000_000, 60);
    if let Inbound::New(o) = &mut ioc {
        o.tif = Tif::Ioc;
    }
    e.process(3, &ioc); // consumes 60 of real order 1
    assert_eq!(e.book().node(e.book().get(1).unwrap()).disp, 40);
    // in reality order 1 was executed for 100: 40 from it, the 60 it no longer has go to order 2
    e.replay_m2(4, &exe(1, Side::Buy, 1_000_000, 100));
    assert!(e.book().get(1).is_none());
    assert_eq!(e.book().node(e.book().get(2).unwrap()).disp, 40);
    assert_eq!(e.stats.m2_excess_moved_qty, 60);
    // real order 2 is then executed for 100 in reality: 40 left, 60 dropped (level empty)
    e.replay_m2(5, &exe(2, Side::Buy, 1_000_000, 100));
    assert_eq!(e.stats.m2_excess_dropped_qty, 60);
    // a cancel of a fully consumed order is dropped
    e.replay_m2(6, &add(3, Side::Buy, 1_000_000, 10));
    e.process(7, &ioc_n(901, 10));
    e.replay_m2(8, &ReplayMsg::Delete { id: 3, side: Side::Buy, price: 1_000_000, qty: 10 });
    assert_eq!(e.stats.m2_cancels_dropped, 1);
    e.check_invariants().unwrap();
}

fn ioc_n(id: OrderId, q: Qty) -> Inbound {
    let mut x = limit(id, Side::Sell, 1_000_000, q);
    if let Inbound::New(o) = &mut x {
        o.tif = Tif::Ioc;
    }
    x
}

/// M2-5: a real add that crosses a resting simulated order trades with it first (rule (c)); its later real
/// execution finds nothing left and is dropped.
#[test]
fn m2_05_crossing_add() {
    let mut e = Engine::new(Profile::nasdaq_equity());
    e.replay_m2(1, &add(1, Side::Buy, 1_000_000, 100));
    e.process(2, &limit(900, Side::Sell, 1_000_500, 30));
    let ev = e.replay_m2(3, &add(2, Side::Buy, 1_001_000, 50)).to_vec();
    assert_eq!(fills(&ev), vec![(900, 30, 0)]);
    assert!(ev.iter().any(|x| matches!(x.ev, Event::MdAdd { id: 2, qty: 20, .. })));
    assert_eq!((e.stats.m2_crossing_adds, e.stats.m2_crossing_qty), (1, 30));
    e.replay_m2(4, &exe(2, Side::Buy, 1_001_000, 50));
    assert_eq!(e.stats.m2_excess_dropped_qty, 30);
    e.check_invariants().unwrap();
}

/// Independent exact-queue tracker (`queue_dynamics_and_execution.md` §6, variant *exact*): fills of one
/// non-cancelling order of `q0` at (side, p) entered before stream message `i0`.
fn tracker(s: &[(TsNs, ReplayMsg)], i0: usize, side: Side, p: Price, q0: Qty) -> Vec<(usize, Qty)> {
    let mut rem = q0;
    let mut after: rustc_hash::FxHashSet<OrderId> = Default::default();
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
            // (c) an opposite order rests at a price crossing p
            ReplayMsg::Add { side: s2, price, qty, .. } if s2 != side && s2.crosses(price, p) => qty,
            // (a) execution at p of an order that arrived after the entry
            ReplayMsg::Execute { id, side: s2, price, qty } if s2 == side && price == p && after.contains(&id) => qty,
            // (b) execution on the same side at a worse price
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

/// M2-6: a single resting simulated order receives exactly the exact-queue reference's fills (random entries).
#[test]
fn m2_06_single_passive_order_matches_exact_queue_reference() {
    let s = simulated_itch(9, 40_000);
    let mut rng = 12345u64;
    let mut next = || {
        rng ^= rng << 13;
        rng ^= rng >> 7;
        rng ^= rng << 17;
        rng
    };
    let (mut tested, mut filled) = (0, 0);
    while tested < 300 {
        let i0 = 1_000 + (next() % (s.len() as u64 - 2_000)) as usize;
        // build the real book up to i0 to find the best quote at entry
        let mut e = Engine::new(Profile::nasdaq_equity());
        for (ts, m) in &s[..i0] {
            e.replay_m2(*ts, m);
        }
        let side = if next() % 2 == 0 { Side::Buy } else { Side::Sell };
        let Some(p) = e.book().best_displayed(side) else { continue };
        let q0 = 1 + next() % 300;
        // a passive order behind the visible queue at the best price
        let ts0 = s[i0].0;
        if !e.process(ts0, &limit(900_000_000, side, p, q0)).iter().any(|x| matches!(x.ev, Event::MdAdd { .. })) {
            continue; // crossed: not a passive entry
        }
        let mut got = Vec::new();
        for (k, (ts, m)) in s.iter().enumerate().skip(i0) {
            for (_, q, _) in fills(e.replay_m2(*ts, m)) {
                got.push((k, q));
            }
        }
        // merge fills of the same message (a sweep may fill in several steps)
        let mut merged: Vec<(usize, Qty)> = Vec::new();
        for (k, q) in got {
            match merged.last_mut() {
                Some(l) if l.0 == k => l.1 += q,
                _ => merged.push((k, q)),
            }
        }
        let want = tracker(&s, i0, side, p, q0);
        assert_eq!(merged, want, "entry {i0} {side:?} {p} {q0}");
        e.check_invariants().unwrap();
        tested += 1;
        filled += (!want.is_empty()) as u32;
    }
    assert!(filled > 100, "only {filled} of 300 entries were ever filled");
}
