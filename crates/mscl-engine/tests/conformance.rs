//! Conformance tests T-1 … T-17 of `matching_engine_specification.md` §9 (engine-level parts; T-18 / T-19 need the
//! accounting layer and strategy API of Stage 8). Each test asserts exact event sequences.

use mscl_core::*;
use mscl_engine::{Engine, ReplayMsg};
use mscl_profile::{Profile, StpMode};

const P: Price = 1_000_000; // $100.00
const T: Price = 100; // one cent

fn eng() -> Engine {
    Engine::new(Profile::nasdaq_equity())
}

fn order(id: OrderId, owner: OwnerId, side: Side, price: Price, qty: Qty) -> NewOrder {
    NewOrder {
        id,
        owner,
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
    }
}

fn new(o: NewOrder) -> Inbound {
    Inbound::New(o)
}

fn run(e: &mut Engine, m: Inbound) -> Vec<Event> {
    let out = e.process(0, &m).iter().map(|x| x.ev.clone()).collect();
    e.check_invariants().unwrap();
    out
}

fn kinds(evs: &[Event]) -> Vec<&'static str> {
    evs.iter()
        .map(|e| match e {
            Event::Ack { .. } => "Ack",
            Event::Reject { .. } => "Reject",
            Event::Fill { .. } => "Fill",
            Event::CancelAck { .. } => "CancelAck",
            Event::CancelReject { .. } => "CancelReject",
            Event::ReplaceAck { .. } => "ReplaceAck",
            Event::Expired { .. } => "Expired",
            Event::MdAdd { .. } => "MdAdd",
            Event::MdExecute { .. } => "MdExecute",
            Event::MdReduce { .. } => "MdReduce",
            Event::MdDelete { .. } => "MdDelete",
            Event::MdHiddenTrade { .. } => "MdHiddenTrade",
            Event::MdSession { .. } => "MdSession",
        })
        .collect()
}

/// Ids of resting orders executed (MdExecute) in order.
fn executed(evs: &[Event]) -> Vec<OrderId> {
    evs.iter().filter_map(|e| if let Event::MdExecute { id, .. } = e { Some(*id) } else { None }).collect()
}

// ------------------------------------------------------------------------------------------ T-1 add / rest / publish
#[test]
fn t01_add_rest_publish() {
    let mut e = eng();
    assert_eq!(
        run(&mut e, new(order(1, 1, Side::Buy, P, 100))),
        vec![Event::Ack { id: 1, owner: 1 }, Event::MdAdd { id: 1, side: Side::Buy, price: P, qty: 100 }]
    );
    run(&mut e, new(order(2, 1, Side::Sell, P + T, 50)));
    assert_eq!(e.book().best_any(Side::Buy), Some(P));
    assert_eq!(e.book().best_displayed(Side::Sell), Some(P + T));
    let mut v = Vec::new();
    e.book().top_displayed(Side::Sell, 10, &mut v);
    assert_eq!(v, vec![(P + T, 50)]);
    // seq numbers are consecutive and start at 1
    let mut e2 = eng();
    let s: Vec<Seq> = e2.process(7, &new(order(1, 0, Side::Buy, P, 1))).iter().map(|x| x.seq).collect();
    assert_eq!(s, vec![1, 2]);
    assert!(e2.process(8, &new(order(2, 0, Side::Buy, P, 1))).iter().all(|x| x.ts == 8));
}

// ------------------------------------------------------------------------------------------ T-2 FIFO within a class
#[test]
fn t02_fifo_within_class() {
    let mut e = eng();
    for id in 1..=1000 {
        run(&mut e, new(order(id, 0, Side::Buy, P, 1)));
    }
    let evs = run(&mut e, new(order(5000, 1, Side::Sell, P, 1000)));
    assert_eq!(executed(&evs), (1..=1000).collect::<Vec<_>>());
    assert!(e.book().is_empty());
}

