//! Accounting, order state and risk checks (Stage 8 increment 1): T-18 and A-1…A-6.

use mscl_core::*;
use mscl_kernel::account::{Account, FeeSchedule, OrdStatus, RiskLimits, RiskRule};
use mscl_kernel::latency::LatencyProfile;
use mscl_kernel::rng::streams;
use mscl_kernel::testkit::{ChaosAgent, PoissonNoise};
use mscl_kernel::*;
use mscl_profile::Profile;
use std::cell::RefCell;
use std::rc::Rc;

const T0: TsNs = 34_200_000_000_000;
const SEC: TsNs = 1_000_000_000;
const CENTER: Price = 1_000_000;

fn fees() -> FeeSchedule {
    // made-up test values (not a venue schedule): take 30.0, make 20.0, hidden make 10.5 price units / share
    FeeSchedule {
        take_fee_milli: 30_000,
        make_rebate_milli: 20_000,
        hidden_make_rebate_milli: 10_500,
        source: "test values".into(),
    }
}

fn rep(r: Report) -> ExecReport {
    ExecReport { engine_ts: 0, seq: 0, r }
}

fn fill(cl: ClOrdId, trade: u64, price: Price, qty: Qty, leaves: Qty, liq: Liquidity) -> ExecReport {
    rep(Report::Fill { cl, id: 100 + cl, trade, price, qty, leaves, liq })
}

fn new(cl: ClOrdId, spec: OrderSpec) -> Action {
    Action::New { cl, spec }
}

// ------------------------------------------------------------------------------------------------ A-1 FIFO

/// A-1: FIFO realised P&L, fees and the identity on a hand-computed sequence, including a position flip.
#[test]
fn a1_fifo_pnl_and_fees() {
    let mut a = Account::new(fees(), RiskLimits::default());
    a.on_action(0, &new(1, OrderSpec::limit(Side::Buy, 100_000, 100)));
    a.on_action(0, &new(2, OrderSpec::limit(Side::Buy, 120_000, 50)));
    a.on_action(0, &new(3, OrderSpec::limit(Side::Sell, 150_000, 200)));
    a.on_report(1, &fill(1, 1, 100_000, 100, 0, Liquidity::Add));
    a.on_report(2, &fill(2, 2, 120_000, 50, 0, Liquidity::Remove));
    a.on_report(3, &fill(3, 3, 150_000, 120, 80, Liquidity::HiddenAdd));
    // closes 100 @ 100_000 and 20 @ 120_000: (150k-100k)*100 + (150k-120k)*20 = 5_600_000
    assert_eq!(a.realised_milli, 5_600_000 * 1000);
    assert_eq!(a.position, 30);
    assert_eq!(a.lots.iter().copied().collect::<Vec<_>>(), vec![(120_000, 30)]);
    a.on_report(4, &fill(3, 4, 140_000, 80, 0, Liquidity::Add));
    // closes the remaining 30 @ 120_000 (+600_000) and opens a short lot of 50 @ 140_000
    assert_eq!(a.realised_milli, (5_600_000 + 600_000) * 1000);
    assert_eq!(a.position, -50);
    assert_eq!(a.lots.iter().copied().collect::<Vec<_>>(), vec![(140_000, -50)]);
    // fees: rebate 100*20 + take 50*30 + hidden rebate 120*10.5 + rebate 80*20 (milli)
    let fee = -100 * 20_000 + 50 * 30_000 - 120 * 10_500 - 80 * 20_000;
    assert_eq!(a.fees_milli, fee);
    assert_eq!(a.cash_milli, (-100 * 100_000 - 50 * 120_000 + 200 * 150_000 - 80 * 10_000) as i128 * 1000 - fee);
    assert_eq!(a.order(3).unwrap().status, OrdStatus::Filled);
    a.audit().unwrap();
    // C + q·P = realised − fees + unrealised for any mark
    for p in [0.0, 139_000.0, 151_234.5] {
        let lhs = a.equity(p);
        let rhs = a.realised() - a.fees_paid() + a.unrealised(p);
        assert!((lhs - rhs).abs() < 1e-6, "mark {p}: {lhs} vs {rhs}");
    }
}

// ------------------------------------------------------------------------------------------------ A-2 states

