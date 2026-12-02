//! Flow observer tests.
//! * O-1: a hand-built feed with exact expected rows (offsets, replace pairs, queue positions, aggressor groups,
//!   hidden-only side inference, resting remainders) and order lifetimes.
//! * O-2: identity. A matching-mode run observed live equals the same run's public events replayed through a fresh
//!   engine as an ITCH-like stream (hidden-trade sides overwritten with `B`, as Nasdaq publishes them): flow rows,
//!   lifetimes, grid and exposure are identical, so real and simulated data go through identical code.
//! * O-3: the exposure integrals equal a brute-force integration over the public book.

use mscl_core::*;
use mscl_engine::testgen::{GenCfg, StreamGen};
use mscl_engine::{Engine, ReplayMsg};
use mscl_flow::observe::*;
use mscl_md::PublicBook;
use mscl_profile::Profile;
use rustc_hash::FxHashMap;

const B: Side = Side::Buy;
const S: Side = Side::Sell;

fn cfg_all(to: TsNs, step: TsNs) -> ObsConfig {
    ObsConfig { grid_from: 0, grid_to: to, grid_step: step, acc_from: 0, acc_to: to, near_ticks: 5, max_dist: 200 }
}

fn run_replay(msgs: &[(TsNs, ReplayMsg)], cfg: ObsConfig, end: TsNs) -> FlowObserver<VecSink> {
    let p = Profile::nasdaq_equity();
    let mut e = Engine::new(p.clone());
    let mut o = FlowObserver::new(p, cfg, VecSink::default());
    for (t, m) in msgs {
        let evs = e.replay(*t, m).to_vec();
        o.on_events(&evs);
    }
    assert_eq!(e.stats.replay_anomalies + e.stats.seed_orders, 0);
    o.finish(end);
    o
}