// ------------------------------------------------------------------------------------------ T-3 partial fills
#[test]
fn t03_partial_fills() {
    let mut e = eng();
    run(&mut e, new(order(1, 1, Side::Sell, P, 100)));
    let evs = run(&mut e, new(order(2, 2, Side::Buy, P, 30)));
    assert_eq!(
        evs,
        vec![
            Event::Ack { id: 2, owner: 2 },
            Event::MdExecute { id: 1, side: Side::Sell, price: P, qty: 30, trade: 1 },
            Event::Fill { id: 1, owner: 1, trade: 1, price: P, qty: 30, leaves: 70, liq: Liquidity::Add },
            Event::Fill { id: 2, owner: 2, trade: 1, price: P, qty: 30, leaves: 0, liq: Liquidity::Remove },
        ]
    );
    let evs = run(&mut e, new(order(3, 2, Side::Buy, P, 100)));
    // 70 fill, 30 rests at P
    assert_eq!(kinds(&evs), vec!["Ack", "MdExecute", "Fill", "Fill", "MdAdd"]);
    assert_eq!(
        evs[3],
        Event::Fill { id: 3, owner: 2, trade: 2, price: P, qty: 70, leaves: 30, liq: Liquidity::Remove }
    );
    assert_eq!(evs[4], Event::MdAdd { id: 3, side: Side::Buy, price: P, qty: 30 });
}

// ------------------------------------------------------------------------------------------ T-4 multi-level sweep
#[test]
fn t04_multi_level_sweep() {
    let mut e = eng();
    run(&mut e, new(order(1, 1, Side::Sell, P + 2 * T, 10)));
    run(&mut e, new(order(2, 1, Side::Sell, P, 10)));
    run(&mut e, new(order(3, 1, Side::Sell, P + T, 10)));
    run(&mut e, new(order(4, 1, Side::Sell, P, 10)));
    let evs = run(&mut e, new(order(9, 2, Side::Buy, P + 2 * T, 45)));
    assert_eq!(executed(&evs), vec![2, 4, 3, 1]);
    let prices: Vec<Price> =
        evs.iter().filter_map(|x| if let Event::MdExecute { price, .. } = x { Some(*price) } else { None }).collect();
    assert_eq!(prices, vec![P, P, P + T, P + 2 * T]);
    assert_eq!(evs.last(), Some(&Event::MdAdd { id: 9, side: Side::Buy, price: P + 2 * T, qty: 5 }));
    assert_eq!(e.book().best_any(Side::Sell), None);
    assert_eq!(e.book().best_any(Side::Buy), Some(P + 2 * T));
}

// ------------------------------------------------------------------------------------------ T-5 cancels and priority
#[test]
fn t05_cancel_partial_cancel_priority() {
    let mut e = eng();
    run(&mut e, new(order(1, 1, Side::Buy, P, 100)));
    run(&mut e, new(order(2, 1, Side::Buy, P, 100)));
    let evs = run(&mut e, Inbound::ModifyQtyDown { owner: 1, id: 1, qty: 40 });
    assert_eq!(
        evs,
        vec![
            Event::CancelAck { id: 1, owner: 1, qty: 60 },
            Event::MdReduce { id: 1, side: Side::Buy, price: P, qty: 60 }
        ]
    );
    // partial cancel keeps priority: order 1 still executes first
    let evs = run(&mut e, new(order(3, 2, Side::Sell, P, 50)));
    assert_eq!(executed(&evs), vec![1, 2]);
    let evs = run(&mut e, Inbound::Cancel { owner: 1, id: 2 });
    assert_eq!(
        evs,
        vec![Event::CancelAck { id: 2, owner: 1, qty: 90 }, Event::MdDelete { id: 2, side: Side::Buy, price: P }]
    );
    assert!(e.book().is_empty());
    // modify to >= current size is rejected; modify to 0 is a cancel
    run(&mut e, new(order(4, 1, Side::Buy, P, 10)));
    assert_eq!(
        run(&mut e, Inbound::ModifyQtyDown { owner: 1, id: 4, qty: 10 }),
        vec![Event::CancelReject { id: 4, owner: 1, reason: CancelRejectReason::InvalidQty }]
    );
    assert_eq!(kinds(&run(&mut e, Inbound::ModifyQtyDown { owner: 1, id: 4, qty: 0 })), vec!["CancelAck", "MdDelete"]);
}