/// A-2: order states from actions and reports: ack, partial fill, cancel; replace; refused replace; reject; expiry.
#[test]
fn a2_order_states() {
    let mut a = Account::new(FeeSchedule::default(), RiskLimits::default());
    a.on_action(0, &new(1, OrderSpec::limit(Side::Buy, 100_000, 300)));
    assert_eq!(a.order(1).unwrap().status, OrdStatus::PendingNew);
    a.on_report(1, &rep(Report::Ack { cl: 1, id: 101 }));
    assert_eq!((a.order(1).unwrap().status, a.order(1).unwrap().id), (OrdStatus::Live, Some(101)));
    a.on_report(2, &fill(1, 1, 100_000, 100, 200, Liquidity::Add));
    a.on_action(3, &Action::Cancel { cl: 1 });
    assert!(a.order(1).unwrap().cancel_pending);
    a.on_report(4, &fill(1, 2, 100_000, 50, 150, Liquidity::Add)); // fill racing the cancel
    a.on_report(5, &rep(Report::CancelAck { cl: 1, id: 101, qty: 150 }));
    let o = a.order(1).unwrap();
    assert_eq!((o.status, o.filled, o.leaves, o.cancel_pending), (OrdStatus::Cancelled, 150, 0, false));

    // replace: old → Replaced, new → Live with the new id
    a.on_action(6, &new(2, OrderSpec::limit(Side::Sell, 110_000, 100)));
    a.on_report(7, &rep(Report::Ack { cl: 2, id: 102 }));
    a.on_action(8, &Action::Replace { cl: 2, new_cl: 3, price: 111_000, qty: 80 });
    assert_eq!(a.order(2).unwrap().replace_pending, Some(3));
    a.on_report(9, &rep(Report::ReplaceAck { cl: 2, new_cl: 3, new_id: 103 }));
    assert_eq!(a.order(2).unwrap().status, OrdStatus::Replaced);
    assert_eq!(a.order(2).unwrap().replaced_by, Some(3));
    let n = a.order(3).unwrap();
    assert_eq!((n.status, n.id, n.price, n.leaves, n.replaces), (OrdStatus::Live, Some(103), Some(111_000), 80, Some(2)));

    // a replace refused because the order filled: the replacement was never created
    a.on_action(10, &Action::Replace { cl: 3, new_cl: 4, price: 112_000, qty: 80 });
    a.on_report(11, &fill(3, 3, 111_000, 80, 0, Liquidity::Add));
    a.on_report(
        12,
        &rep(Report::CancelReject { cl: 3, reason: CancelRejectReason::TooLate, new_cl: Some(4) }),
    );
    assert_eq!(a.order(3).unwrap().status, OrdStatus::Filled);
    assert_eq!(a.order(3).unwrap().replace_pending, None);
    assert_eq!(a.order(4).unwrap().status, OrdStatus::Rejected);

    // reject, IOC expiry
    a.on_action(13, &new(5, OrderSpec::limit(Side::Buy, 100_001, 100)));
    a.on_report(14, &rep(Report::Reject { cl: 5, reason: RejectReason::Tick }));
    assert_eq!(a.order(5).unwrap().status, OrdStatus::Rejected);
    a.on_action(15, &new(6, OrderSpec::limit(Side::Buy, 100_000, 100).ioc()));
    a.on_report(16, &fill(6, 4, 100_000, 40, 60, Liquidity::Remove));
    a.on_report(17, &rep(Report::Expired { cl: 6, id: 106, qty: 60, reason: ExpireReason::Ioc }));
    let o = a.order(6).unwrap();
    assert_eq!((o.status, o.filled, o.leaves), (OrdStatus::Expired, 40, 0));
    assert_eq!(a.open_orders().count(), 0);
    assert_eq!(a.position, 150 - 80 + 40);
    a.audit().unwrap();
}

// ------------------------------------------------------------------------------------------------ A-3 risk rules