#[test]
fn o01_rows_exact() {
    use ReplayMsg::*;
    let px = |c: i64| 990_000 + 100 * c; // 99.00 + c cents
    let m = vec![
        (1000, Add { id: 1, side: B, price: px(0), qty: 100 }),
        (2000, Add { id: 2, side: S, price: px(5), qty: 200 }),
        (3000, Add { id: 3, side: B, price: px(0), qty: 50 }),
        (4000, Add { id: 4, side: B, price: px(2), qty: 30 }),
        // replace of id 1: delete + add on the same side in the same nanosecond
        (5000, Delete { id: 1, side: B, price: px(0), qty: 100 }),
        (5000, Add { id: 5, side: B, price: px(1), qty: 100 }),
        (6000, Reduce { id: 3, side: B, price: px(0), qty: 20 }),
        // a buy aggressor clears the ask level; its remainder rests at the limit
        (7000, Execute { id: 2, side: S, price: px(5), qty: 200 }),
        (7000, Add { id: 6, side: B, price: px(5), qty: 40 }),
        (7500, Add { id: 7, side: S, price: px(8), qty: 100 }),
        // hidden-only group above the mid (ITCH side field is always B)
        (8000, HiddenTrade { side: B, price: px(7), qty: 10 }),
        (8000, HiddenTrade { side: B, price: px(6), qty: 5 }),
        // a sell sweep through four bid levels, with a hidden execution in the middle
        (9000, Execute { id: 6, side: B, price: px(5), qty: 40 }),
        (9000, Execute { id: 4, side: B, price: px(2), qty: 30 }),
        (9000, Execute { id: 5, side: B, price: px(1), qty: 50 }),
        (9000, HiddenTrade { side: B, price: px(0), qty: 7 }),
        (9000, Execute { id: 3, side: B, price: px(0), qty: 30 }),
        (10_000, Delete { id: 7, side: S, price: px(8), qty: 100 }),
    ];
    let o = run_replay(&m, cfg_all(20_000, 2_500), 20_000);
    let f = &o.sink.flow;
    let k: Vec<(TsNs, u8, i8)> = f.iter().map(|r| (r.ts, r.kind, r.side)).collect();
    assert_eq!(
        k,
        vec![
            (1000, ADD, 1),
            (2000, ADD, -1),
            (3000, ADD, 1),
            (4000, ADD, 1),
            (5000, CANCEL, 1),
            (5000, ADD, 1),
            (6000, PCANCEL, 1),
            (7000, MKT, 1),
            (7000, ADD, 1),
            (7500, ADD, -1),
            (8000, MKT, 1),
            (9000, MKT, -1),
            (10_000, CANCEL, -1),
        ]
    );
    // offsets
    assert_eq!((f[0].off, f[0].dopp), (None, None));
    assert_eq!((f[1].off, f[1].dopp), (None, Some(5)));
    assert_eq!((f[2].off, f[2].dopp), (Some(0), Some(5)));
    assert_eq!((f[3].off, f[3].dopp), (Some(-2), Some(3)));
    // replace pair
    let (c, a) = (&f[4], &f[5]);
    assert!(c.repl && a.repl);
    assert_eq!((c.off, c.dopp, c.qty, c.age), (Some(2), Some(5), 100, Some(4000)));
    assert_eq!((c.ahead, c.n_ahead, c.level, c.n_level), (Some(0), Some(0), Some(150), Some(2)));
    assert_eq!((a.off, a.dopp), (Some(1), Some(4)));
    // partial cancel of id 3 (now alone at 99.00)
    let r = &f[6];
    assert_eq!(
        (r.qty, r.off, r.ahead, r.level, r.n_level, r.age, r.repl),
        (20, Some(2), Some(0), Some(50), Some(1), Some(3000), false)
    );
    // buy group clearing the ask, remainder resting
    let g = &f[7];
    assert_eq!((g.qty, g.vis_qty, g.hid_qty, g.n_exec, g.levels, g.price), (200, 200, 0, 1, 1, px(5)));
    assert_eq!((g.st.bid, g.st.ask, g.st.qb, g.st.qa), (Some(px(2)), Some(px(5)), 30, 200));
    assert!(f[8].after_trade && !f[2].after_trade);
    assert_eq!((f[8].off, f[8].dopp), (Some(-3), None));
    // hidden-only group: average price 99.0667 above the mid 99.065 → buyer
    let h = &f[10];
    assert_eq!((h.qty, h.hid_qty, h.vis_qty, h.n_exec, h.levels), (15, 15, 0, 2, 0));
    assert_eq!(o.counts.hidden_only_groups, 1);
    // the sell sweep
    let w = &f[11];
    assert_eq!((w.qty, w.vis_qty, w.hid_qty, w.n_exec, w.levels, w.price), (157, 150, 7, 5, 4, px(0)));
    assert!(!f[12].repl);
    assert_eq!(o.counts.replaces, 1);
    assert_eq!(o.counts.unknown_side_groups, 0);
    assert_eq!(o.counts.anomalies, 0);
    // near depth (5 ticks) before the sweep: bids 99.05, 99.02, 99.01 within 5 ticks of 99.05 → 40 + 30 + 100
    assert_eq!(w.st.db, 170);
    // mid moves: last change before the sweep was at 7500 (ask 99.08 after the ask side emptied at 7000)
    assert_eq!((w.st.mid_dir, w.st.mid_ts), (1, Some(7500)));

    // lifetimes: 1 replaced, 2 executed, 6, 4, 3 executed, 7 cancelled; 5 censored (50 left)
    let ends: Vec<(Option<TsNs>, u8, Qty, Qty, Qty)> =
        o.sink.orders.iter().map(|r| (r.birth, r.end, r.qty, r.exec_qty, r.red_qty)).collect();
    assert_eq!(
        ends,
        vec![
            (Some(1000), END_REPLACE, 100, 0, 0),
            (Some(2000), END_EXEC, 200, 200, 0),
            (Some(7000), END_EXEC, 40, 40, 0),
            (Some(4000), END_EXEC, 30, 30, 0),
            (Some(3000), END_EXEC, 50, 30, 20),
            (Some(7500), END_CANCEL, 100, 0, 0),
            (Some(5000), END_CENSORED, 100, 50, 0),
        ]
    );
    assert!(o.sink.orders[6].repl_born && o.sink.orders[2].after_trade);

    // grid: sample at g is the book after every event with ts ≤ g
    let g5 = o.sink.grid.iter().find(|r| r.ts == 5000).unwrap();
    assert_eq!((g5.bid, g5.ask), (Some(px(2)), Some(px(5))));
    assert_eq!(&g5.vb[..3], &[30, 100, 50]);
    assert_eq!(g5.va[0], 200);
    let g0 = &o.sink.grid[0];
    assert_eq!(g0.ts, 2500); // nothing is known before the first message at 1000 (grid points < 1000 skipped)

    // exposure: spread buckets add up to the two-sided time
    let x = &o.exposure;
    assert!((x.spread.iter().sum::<f64>() - x.secs_two_sided).abs() < 1e-15);
    assert!((x.secs - 19_000e-9).abs() < 1e-15);
}