// ------------------------------------------------------------------------------------------ T-6 ids
#[test]
fn t06_duplicate_and_reused_ids() {
    let mut e = eng();
    run(&mut e, new(order(1, 3, Side::Buy, P, 10)));
    assert_eq!(
        run(&mut e, new(order(1, 3, Side::Buy, P, 10))),
        vec![Event::Reject { id: 1, owner: 3, reason: RejectReason::DuplicateId }]
    );
    run(&mut e, new(order(2, 4, Side::Sell, P, 10))); // fills order 1 (owner 3) completely
                                                      // finished strategy order ids stay reserved
    assert_eq!(
        run(&mut e, new(order(1, 3, Side::Buy, P, 10))),
        vec![Event::Reject { id: 1, owner: 3, reason: RejectReason::DuplicateId }]
    );
    // background ids are not tracked once finished (memory bound): re-use is accepted
    run(&mut e, new(order(10, 0, Side::Buy, P - T, 5)));
    run(&mut e, Inbound::Cancel { owner: 0, id: 10 });
    assert_eq!(kinds(&run(&mut e, new(order(10, 0, Side::Buy, P - T, 5)))), vec!["Ack", "MdAdd"]);
    // reserved seed id range
    assert_eq!(
        run(&mut e, new(order(SEED_ID_BASE + 1, 0, Side::Buy, P - T, 5))),
        vec![Event::Reject { id: SEED_ID_BASE + 1, owner: 0, reason: RejectReason::DuplicateId }]
    );
}

// ------------------------------------------------------------------------------------------ T-7 tick and size
#[test]
fn t07_tick_and_size_validation() {
    let mut e = eng();
    let r = |reason| vec![Event::Reject { id: 1, owner: 0, reason }];
    assert_eq!(run(&mut e, new(order(1, 0, Side::Buy, P + 1, 10))), r(RejectReason::Tick));
    assert_eq!(run(&mut e, new(order(1, 0, Side::Buy, 0, 10))), r(RejectReason::InvalidPrice));
    assert_eq!(run(&mut e, new(order(1, 0, Side::Buy, -100, 10))), r(RejectReason::InvalidPrice));
    assert_eq!(run(&mut e, new(order(1, 0, Side::Buy, P, 0))), r(RejectReason::Size));
    assert_eq!(run(&mut e, new(order(1, 0, Side::Buy, P, 1_000_001))), r(RejectReason::MaxSize));
    let mut o = order(1, 0, Side::Buy, P, 10);
    o.price = None;
    assert_eq!(run(&mut e, new(o.clone())), r(RejectReason::InvalidPrice));
    o.price = Some(P);
    o.display = Some(0);
    assert_eq!(run(&mut e, new(o.clone())), r(RejectReason::Size));
    o.display = Some(11);
    assert_eq!(run(&mut e, new(o)), r(RejectReason::Size));
    // sub-dollar grid is $0.0001
    assert_eq!(kinds(&run(&mut e, new(order(1, 0, Side::Buy, 9_999, 10)))), vec!["Ack", "MdAdd"]);
    assert_eq!(kinds(&run(&mut e, new(order(2, 0, Side::Sell, 10_050, 10)))), vec!["Reject"]);
}