/// A-3: each risk rule blocks what it should and nothing else; cancels are never blocked.
#[test]
fn a3_risk_rules() {
    let lim = |f: fn(&mut RiskLimits)| {
        let mut l = RiskLimits::default();
        f(&mut l);
        Account::new(FeeSchedule::default(), l)
    };
    let buy = |cl, p, q| new(cl, OrderSpec::limit(Side::Buy, p, q));
    let mid = Some(1_000_000.0);
    let rule = |r: Option<(ClOrdId, RiskRule, String)>| r.map(|x| x.1);

    let mut a = lim(|l| l.max_order_qty = Some(500));
    assert_eq!(rule(a.check(0, &buy(1, 999_900, 500), mid)), None);
    assert_eq!(rule(a.check(0, &buy(2, 999_900, 501), mid)), Some(RiskRule::MaxOrderQty));

    let mut a = lim(|l| l.collar_bps = Some(50.0)); // 0.5 % of $100 = 5_000 units
    assert_eq!(rule(a.check(0, &buy(1, 995_000, 1), mid)), None);
    assert_eq!(rule(a.check(0, &buy(2, 994_999, 1), mid)), Some(RiskRule::PriceCollar));
    assert_eq!(rule(a.check(0, &buy(3, 999_900, 1), None)), Some(RiskRule::NoReferencePrice));
    assert_eq!(rule(a.check(0, &new(4, OrderSpec::market(Side::Buy, 1)), None)), None, "market orders not collared");

    // worst case = position + open same-side quantity + the new order
    let mut a = lim(|l| l.max_position = Some(1_000));
    a.on_action(0, &buy(1, 999_900, 600));
    assert_eq!(rule(a.check(0, &buy(2, 999_900, 400), mid)), None);
    assert_eq!(rule(a.check(0, &buy(3, 999_900, 401), mid)), Some(RiskRule::MaxPosition));
    assert_eq!(rule(a.check(0, &new(4, OrderSpec::limit(Side::Sell, 1_000_100, 1_000)), mid)), None);
    // a replace counts instead of the order it replaces
    assert_eq!(rule(a.check(0, &Action::Replace { cl: 1, new_cl: 5, price: 999_800, qty: 1_000 }, mid)), None);
    assert_eq!(
        rule(a.check(0, &Action::Replace { cl: 1, new_cl: 6, price: 999_800, qty: 1_001 }, mid)),
        Some(RiskRule::MaxPosition)
    );

    let mut a = lim(|l| l.max_open_orders = Some(2));
    a.on_action(0, &buy(1, 999_900, 1));
    assert_eq!(rule(a.check(0, &buy(2, 999_900, 1), mid)), None);
    a.on_action(0, &buy(2, 999_900, 1));
    assert_eq!(rule(a.check(0, &buy(3, 999_900, 1), mid)), Some(RiskRule::MaxOpenOrders));
    assert_eq!(rule(a.check(0, &Action::Cancel { cl: 1 }, mid)), None);
    assert_eq!(rule(a.check(0, &Action::MassCancel { side: None }, mid)), None);

    // 3 orders per second: the 4th within 1 s is blocked, a later one passes
    let mut a = lim(|l| l.max_orders_per_s = Some(3));
    for (k, t) in [0, 100, 200].iter().enumerate() {
        let act = buy(k as u64 + 1, 999_900, 1);
        assert_eq!(rule(a.check(*t, &act, mid)), None);
        a.on_action(*t, &act);
    }
    assert_eq!(rule(a.check(SEC - 1, &buy(9, 999_900, 1), mid)), Some(RiskRule::MessageRate));
    assert_eq!(rule(a.check(SEC + 1, &buy(10, 999_900, 1), mid)), None);

    // kill switch: equity falls 600 units below its peak with a limit of 500
    let mut a = lim(|l| l.max_drawdown = Some(500.0));
    a.on_action(0, &buy(1, 1_000_000, 10));
    a.on_report(1, &fill(1, 1, 1_000_000, 10, 0, Liquidity::Remove));
    assert_eq!(rule(a.check(2, &buy(2, 1_000_000, 1), Some(1_000_000.0))), None); // peak 0
    assert_eq!(rule(a.check(3, &buy(3, 999_960, 1), Some(999_960.0))), None); // drawdown 400
    assert_eq!(rule(a.check(4, &buy(4, 999_940, 1), Some(999_940.0))), Some(RiskRule::KillSwitch)); // 600
    assert!(a.killed);
    assert_eq!(rule(a.check(5, &buy(5, 1_000_000, 1), Some(1_000_000.0))), Some(RiskRule::KillSwitch), "stays engaged");
    assert_eq!(rule(a.check(5, &Action::Cancel { cl: 1 }, mid)), None);
}

// ------------------------------------------------------------------------------------------------ A-4 kernel path

