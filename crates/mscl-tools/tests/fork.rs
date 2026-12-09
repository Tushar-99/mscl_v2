//! EXP-5 fork driver (Stage 8 increment 6): a warm pass advanced in steps (`Sim::warm_advance`), cut at t0
//! (`end_replays`), reseeded (`Sim::reseed`, `M1::reseed`) and given its agents afterwards is the same run as a fresh
//! closed-loop simulation warm-started at t0 with that seed (`flow-sim`): identical event-log hash. This is what
//! makes every forked copy of `exp5` a valid closed-loop run.

use mscl_core::*;
use mscl_data::source::ItchSource;
use mscl_flow::m1::{M1Params, M1};
use mscl_kernel::rng::{streams, Key, Stream};
use mscl_kernel::{Background, BgView, HashRecorder, IdAlloc, Sim, SimConfig};
use mscl_profile::Profile;
use std::cell::RefCell;
use std::path::PathBuf;
use std::rc::Rc;

const S: i64 = 1_000_000_000;

fn root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..")
}

struct SharedBg(Rc<RefCell<M1>>);

impl Background for SharedBg {
    fn next_wake(&mut self, now: TsNs, v: &BgView) -> Option<TsNs> {
        self.0.borrow_mut().next_wake(now, v)
    }
    fn wake(&mut self, t: TsNs, v: &BgView, ids: &mut IdAlloc, out: &mut Vec<Inbound>) {
        self.0.borrow_mut().wake(t, v, ids, out)
    }
    fn on_events(&mut self, evs: &[Envelope]) {
        self.0.borrow_mut().on_events(evs)
    }
}

fn streams6(k: &Key) -> [Stream; 6] {
    [
        k.stream(streams::LA_ARRIVALS, 0),
        k.stream(streams::LA_MARKS, 0),
        k.stream(streams::LA_MARKS, 1),
        k.stream(streams::LA_MARKS, 2),
        k.stream(streams::LA_MARKS, 3),
        k.stream(streams::LA_MARKS, 4),
    ]
}

fn hypo(t: TsNs, price: Price) -> Vec<TimedInbound> {
    vec![TimedInbound {
        ts: t,
        msg: Inbound::New(NewOrder {
            id: (1 << 40) - 1,
            owner: 1_000_000,
            side: Side::Buy,
            ord_type: OrdType::Limit,
            price: Some(price),
            qty: 300,
            display: None,
            tif: Tif::Day,
            post_only: false,
            non_displayed: false,
            elo: false,
            stp: None,
        }),
    }]
}

#[test]
fn forked_copy_equals_fresh_closed_loop_run() {
    let table = root().join("data/nasdaq/itch/2019-12-30/INTC.arrow");
    let params = root().join("data/flow/params/m3qdrx/INTC/loo_2019-12-30.json");
    if !table.exists() || !params.exists() {
        eprintln!("skipped: needs the development day 2019-12-30 and its M3 parameters");
        return;
    }
    let p: M1Params = serde_json::from_str(&std::fs::read_to_string(&params).unwrap()).unwrap();
    let agents: mscl_agents::AgentsConfig = serde_json::from_str(include_str!("data/agents_labc_x0.json")).unwrap();
    let prof = Profile::nasdaq_equity();
    let t0: TsNs = 36_000 * S + 123_456_789;
    let t1 = t0 + 30 * S;
    let (seed, run) = (5u64, 17u64);
    // price of the hypothetical order: the real best bid at t0 (read from the warm pass below)

    // B: one warm pass, advanced in steps, then cut, reseeded and completed
    let mut b = Sim::new(prof.clone(), SimConfig { seed: 99, run: 0, start_ns: 0, first_order_id: 1 });
    b.add_replay(Box::new(ItchSource::open(&table, None).unwrap()));
    b.set_publish();
    let [s0, s1, s2, s3, s4, s5] = streams6(&Key::new(99, 0));
    let bg = Rc::new(RefCell::new(M1::new(p.clone(), prof.clone(), s0, s1, s2, s3, [s4, s5]).unwrap()));
    b.add_background(Box::new(SharedBg(bg.clone())));
    let hb = Rc::new(RefCell::new(HashRecorder::default()));
    b.set_recorder(Box::new(hb.clone()));
    b.warm_advance(t0 - 7 * S);
    b.warm_advance(t0 - 1_000_000);
    b.warm_advance(t0);
    let bid = b.engine().book().best_displayed(Side::Buy).expect("a bid at t0");
    b.end_replays();
    b.set_warm_start(t0);
    b.reseed(seed, run);
    let [s0, s1, s2, s3, s4, s5] = streams6(&Key::new(seed, run));
    bg.borrow_mut().reseed(s0, s1, s2, s3, [s4, s5]);
    mscl_agents::install(&agents, &mut b).unwrap();
    b.add_script(hypo(t0 + 1_000_000, bid));
    b.start();
    b.run_until(t1);

    // A: the fresh closed-loop run (as flow-sim)
    let mut a = Sim::new(prof.clone(), SimConfig { seed, run, start_ns: 0, first_order_id: 1 });
    a.add_replay(Box::new(ItchSource::open(&table, Some(t0 - 1)).unwrap()));
    a.set_warm_start(t0);
    let [s0, s1, s2, s3, s4, s5] = streams6(&Key::new(seed, run));
    a.add_background(Box::new(M1::new(p, prof, s0, s1, s2, s3, [s4, s5]).unwrap()));
    mscl_agents::install(&agents, &mut a).unwrap();
    a.add_script(hypo(t0 + 1_000_000, bid));
    let ha = Rc::new(RefCell::new(HashRecorder::default()));
    a.set_recorder(Box::new(ha.clone()));
    a.start();
    a.run_until(t1);

    let (ra, rb) = (ha.borrow().records, hb.borrow().records);
    assert!(ra > 100_000, "the run is substantial ({ra} records)");
    assert_eq!(ra, rb);
    assert_eq!(ha.borrow().hex(), hb.borrow().hex());
    assert_eq!(a.stats.events, b.stats.events);
    // and the closed loop did run past the warm start, with the hypothetical order in the book or filled
    assert!(a.stats.bg_wakes > 1000);
}