// ------------------------------------------------------------------------------------------ T-8 priority classes
#[test]
fn t08_priority_classes() {
    let mut e = eng();
    run(&mut e, new(order(1, 0, Side::Buy, P, 10))); // displayed
    let mut h = order(2, 0, Side::Buy, P, 10);
    h.non_displayed = true;
    assert_eq!(run(&mut e, new(h)), vec![Event::Ack { id: 2, owner: 0 }]); // nothing published
    let mut elo = order(3, 0, Side::Buy, P, 10);
    elo.elo = true;
    run(&mut e, new(elo));
    run(&mut e, new(order(4, 0, Side::Buy, P, 10))); // displayed, later
    assert_eq!(e.book().level(Side::Buy, P).unwrap().disp, 30);
    assert_eq!(e.book().level(Side::Buy, P).unwrap().hidden, 10);
    let evs = run(&mut e, new(order(9, 1, Side::Sell, P, 40)));
    // ELO first, then displayed in time order, hidden last
    assert_eq!(executed(&evs), vec![3, 1, 4]);
    assert!(evs.contains(&Event::MdHiddenTrade { side: Side::Buy, price: P, qty: 10, trade: 4 }));
    assert!(evs.contains(&Event::Fill {
        id: 2,
        owner: 0,
        trade: 4,
        price: P,
        qty: 10,
        leaves: 0,
        liq: Liquidity::HiddenAdd
    }));
    // hidden-only better price: executes first (price priority), not published as best bid
    let mut e = eng();
    run(&mut e, new(order(1, 0, Side::Buy, P, 10)));
    let mut h = order(2, 0, Side::Buy, P + T, 10);
    h.non_displayed = true;
    run(&mut e, new(h));
    assert_eq!(e.book().best_displayed(Side::Buy), Some(P));
    assert_eq!(e.book().best_any(Side::Buy), Some(P + T));
    let evs = run(&mut e, new(order(9, 1, Side::Sell, P, 15)));
    assert_eq!(kinds(&evs), vec!["Ack", "MdHiddenTrade", "Fill", "Fill", "MdExecute", "Fill", "Fill"]);
}