/// Submits on start: one order too large for its limit, one valid; records its reports with their delivery time.
struct TwoOrders {
    got: Rc<RefCell<Vec<(TsNs, Report)>>>,
    pos_seen: Rc<RefCell<Vec<i64>>>,
}
impl Agent for TwoOrders {
    fn on_start(&mut self, cx: &mut Ctx) {
        cx.submit(OrderSpec::limit(Side::Buy, CENTER, 1_000));
        cx.submit(OrderSpec::limit(Side::Buy, CENTER, 100).ioc());
    }
    fn on_report(&mut self, cx: &mut Ctx, r: &ExecReport) {
        self.got.borrow_mut().push((cx.now(), r.r.clone()));
        self.pos_seen.borrow_mut().push(cx.account().position);
    }
}

#[derive(Default)]
struct Arrivals(Rc<RefCell<Vec<Inbound>>>);
impl Recorder for Arrivals {
    fn arrival(&mut self, _t: TsNs, _src: u32, m: &Inbound) {
        self.0.borrow_mut().push(m.clone());
    }
}

/// A-4: a blocked order never reaches the engine; its RiskReject is delivered locally at the decision time; the
/// account the strategy reads in a callback already includes the report being delivered.
#[test]
fn a4_risk_reject_is_local_and_never_sent() {
    let mut sim = Sim::new(Profile::nasdaq_equity(), SimConfig { seed: 3, run: 0, start_ns: T0, first_order_id: 1_000 });
    // a resting sell for the IOC to hit
    sim.add_script(vec![TimedInbound {
        ts: T0,
        msg: Inbound::New(NewOrder {
            id: 1,
            owner: BACKGROUND_OWNER,
            side: Side::Sell,
            ord_type: OrdType::Limit,
            price: Some(CENTER),
            qty: 500,
            display: None,
            tif: Tif::Day,
            post_only: false,
            non_displayed: false,
            elo: false,
            stp: None,
        }),
    }]);
    let got = Rc::new(RefCell::new(Vec::new()));
    let pos = Rc::new(RefCell::new(Vec::new()));
    let o = sim.add_agent(
        Box::new(TwoOrders { got: got.clone(), pos_seen: pos.clone() }),
        AgentCfg { latency: LatencyProfile::constant(50_000), sub: Subscription::L1 },
    );
    sim.set_account(o, fees(), RiskLimits { max_order_qty: Some(500), ..Default::default() });
    let arr = Rc::new(RefCell::new(Vec::new()));
    sim.set_recorder(Box::new(Arrivals(arr.clone())));
    sim.run_until(T0 + SEC);
    let got = got.borrow();
    assert_eq!(got[0], (T0, Report::RiskReject { cl: 1, rule: RiskRule::MaxOrderQty }), "local, no latency");
    let agent_arrivals = arr.borrow().iter().filter(|m| matches!(m, Inbound::New(n) if n.owner == o)).count();
    assert_eq!(agent_arrivals, 1, "only the valid order reaches the engine");
    assert!(got.iter().any(|(_, r)| matches!(r, Report::Fill { cl: 2, qty: 100, .. })), "{got:?}");
    assert_eq!(*pos.borrow().last().unwrap(), 100);
    let acct = sim.account(o);
    let a = acct.borrow();
    assert_eq!(a.order(1).unwrap().status, OrdStatus::RiskRejected);
    assert_eq!(a.order(2).unwrap().status, OrdStatus::Filled);
    assert_eq!(a.risk_events.len(), 1);
    assert_eq!(a.fees_milli, 100 * 30_000);
    a.audit().unwrap();
}

// ------------------------------------------------------------------------------------------------ T-18

/// (engine time, owner, trade id, price, qty, liquidity)
type EngineFill = (TsNs, OwnerId, u64, Price, Qty, Liquidity);
#[derive(Default)]
struct EngineFills(Rc<RefCell<Vec<EngineFill>>>);
impl Recorder for EngineFills {
    fn engine(&mut self, evs: &[Envelope]) {
        for e in evs {
            if let Event::Fill { owner, trade, price, qty, liq, .. } = e.ev {
                self.0.borrow_mut().push((e.ts, owner, trade, price, qty, liq));
            }
        }
    }
}