/// Matching-mode stream → (live events, the same public events as an ITCH-like replay stream).
fn simulated(seed: u64, n: usize) -> (Vec<Vec<Envelope>>, Vec<(TsNs, ReplayMsg)>, TsNs) {
    let p = Profile::nasdaq_equity();
    let mut g = StreamGen::new(seed, p.clone(), GenCfg { edge_cases: false, sessions: false, ..GenCfg::default() });
    let mut e = Engine::new(p);
    let mut disp: FxHashMap<OrderId, Qty> = FxHashMap::default();
    let (mut live, mut rep) = (Vec::new(), Vec::new());
    let mut last = 0;
    for _ in 0..n {
        let m = g.next_msg();
        last = m.ts;
        let evs = e.process(m.ts, &m.msg).to_vec();
        for ev in &evs {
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
                // Nasdaq publishes B whatever the resting side
                Event::MdHiddenTrade { price, qty, .. } => ReplayMsg::HiddenTrade { side: Side::Buy, price, qty },
                _ => continue,
            };
            rep.push((m.ts, r));
        }
        live.push(evs);
    }
    (live, rep, last + 1)
}

#[test]
fn o02_identity_live_vs_replayed() {
    for seed in [1u64, 2, 3] {
        let (live, rep, end) = simulated(seed, 150_000);
        let p = Profile::nasdaq_equity();
        let cfg = cfg_all(end, (end / 5000).max(1));
        let mut a = FlowObserver::new(p, cfg.clone(), VecSink::default());
        for evs in &live {
            a.on_events(evs);
        }
        a.finish(end);
        let b = run_replay(&rep, cfg, end);
        assert_eq!(a.counts.anomalies, 0);
        assert!(a.counts.rows[MKT as usize] > 1000 && a.counts.replaces > 100 && a.counts.hidden_only_groups > 10);
        assert_eq!(a.sink.flow.len(), b.sink.flow.len(), "seed {seed}");
        for (i, (x, y)) in a.sink.flow.iter().zip(&b.sink.flow).enumerate() {
            // seq numbers differ between the two engines; everything observable must agree
            let (mut x, mut y) = (x.clone(), y.clone());
            x.seq = 0;
            y.seq = 0;
            assert_eq!(x, y, "seed {seed} row {i}");
        }
        assert_eq!(a.sink.orders, b.sink.orders, "seed {seed}");
        assert_eq!(a.sink.grid, b.sink.grid, "seed {seed}");
        assert_eq!(a.exposure, b.exposure, "seed {seed}");
        assert_eq!(a.counts, b.counts, "seed {seed}");
        eprintln!("o02 seed {seed}: {:?}", a.counts);
    }
}

#[test]
fn o03_exposure_brute_force() {
    let (_, rep, end) = simulated(7, 60_000);
    let p = Profile::nasdaq_equity();
    let t0 = rep[0].0;
    let cfg = ObsConfig { acc_from: t0 + (end - t0) / 4, acc_to: t0 + 3 * (end - t0) / 4, ..cfg_all(end, end) };
    let o = run_replay(&rep, cfg.clone(), end);
    // reference: integrate the public book between consecutive message times
    let mut e = Engine::new(p.clone());
    let mut pb = PublicBook::new();
    let (mut orders, mut qty) = (vec![[0.0f64; 2]; 201], vec![[0.0f64; 2]; 201]);
    let mut two = 0.0;
    let mut last: Option<TsNs> = None;
    for (t, m) in &rep {
        if let Some(l) = last {
            let (lo, hi) = (l.max(cfg.acc_from), (*t).min(cfg.acc_to));
            if hi > lo {
                let dt = (hi - lo) as f64 * 1e-9;
                if let (Some((b, _)), Some((a, _))) = (pb.best(B), pb.best(S)) {
                    two += dt;
                    for (k, side, opp) in [(0, B, a), (1, S, b)] {
                        for (px, q, n) in pb.all_levels(side) {
                            let i = ((px - opp).abs() / 100) as usize;
                            if i <= 200 {
                                orders[i][k] += dt * n as f64;
                                qty[i][k] += dt * q as f64;
                            }
                        }
                    }
                }
            }
        }
        last = Some(*t);
        for ev in e.replay(*t, m) {
            if let Some(mm) = mscl_md::mbo_of(&ev.ev) {
                pb.apply(&mm);
            }
        }
    }
    let x = &o.exposure;
    let close = |a: f64, b: f64| (a - b).abs() <= 1e-9 * b.abs().max(1e-12);
    assert!(close(x.secs_two_sided, two), "{} vs {two}", x.secs_two_sided);
    for i in 1..=200 {
        for k in 0..2 {
            assert!(close(x.orders[k][i], orders[i][k]), "orders side {k} dist {i}");
            assert!(close(x.qty[k][i], qty[i][k]), "qty side {k} dist {i}");
        }
    }
    assert!(x.orders[0].iter().sum::<f64>() > 0.0 && two > 0.01, "{two}");
}