// ------------------------------------------------------------------------------------------ T-9 order types
#[test]
fn t09_order_types() {
    // IOC partial, FOK
    let mut e = eng();
    run(&mut e, new(order(1, 0, Side::Sell, P, 30)));
    let mut ioc = order(2, 1, Side::Buy, P, 50);
    ioc.tif = Tif::Ioc;
    let evs = run(&mut e, new(ioc));
    assert_eq!(evs.last(), Some(&Event::Expired { id: 2, owner: 1, qty: 20, reason: ExpireReason::Ioc }));
    run(&mut e, new(order(3, 0, Side::Sell, P, 30)));
    let mut fok = order(4, 1, Side::Buy, P, 31);
    fok.tif = Tif::Fok;
    assert_eq!(
        run(&mut e, new(fok.clone())),
        vec![Event::Reject { id: 4, owner: 1, reason: RejectReason::FokUnfillable }]
    );
    fok.qty = 30;
    assert_eq!(kinds(&run(&mut e, new(fok))), vec!["Ack", "MdExecute", "Fill", "Fill"]);
    // FOK counts hidden interest
    let mut hs = order(5, 0, Side::Sell, P, 10);
    hs.non_displayed = true;
    run(&mut e, new(hs));
    let mut fok = order(6, 1, Side::Buy, P, 10);
    fok.tif = Tif::Fok;
    assert_eq!(kinds(&run(&mut e, new(fok))), vec!["Ack", "MdHiddenTrade", "Fill", "Fill"]);

    // post-only: reject, or slide one tick behind the opposite best
    let mut e = eng();
    run(&mut e, new(order(1, 0, Side::Sell, P, 10)));
    let mut po = order(2, 1, Side::Buy, P, 10);
    po.post_only = true;
    assert_eq!(
        run(&mut e, new(po.clone())),
        vec![Event::Reject { id: 2, owner: 1, reason: RejectReason::PostOnlyWouldTake }]
    );
    let mut prof = Profile::nasdaq_equity();
    prof.post_only_slide = true;
    let mut e2 = Engine::new(prof);
    e2.process(0, &new(order(1, 0, Side::Sell, P, 10)));
    let evs: Vec<Event> = e2.process(0, &new(po)).iter().map(|x| x.ev.clone()).collect();
    assert_eq!(
        evs,
        vec![Event::Ack { id: 2, owner: 1 }, Event::MdAdd { id: 2, side: Side::Buy, price: P - T, qty: 10 }]
    );

    // market orders: collar (5 % = 500 bps) and no-liquidity
    let mut e = eng();
    let mut m = order(1, 1, Side::Buy, 0, 10);
    m.ord_type = OrdType::Market;
    m.price = None;
    assert_eq!(
        run(&mut e, new(m.clone())),
        vec![
            Event::Ack { id: 1, owner: 1 },
            Event::Expired { id: 1, owner: 1, qty: 10, reason: ExpireReason::NoLiquidity }
        ]
    );
    run(&mut e, new(order(2, 0, Side::Sell, P, 5)));
    run(&mut e, new(order(3, 0, Side::Sell, P + 500 * T, 5))); // +5 % : at the collar, executable
    run(&mut e, new(order(4, 0, Side::Sell, P + 501 * T, 5))); // beyond the collar
    m.id = 5;
    m.qty = 20;
    let evs = run(&mut e, new(m));
    assert_eq!(executed(&evs), vec![2, 3]);
    assert_eq!(evs.last(), Some(&Event::Expired { id: 5, owner: 1, qty: 10, reason: ExpireReason::MarketRemainder }));

    // reserve (iceberg): display 10 of 30; refresh joins the tail behind a later displayed order
    let mut e = eng();
    let mut r = order(1, 0, Side::Sell, P, 30);
    r.display = Some(10);
    assert_eq!(run(&mut e, new(r))[1], Event::MdAdd { id: 1, side: Side::Sell, price: P, qty: 10 });
    run(&mut e, new(order(2, 0, Side::Sell, P, 5)));
    let evs = run(&mut e, new(order(3, 1, Side::Buy, P, 10)));
    assert_eq!(evs.last(), Some(&Event::MdAdd { id: 1, side: Side::Sell, price: P, qty: 10 }));
    let evs = run(&mut e, new(order(4, 1, Side::Buy, P, 7)));
    assert_eq!(executed(&evs), vec![2, 1]);
    assert_eq!(e.book().level(Side::Sell, P).unwrap().disp + e.book().level(Side::Sell, P).unwrap().hidden, 18);
}