/// T-18: four ChaosAgents trade for 60 s against Poisson noise with fees. For every agent:
/// * the account identity holds exactly (`Account::audit`);
/// * every booked fill is an engine fill of that agent (trade id, price, qty, liquidity), and every engine fill
///   older than 1 s at the end is booked (later ones may still be in flight);
/// * fees follow the schedule by liquidity flag.
#[test]
fn t18_accounting_identity_under_chaos() {
    let mut sim = Sim::new(Profile::nasdaq_equity(), SimConfig { seed: 18, run: 1, start_ns: T0, first_order_id: 1 });
    let k = sim.key();
    sim.add_background(Box::new(PoissonNoise::new(
        k.stream(streams::LA_ARRIVALS, 0),
        k.stream(streams::LA_MARKS, 0),
        4_000.0,
        CENTER,
    )));
    let mut owners = Vec::new();
    for (j, sub) in [Subscription::Mbo, Subscription::L1, Subscription::Mbp { depth: 3 }, Subscription::Mbo]
        .into_iter()
        .enumerate()
    {
        let lat = ["colo_fast", "colo_typical", "remote", "colo_typical"][j];
        let o = sim.add_agent(
            Box::new(ChaosAgent::new(1_000_000.0, CENTER, 100, 0.3, false)),
            AgentCfg { latency: LatencyProfile::builtin(lat).unwrap(), sub },
        );
        sim.set_account(o, fees(), RiskLimits::default());
        owners.push(o);
    }
    let ef = Rc::new(RefCell::new(Vec::new()));
    sim.set_recorder(Box::new(EngineFills(ef.clone())));
    let end = T0 + 60 * SEC;
    sim.run_until(end);
    let ef = ef.borrow();
    for o in owners {
        let acct = sim.account(o);
        let a = acct.borrow();
        a.audit().unwrap_or_else(|e| panic!("owner {o}: {e}"));
        assert!(a.fills.len() > 50, "owner {o}: only {} fills", a.fills.len());
        let mine: Vec<_> = ef.iter().filter(|f| f.1 == o).collect();
        for f in &a.fills {
            assert!(
                mine.iter().any(|m| m.2 == f.trade && m.3 == f.price && m.4 == f.qty && m.5 == f.liq),
                "owner {o}: booked fill {f:?} is not an engine fill"
            );
            assert!(f.t >= f.engine_ts, "booked before it happened");
        }
        for m in mine.iter().filter(|m| m.0 < end - SEC) {
            assert!(a.fills.iter().any(|f| f.trade == m.2 && f.qty == m.4), "owner {o}: engine fill {m:?} not booked");
        }
        let liq_fee: i128 = a.fills.iter().map(|f| fees().fee_milli(f.liq, f.qty)).sum();
        assert_eq!(liq_fee, a.fees_milli);
    }
}

// ------------------------------------------------------------------------------------------------ A-5 passivity

fn hashed(seed: u64, with_accounts: bool) -> String {
    let mut sim = Sim::new(Profile::nasdaq_equity(), SimConfig { seed, run: 0, start_ns: T0, first_order_id: 1 });
    let k = sim.key();
    sim.add_background(Box::new(PoissonNoise::new(
        k.stream(streams::LA_ARRIVALS, 0),
        k.stream(streams::LA_MARKS, 0),
        3_000.0,
        CENTER,
    )));
    for lat in ["colo_fast", "remote"] {
        let o = sim.add_agent(
            Box::new(ChaosAgent::new(1_000_000.0, CENTER, 100, 0.3, false)),
            AgentCfg { latency: LatencyProfile::builtin(lat).unwrap(), sub: Subscription::Mbo },
        );
        if with_accounts {
            sim.set_account(o, fees(), RiskLimits::default());
        }
    }
    let h = Rc::new(RefCell::new(HashRecorder::default()));
    struct Shared(Rc<RefCell<HashRecorder>>);
    impl Recorder for Shared {
        fn arrival(&mut self, t: TsNs, s: u32, m: &Inbound) {
            self.0.borrow_mut().arrival(t, s, m)
        }
        fn engine(&mut self, e: &[Envelope]) {
            self.0.borrow_mut().engine(e)
        }
        fn action(&mut self, o: OwnerId, a: TsNs, b: TsNs, c: TsNs, x: &Action) {
            self.0.borrow_mut().action(o, a, b, c, x)
        }
        fn reports(&mut self, o: OwnerId, t: TsNs, r: &[ExecReport]) {
            self.0.borrow_mut().reports(o, t, r)
        }
    }
    sim.set_recorder(Box::new(Shared(h.clone())));
    sim.run_until(T0 + 20 * SEC);
    let s = h.borrow().hex();
    s
}

/// A-5: accounts with fees and no limits are passive: the event log is identical with and without them.
#[test]
fn a5_accounts_without_limits_are_passive() {
    for seed in [1, 2] {
        assert_eq!(hashed(seed, false), hashed(seed, true));
    }
}