// ------------------------------------------------------------------------------------------ T-10 replace
#[test]
fn t10_replace() {
    let mut e = eng();
    run(&mut e, new(order(1, 1, Side::Buy, P, 10)));
    run(&mut e, new(order(2, 2, Side::Buy, P, 10)));
    let evs = run(&mut e, Inbound::Replace { owner: 1, id: 1, new_id: 11, price: P, qty: 10 });
    assert_eq!(
        evs,
        vec![
            Event::MdDelete { id: 1, side: Side::Buy, price: P },
            Event::ReplaceAck { id: 1, new_id: 11, owner: 1 },
            Event::MdAdd { id: 11, side: Side::Buy, price: P, qty: 10 }
        ]
    );
    // lost priority: order 2 now executes first
    assert_eq!(executed(&run(&mut e, new(order(3, 3, Side::Sell, P, 15)))), vec![2, 11]);
    // crossing replace aggresses
    run(&mut e, new(order(4, 3, Side::Sell, P + T, 10)));
    let evs = run(&mut e, Inbound::Replace { owner: 1, id: 11, new_id: 12, price: P + T, qty: 15 });
    assert_eq!(kinds(&evs), vec!["MdDelete", "ReplaceAck", "MdExecute", "Fill", "Fill", "MdAdd"]);
    assert_eq!(evs.last(), Some(&Event::MdAdd { id: 12, side: Side::Buy, price: P + T, qty: 5 }));
    // unknown / finished / invalid
    assert_eq!(
        run(&mut e, Inbound::Replace { owner: 1, id: 99, new_id: 100, price: P, qty: 1 }),
        vec![Event::CancelReject { id: 99, owner: 1, reason: CancelRejectReason::Unknown }]
    );
    assert_eq!(
        run(&mut e, Inbound::Replace { owner: 1, id: 1, new_id: 101, price: P, qty: 1 }),
        vec![Event::CancelReject { id: 1, owner: 1, reason: CancelRejectReason::TooLate }]
    );
    assert_eq!(
        run(&mut e, Inbound::Replace { owner: 1, id: 12, new_id: 102, price: P + 1, qty: 1 }),
        vec![Event::Reject { id: 102, owner: 1, reason: RejectReason::Tick }]
    );
    assert!(e.book().get(12).is_some(), "old order kept after a rejected replace");
    // replace keeps the class: a non-displayed order stays non-displayed
    let mut h = order(20, 1, Side::Sell, P + 5 * T, 10);
    h.non_displayed = true;
    run(&mut e, new(h));
    assert_eq!(
        run(&mut e, Inbound::Replace { owner: 1, id: 20, new_id: 21, price: P + 6 * T, qty: 8 }),
        vec![Event::ReplaceAck { id: 20, new_id: 21, owner: 1 }]
    );
}

// ------------------------------------------------------------------------------------------ T-11 rejections, band, STP
#[test]
fn t11_band_stp_session_rejections() {
    let mut e = eng();
    run(&mut e, Inbound::SetBand { lo: Some(P - 10 * T), hi: Some(P + 10 * T) });
    assert_eq!(
        run(&mut e, new(order(1, 0, Side::Buy, P + 11 * T, 1))),
        vec![Event::Reject { id: 1, owner: 0, reason: RejectReason::PriceBand }]
    );
    assert_eq!(kinds(&run(&mut e, new(order(2, 0, Side::Buy, P - 11 * T, 1)))), vec!["Ack", "MdAdd"]);
    assert_eq!(
        run(&mut e, new(order(3, 0, Side::Sell, P - 11 * T, 1))),
        vec![Event::Reject { id: 3, owner: 0, reason: RejectReason::PriceBand }]
    );
    // market buy capped at the band
    run(&mut e, Inbound::SetBand { lo: None, hi: Some(P + T) });
    run(&mut e, new(order(4, 0, Side::Sell, P, 1)));
    run(&mut e, new(order(5, 0, Side::Sell, P + 2 * T, 1)));
    let mut m = order(6, 1, Side::Buy, 0, 2);
    m.ord_type = OrdType::Market;
    let evs = run(&mut e, new(m));
    assert_eq!(executed(&evs), vec![4]);

    // STP cancel-newest (default)
    let mut e = eng();
    let mut s = order(1, 1, Side::Sell, P, 10);
    s.stp = Some(7);
    run(&mut e, new(s));
    let mut b = order(2, 2, Side::Buy, P, 10);
    b.stp = Some(7);
    assert_eq!(
        run(&mut e, new(b.clone())),
        vec![Event::Ack { id: 2, owner: 2 }, Event::Expired { id: 2, owner: 2, qty: 10, reason: ExpireReason::Stp }]
    );
    assert!(e.book().get(1).is_some());
    // STP cancel-oldest: resting order expires, aggressor continues
    let mut prof = Profile::nasdaq_equity();
    prof.stp_mode = StpMode::CancelOldest;
    let mut e = Engine::new(prof);
    let mut s = order(1, 1, Side::Sell, P, 10);
    s.stp = Some(7);
    e.process(0, &new(s));
    e.process(0, &new(order(3, 3, Side::Sell, P, 10)));
    let evs: Vec<Event> = e.process(0, &new(b)).iter().map(|x| x.ev.clone()).collect();
    assert_eq!(kinds(&evs), vec!["Ack", "Expired", "MdDelete", "MdExecute", "Fill", "Fill"]);
    assert_eq!(executed(&evs), vec![3]);

    // session: halted rejects new orders but accepts cancels
    let mut e = eng();
    run(&mut e, new(order(1, 1, Side::Buy, P, 10)));
    assert_eq!(
        run(&mut e, Inbound::Session { cmd: SessionCmd::Halt }),
        vec![Event::MdSession { state: SessionState::Halted }]
    );
    assert_eq!(
        run(&mut e, new(order(2, 1, Side::Buy, P, 10))),
        vec![Event::Reject { id: 2, owner: 1, reason: RejectReason::Session }]
    );
    assert_eq!(kinds(&run(&mut e, Inbound::Cancel { owner: 1, id: 1 })), vec!["CancelAck", "MdDelete"]);
}

// ------------------------------------------------------------------------------------------ T-12 session machine
#[test]
fn t12_session_machine() {
    let mut e = eng();
    run(&mut e, new(order(2, 1, Side::Buy, P, 10)));
    run(&mut e, new(order(1, 1, Side::Sell, P + T, 10)));
    let mut h = order(3, 2, Side::Buy, P - T, 10);
    h.non_displayed = true;
    run(&mut e, new(h));
    assert!(run(&mut e, Inbound::Session { cmd: SessionCmd::Resume }).is_empty()); // invalid: ignored
    assert!(run(&mut e, Inbound::Session { cmd: SessionCmd::Open }).is_empty());
    run(&mut e, Inbound::Session { cmd: SessionCmd::Halt });
    run(&mut e, Inbound::Session { cmd: SessionCmd::Resume });
    assert_eq!(e.session(), SessionState::Continuous);
    let evs = run(&mut e, Inbound::Session { cmd: SessionCmd::Close });
    // expiry in priority-entry order, private before public, then the session message
    assert_eq!(
        evs,
        vec![
            Event::Expired { id: 2, owner: 1, qty: 10, reason: ExpireReason::SessionClose },
            Event::MdDelete { id: 2, side: Side::Buy, price: P },
            Event::Expired { id: 1, owner: 1, qty: 10, reason: ExpireReason::SessionClose },
            Event::MdDelete { id: 1, side: Side::Sell, price: P + T },
            Event::Expired { id: 3, owner: 2, qty: 10, reason: ExpireReason::SessionClose },
            Event::MdSession { state: SessionState::Closed },
        ]
    );
    assert!(e.book().is_empty());
    assert_eq!(
        run(&mut e, Inbound::Session { cmd: SessionCmd::Open }),
        vec![Event::MdSession { state: SessionState::Continuous }]
    );
}

// ------------------------------------------------------------------------------------------ T-16 owner equivalence
#[test]
fn t16_strategy_and_background_orders_are_equivalent() {
    let script = |owner: OwnerId| {
        let mut e = eng();
        let mut out = Vec::new();
        for m in [
            new(order(1, 0, Side::Sell, P, 10)),
            new(order(2, owner, Side::Sell, P, 10)),
            new(order(3, 0, Side::Sell, P, 10)),
            new(order(4, 9, Side::Buy, P, 25)),
        ] {
            out.extend(e.process(0, &m).iter().map(|x| {
                let mut ev = x.ev.clone();
                // erase the owner field: everything else must be identical
                match &mut ev {
                    Event::Ack { owner, .. } | Event::Fill { owner, .. } => *owner = 0,
                    _ => {}
                }
                ev
            }));
        }
        out
    };
    assert_eq!(script(0), script(42));
}

// ------------------------------------------------------------------------------------------ T-17 races (engine part)
#[test]
fn t17_cancel_after_fill() {
    let mut e = eng();
    run(&mut e, new(order(1, 3, Side::Buy, P, 10)));
    run(&mut e, new(order(2, 0, Side::Buy, P, 10)));
    run(&mut e, new(order(3, 4, Side::Sell, P, 20)));
    assert_eq!(
        run(&mut e, Inbound::Cancel { owner: 3, id: 1 }),
        vec![Event::CancelReject { id: 1, owner: 3, reason: CancelRejectReason::TooLate }]
    );
    // a finished order cancelled by another owner is Unknown to that owner
    assert_eq!(
        run(&mut e, Inbound::Cancel { owner: 5, id: 1 }),
        vec![Event::CancelReject { id: 1, owner: 5, reason: CancelRejectReason::Unknown }]
    );
    // background orders are not tracked once finished
    assert_eq!(
        run(&mut e, Inbound::Cancel { owner: 0, id: 2 }),
        vec![Event::CancelReject { id: 2, owner: 0, reason: CancelRejectReason::Unknown }]
    );
    // live order of another owner cannot be cancelled
    run(&mut e, new(order(5, 3, Side::Buy, P, 10)));
    assert_eq!(
        run(&mut e, Inbound::Cancel { owner: 4, id: 5 }),
        vec![Event::CancelReject { id: 5, owner: 4, reason: CancelRejectReason::Unknown }]
    );
}

// ------------------------------------------------------------------------------------------ mass cancel
#[test]
fn mass_cancel_in_priority_order() {
    let mut e = eng();
    run(&mut e, new(order(3, 1, Side::Sell, P + T, 1)));
    run(&mut e, new(order(1, 1, Side::Buy, P, 1)));
    run(&mut e, new(order(2, 2, Side::Buy, P, 1)));
    let evs = run(&mut e, Inbound::MassCancel { owner: 1, side: None });
    assert_eq!(kinds(&evs), vec!["CancelAck", "MdDelete", "CancelAck", "MdDelete"]);
    assert_eq!(evs[0], Event::CancelAck { id: 3, owner: 1, qty: 1 });
    assert_eq!(e.book().len(), 1);
}

// ------------------------------------------------------------------------------------------ replay mode
#[test]
fn replay_mode_and_seeds() {
    let mut e = eng();
    e.replay(0, &ReplayMsg::Add { id: 1, side: Side::Buy, price: P, qty: 100 });
    e.replay(0, &ReplayMsg::Add { id: 2, side: Side::Buy, price: P, qty: 50 });
    // unknown id at P: pre-data volume becomes a seed ahead of every known order
    e.replay(0, &ReplayMsg::Execute { id: 77, side: Side::Buy, price: P, qty: 30 });
    assert_eq!(e.stats.seeded_qty, 30);
    assert_eq!(e.book().level(Side::Buy, P).unwrap().disp, 150);
    e.seed_front(Side::Buy, P, 20);
    let q = e.book().queue(Side::Buy, P, PriorityClass::Displayed);
    assert!(e.book().node(q[0]).seed);
    assert_eq!(e.book().node(q[0]).disp, 20);
    assert_eq!(e.book().first_nonseed(Side::Buy, P, PriorityClass::Displayed), e.book().get(1));
    e.replay(0, &ReplayMsg::Reduce { id: 1, side: Side::Buy, price: P, qty: 40 });
    e.replay(0, &ReplayMsg::Delete { id: 2, side: Side::Buy, price: P, qty: 50 });
    e.replay(0, &ReplayMsg::Execute { id: 1, side: Side::Buy, price: P, qty: 60 });
    assert_eq!(e.book().level(Side::Buy, P).unwrap().disp, 20);
    assert_eq!(e.stats.replay_anomalies, 0);
    e.replay(0, &ReplayMsg::Delete { id: 78, side: Side::Buy, price: P, qty: 20 });
    assert!(e.book().is_empty());
    e.check_invariants().unwrap();
}
