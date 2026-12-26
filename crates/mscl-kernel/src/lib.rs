//! Discrete-event kernel (`software_architecture.md` §3, `simulator_architecture.md` §4).
//!
//! **Event loop.** One simulation = one engine, one market-data publisher, any number of agents (strategies),
//! background components and scripted sources, ordered by a single priority queue. Single-threaded, no wall clock.
//!
//! **Total order.** Every kernel event has the key (time, tie, source, n):
//! * *arrivals at the engine* get a random tie key from the TIE stream, addressed by (source, the source's message
//!   index). Same-nanosecond arrivals from different sources are ordered randomly but reproducibly (AS-04), and
//!   adding a source does not change any other source's keys;
//! * consecutive same-nanosecond messages of one source keep their tie key, so one source's messages are never
//!   reordered (FIFO channel);
//! * deliveries, timers and snapshot ticks use tie 0, so at equal time they precede arrivals. They are causally
//!   independent of the engine at that instant; the rule only fixes a deterministic order.
//!
//! **Channels.** Each agent has three FIFO channels, like an OUCH / FIX session and a sequenced multicast feed:
//! * order entry: arrival = max(decision + compute + entry-or-cancel latency, previous arrival). A cancel can never
//!   overtake the order it cancels;
//! * execution reports: delivery = max(engine time + ack latency, previous delivery);
//! * market data: delivery = max(engine time + feed latency, previous delivery). One latency draw per engine batch
//!   (one packet), so a packet is never split.
//!
//! **Identity.** Exchange order ids come from one global counter, assigned when a message reaches the engine
//! (Nasdaq-style order reference numbers). Agents use client order ids; the kernel maps them. Ids therefore carry no
//! information about owners, which is required by the information firewall (`strategy_interface.md` §4).
//!
//! **Firewall.** Agents get a `Ctx`: local time, their `LocalBook` (built only from messages delivered to them),
//! their own RNG stream and the action methods. Background components get `BgView`, which reads the engine's book
//! directly (AS-05); that type is never exposed to strategies or to the Python bindings.

pub mod account;
pub mod latency;
pub mod rng;
pub mod testkit;

use account::{Account, FeeSchedule, RiskLimits, RiskRule};
use latency::{Latency, LatencyProfile, ACK, CANCEL, COMPUTE, ENTRY, FEED};
use mscl_book::Book;
use mscl_core::*;
use mscl_engine::{Engine, ReplayMsg};
pub use mscl_md::{Batch, LocalBook, MdMsg, PublicBook, PublicIds, Publisher, Subscription};
use mscl_profile::Profile;
use rng::{streams, Key, Stream};
use rustc_hash::FxHashMap;
use serde::{Deserialize, Serialize};
use std::cell::{Ref, RefCell};
use std::cmp::Ordering;
use std::collections::{BinaryHeap, VecDeque};
use std::rc::Rc;

/// Client order id, chosen by the agent's `Ctx` (unique per agent).
pub type ClOrdId = u64;

/// Source ids (ordering keys and tie-key sub-streams). Agents use their owner id (1, 2, …).
pub const BG_SRC_BASE: u32 = 1 << 20;
pub const SCRIPT_SRC_BASE: u32 = 1 << 21;
/// Real message streams (`add_replay`).
pub const REPLAY_SRC_BASE: u32 = 1 << 22;
/// Kernel-assigned order ids start at least here when a real stream is replayed (real ITCH order references are
/// far below), so simulated and real ids never collide.
pub const REPLAY_FIRST_SIM_ID: OrderId = 1 << 40;
const SNAP_SRC: u32 = u32::MAX - 1;
const DELIVERY_SRC: u32 = u32::MAX;
/// Window of the venue message rate used by load-dependent latency (eq. 14).
pub const RATE_WINDOW_NS: TsNs = 100_000_000;
/// Background STP groups must be at or above this value; agents' STP group is their owner id.
pub const BG_STP_BASE: u32 = 1 << 31;

// ===================================================================================================== agent API

/// What a strategy asks for when it submits an order.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct OrderSpec {
    pub side: Side,
    pub ord_type: OrdType,
    pub price: Option<Price>,
    pub qty: Qty,
    pub display: Option<Qty>,
    pub tif: Tif,
    pub post_only: bool,
    pub non_displayed: bool,
    /// Self-trade prevention against the agent's own orders.
    pub stp: bool,
}

impl OrderSpec {
    pub fn limit(side: Side, price: Price, qty: Qty) -> Self {
        OrderSpec {
            side,
            ord_type: OrdType::Limit,
            price: Some(price),
            qty,
            display: None,
            tif: Tif::Day,
            post_only: false,
            non_displayed: false,
            stp: false,
        }
    }
    pub fn market(side: Side, qty: Qty) -> Self {
        OrderSpec { ord_type: OrdType::Market, price: None, tif: Tif::Ioc, ..Self::limit(side, 0, qty) }
    }
    pub fn ioc(mut self) -> Self {
        self.tif = Tif::Ioc;
        self
    }
    pub fn fok(mut self) -> Self {
        self.tif = Tif::Fok;
        self
    }
    pub fn post_only(mut self) -> Self {
        self.post_only = true;
        self
    }
    pub fn hidden(mut self) -> Self {
        self.non_displayed = true;
        self
    }
    pub fn reserve(mut self, display: Qty) -> Self {
        self.display = Some(display);
        self
    }
    pub fn stp(mut self) -> Self {
        self.stp = true;
        self
    }
}

/// An agent's request, as sent on its order-entry channel.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(tag = "a")]
pub enum Action {
    New {
        cl: ClOrdId,
        spec: OrderSpec,
    },
    Cancel {
        cl: ClOrdId,
    },
    ModifyQtyDown {
        cl: ClOrdId,
        qty: Qty,
    },
    /// Cancel/replace. Uses the entry latency (it carries a new order).
    Replace {
        cl: ClOrdId,
        new_cl: ClOrdId,
        price: Price,
        qty: Qty,
    },
    MassCancel {
        side: Option<Side>,
    },
}

impl Action {
    /// Cancel-type messages use the cancel latency layer.
    pub fn is_cancel_type(&self) -> bool {
        matches!(self, Action::Cancel { .. } | Action::ModifyQtyDown { .. } | Action::MassCancel { .. })
    }
}

/// An execution report in client terms.
///
/// For a replace: `Reject{cl: new_cl}` means the replacement was refused and the old order is still live;
/// `CancelReject{cl: old cl, new_cl: Some(new_cl)}` means the old order was unknown or already finished, so the
/// replacement was never created (like FIX `CxlRejResponseTo = replace`).
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(tag = "r")]
pub enum Report {
    Ack {
        cl: ClOrdId,
        id: OrderId,
    },
    Reject {
        cl: ClOrdId,
        reason: RejectReason,
    },
    Fill {
        cl: ClOrdId,
        id: OrderId,
        trade: TradeId,
        price: Price,
        qty: Qty,
        leaves: Qty,
        liq: Liquidity,
    },
    CancelAck {
        cl: ClOrdId,
        id: OrderId,
        qty: Qty,
    },
    CancelReject {
        cl: ClOrdId,
        reason: CancelRejectReason,
        /// Set when the rejected request was a replace: the client id of the replacement that was not created.
        #[serde(default)]
        new_cl: Option<ClOrdId>,
    },
    ReplaceAck {
        cl: ClOrdId,
        new_cl: ClOrdId,
        new_id: OrderId,
    },
    Expired {
        cl: ClOrdId,
        id: OrderId,
        qty: Qty,
        reason: ExpireReason,
    },
    /// The strategy's own pre-trade risk check blocked the request (`account::RiskLimits`); delivered locally, with
    /// no latency, and never sent. `cl`: the new order's or the replacement's client id.
    RiskReject {
        cl: ClOrdId,
        rule: RiskRule,
    },
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct ExecReport {
    /// Engine time of the event (the agent receives it later, after the ack latency).
    pub engine_ts: TsNs,
    /// Sequence number on the strategy's own order-entry session (1, 2, … per strategy, like an OUCH session), not
    /// the engine's global event sequence, which would reveal how many events, hidden ones included, happened
    /// between two reports (found by the T-19 audit). 0 for local risk rejects.
    pub seq: Seq,
    pub r: Report,
}

enum Cmd {
    Act(Action),
    Timer { at: TsNs, tag: u64 },
}

/// The only handle a strategy holds.
pub struct Ctx<'a> {
    now: TsNs,
    owner: OwnerId,
    book: &'a LocalBook,
    rng: &'a mut Stream,
    next_cl: &'a mut ClOrdId,
    out: &'a mut Vec<Cmd>,
    acct: &'a RefCell<Account>,
}

impl Ctx<'_> {
    /// Local time: the exchange time at which the current callback's message was delivered.
    pub fn now(&self) -> TsNs {
        self.now
    }
    pub fn owner(&self) -> OwnerId {
        self.owner
    }
    /// The market as known from delivered messages only.
    pub fn book(&self) -> &LocalBook {
        self.book
    }
    /// The strategy's own stream (`STRATEGY_BASE + owner`).
    pub fn rng(&mut self) -> &mut Stream {
        self.rng
    }
    /// Own orders, position and P&L as known from own actions and delivered reports (`account`).
    pub fn account(&self) -> Ref<'_, Account> {
        self.acct.borrow()
    }
    fn cl(&mut self) -> ClOrdId {
        *self.next_cl += 1;
        *self.next_cl
    }
    pub fn submit(&mut self, spec: OrderSpec) -> ClOrdId {
        let cl = self.cl();
        self.out.push(Cmd::Act(Action::New { cl, spec }));
        cl
    }
    pub fn cancel(&mut self, cl: ClOrdId) {
        self.out.push(Cmd::Act(Action::Cancel { cl }));
    }
    pub fn modify_qty_down(&mut self, cl: ClOrdId, qty: Qty) {
        self.out.push(Cmd::Act(Action::ModifyQtyDown { cl, qty }));
    }
    /// Returns the client id of the replacement order.
    pub fn replace(&mut self, cl: ClOrdId, price: Price, qty: Qty) -> ClOrdId {
        let new_cl = self.cl();
        self.out.push(Cmd::Act(Action::Replace { cl, new_cl, price, qty }));
        new_cl
    }
    pub fn mass_cancel(&mut self, side: Option<Side>) {
        self.out.push(Cmd::Act(Action::MassCancel { side }));
    }
    /// Local timer `delay_ns` from now (no network latency).
    pub fn set_timer(&mut self, delay_ns: TsNs, tag: u64) {
        self.out.push(Cmd::Timer { at: self.now + delay_ns.max(0), tag });
    }
}

/// A strategy (Rust side; the Python protocol of `strategy_interface.md` §2 maps onto it).
pub trait Agent {
    fn on_start(&mut self, _cx: &mut Ctx) {}
    /// One market-data message; the local book already includes it.
    fn on_md(&mut self, _cx: &mut Ctx, _m: &MdMsg) {}
    /// If true, a delivered packet is applied to the local book as a whole and `on_md_batch` is called once
    /// (fewer callbacks, e.g. for Python strategies).
    fn batch_callbacks(&self) -> bool {
        false
    }
    fn on_md_batch(&mut self, _cx: &mut Ctx, _ms: &[MdMsg]) {}
    fn on_report(&mut self, _cx: &mut Ctx, _r: &ExecReport) {}
    fn on_timer(&mut self, _cx: &mut Ctx, _tag: u64) {}
    fn on_end(&mut self, _cx: &mut Ctx) {}
}

#[derive(Clone, Debug)]
pub struct AgentCfg {
    pub latency: LatencyProfile,
    pub sub: Subscription,
}

#[derive(Clone, Debug, Default, Serialize)]
pub struct AgentStats {
    pub actions: u64,
    pub reports: u64,
    pub md_packets: u64,
    pub md_msgs: u64,
    pub timers: u64,
}

struct Slot {
    agent: Box<dyn Agent>,
    owner: OwnerId,
    sub: Subscription,
    lat: [Latency; 5],
    lat_n: [u64; 5],
    entry_last: Option<(TsNs, u64)>,
    ack_last: TsNs,
    feed_last: TsNs,
    n_msgs: u64,
    n_timers: u64,
    rng: Stream,
    next_cl: ClOrdId,
    id_of: FxHashMap<ClOrdId, OrderId>,
    cl_of: FxHashMap<OrderId, ClOrdId>,
    book: LocalBook,
    now: TsNs,
    out: Vec<Cmd>,
    stats: AgentStats,
    acct: Rc<RefCell<Account>>,
    rep_seq: Seq,
}

impl Slot {
    fn draw(&mut self, key: &Key, layer: usize, rate: f64) -> TsNs {
        let (stream, sub) = match layer {
            ENTRY => (streams::LAT_ENTRY, 2 * self.owner as u64),
            CANCEL => (streams::LAT_ENTRY, 2 * self.owner as u64 + 1),
            ACK => (streams::LAT_ACK, self.owner as u64),
            FEED => (streams::LAT_FEED, self.owner as u64),
            _ => (streams::LAT_COMPUTE, self.owner as u64),
        };
        let b = key.block(stream, sub, self.lat_n[layer]);
        self.lat_n[layer] += 1;
        self.lat[layer].sample(b, rate).max(0)
    }
    fn cl_for(&self, id: OrderId, fallback: Option<ClOrdId>) -> ClOrdId {
        self.cl_of.get(&id).copied().or(fallback).unwrap_or(0)
    }
}

// ===================================================================================================== background

/// What a background component may read: the true book (AS-05). Never handed to strategies.
pub struct BgView<'a> {
    pub now: TsNs,
    pub book: &'a Book,
    pub session: SessionState,
    pub profile: &'a Profile,
}

/// Allocates exchange order ids from the kernel's global sequence (for orders that arrive now).
pub struct IdAlloc<'a> {
    next: &'a mut OrderId,
}

impl IdAlloc<'_> {
    pub fn next_id(&mut self) -> OrderId {
        let id = *self.next;
        *self.next += 1;
        id
    }
}

/// A background population component (Stage 7 implements the calibrated ones; `testkit` has a test stand-in).
pub trait Background {
    /// Next time this component wants to act, given the current state. Called after every engine batch; returning
    /// the same time as before keeps the pending wake-up (no new draw).
    fn next_wake(&mut self, now: TsNs, v: &BgView) -> Option<TsNs>;
    /// The wake-up time arrived. Messages pushed to `out` reach the engine now, in order.
    fn wake(&mut self, t: TsNs, v: &BgView, ids: &mut IdAlloc, out: &mut Vec<Inbound>);
    /// Every engine batch, public and private events (background owners see their reports here).
    fn on_events(&mut self, _evs: &[Envelope]) {}
}

struct BgSlot {
    comp: Box<dyn Background>,
    gen: u64,
    scheduled: Option<TsNs>,
    n: u64,
}

/// One item of a real message stream.
#[derive(Clone, Debug, PartialEq)]
pub enum ReplayItem {
    /// A real, already-matched book event, applied with M2 semantics (`Engine::replay_m2`).
    Msg(ReplayMsg),
    /// A real session change (e.g. a halt), applied as an inbound message.
    Inbound(Inbound),
}

/// A real message stream in time order (replay with injection, mode M2; without strategy orders it is pure replay).
pub trait ReplaySource {
    fn next_item(&mut self) -> Option<(TsNs, ReplayItem)>;
}

/// An exhausted replay source (`Sim::end_replays`).
struct Ended;

impl ReplaySource for Ended {
    fn next_item(&mut self) -> Option<(TsNs, ReplayItem)> {
        None
    }
}

struct ReplaySlot {
    src: Box<dyn ReplaySource>,
    next: Option<(TsNs, ReplayItem)>,
    last: Option<(TsNs, u64)>,
    n: u64,
}

/// What reaches the engine.
enum Input {
    Inbound(Inbound),
    Replay(ReplayMsg),
}

struct Script {
    msgs: Vec<TimedInbound>,
    pos: usize,
    last: Option<(TsNs, u64)>,
}

// ===================================================================================================== recorder

/// What a delivery carried.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
pub enum DeliveryKind {
    Md {
        batch_id: u64,
    },
    Snapshot {
        batch_id: u64,
    },
    /// The book snapshot a strategy receives when it joins after a warm start (`Publisher::glimpse`).
    Glimpse {
        batch_id: u64,
    },
    Reports,
}

/// Observer of everything that happens (event logs, hashes, test checks). Sees the engine's ground truth.
pub trait Recorder {
    /// Does the recorder need the market-data feed even when no agent subscribes?
    fn wants_md(&self) -> bool {
        false
    }
    fn arrival(&mut self, _t: TsNs, _src: u32, _msg: &Inbound) {}
    /// A real replayed message reaching the engine (`add_replay`).
    fn replay(&mut self, _t: TsNs, _src: u32, _msg: &ReplayMsg) {}
    /// End of a warm start at `t`: the visible book every joining strategy's Glimpse reproduces (feed batch
    /// `last_batch`).
    fn warm_end(&mut self, _t: TsNs, _last_batch: u64, _book: &PublicBook) {}
    fn engine(&mut self, _evs: &[Envelope]) {}
    fn md_batch(&mut self, _b: &Batch, _book: &PublicBook) {}
    fn delivery(&mut self, _owner: OwnerId, _t: TsNs, _engine_ts: TsNs, _kind: DeliveryKind, _n_msgs: usize) {}
    fn action(&mut self, _owner: OwnerId, _t_local: TsNs, _t_sent: TsNs, _t_arrive: TsNs, _a: &Action) {}
    /// The execution reports of one delivery, as the strategy receives them (client ids), at delivery time `t`.
    fn reports(&mut self, _owner: OwnerId, _t: TsNs, _reps: &[ExecReport]) {}
}

/// A recorder shared with the caller (read it after the run).
impl<R: Recorder> Recorder for Rc<std::cell::RefCell<R>> {
    fn wants_md(&self) -> bool {
        self.borrow().wants_md()
    }
    fn arrival(&mut self, t: TsNs, src: u32, msg: &Inbound) {
        self.borrow_mut().arrival(t, src, msg)
    }
    fn replay(&mut self, t: TsNs, src: u32, msg: &ReplayMsg) {
        self.borrow_mut().replay(t, src, msg)
    }
    fn warm_end(&mut self, t: TsNs, last_batch: u64, book: &PublicBook) {
        self.borrow_mut().warm_end(t, last_batch, book)
    }
    fn engine(&mut self, evs: &[Envelope]) {
        self.borrow_mut().engine(evs)
    }
    fn md_batch(&mut self, b: &Batch, book: &PublicBook) {
        self.borrow_mut().md_batch(b, book)
    }
    fn delivery(&mut self, owner: OwnerId, t: TsNs, engine_ts: TsNs, kind: DeliveryKind, n: usize) {
        self.borrow_mut().delivery(owner, t, engine_ts, kind, n)
    }
    fn action(&mut self, owner: OwnerId, t_local: TsNs, t_sent: TsNs, t_arrive: TsNs, a: &Action) {
        self.borrow_mut().action(owner, t_local, t_sent, t_arrive, a)
    }
    fn reports(&mut self, owner: OwnerId, t: TsNs, reps: &[ExecReport]) {
        self.borrow_mut().reports(owner, t, reps)
    }
}

/// Several recorders, called in order.
#[derive(Default)]
pub struct Fanout(pub Vec<Box<dyn Recorder>>);

impl Recorder for Fanout {
    fn wants_md(&self) -> bool {
        self.0.iter().any(|r| r.wants_md())
    }
    fn arrival(&mut self, t: TsNs, src: u32, msg: &Inbound) {
        self.0.iter_mut().for_each(|r| r.arrival(t, src, msg))
    }
    fn replay(&mut self, t: TsNs, src: u32, msg: &ReplayMsg) {
        self.0.iter_mut().for_each(|r| r.replay(t, src, msg))
    }
    fn warm_end(&mut self, t: TsNs, last_batch: u64, book: &PublicBook) {
        self.0.iter_mut().for_each(|r| r.warm_end(t, last_batch, book))
    }
    fn engine(&mut self, evs: &[Envelope]) {
        self.0.iter_mut().for_each(|r| r.engine(evs))
    }
    fn md_batch(&mut self, b: &Batch, book: &PublicBook) {
        self.0.iter_mut().for_each(|r| r.md_batch(b, book))
    }
    fn delivery(&mut self, owner: OwnerId, t: TsNs, engine_ts: TsNs, kind: DeliveryKind, n: usize) {
        self.0.iter_mut().for_each(|r| r.delivery(owner, t, engine_ts, kind, n))
    }
    fn action(&mut self, owner: OwnerId, t_local: TsNs, t_sent: TsNs, t_arrive: TsNs, a: &Action) {
        self.0.iter_mut().for_each(|r| r.action(owner, t_local, t_sent, t_arrive, a))
    }
    fn reports(&mut self, owner: OwnerId, t: TsNs, reps: &[ExecReport]) {
        self.0.iter_mut().for_each(|r| r.reports(owner, t, reps))
    }
}

/// SHA-256 over a canonical JSON line per record (T-13).
#[derive(Default)]
pub struct HashRecorder {
    h: sha2::Sha256,
    pub records: u64,
}

impl HashRecorder {
    fn line<T: Serialize>(&mut self, tag: &str, v: &T) {
        use sha2::Digest;
        self.h.update(tag.as_bytes());
        self.h.update(serde_json::to_vec(v).expect("serialisable"));
        self.h.update(b"\n");
        self.records += 1;
    }
    pub fn hex(&self) -> String {
        use sha2::Digest;
        self.h.clone().finalize().iter().map(|b| format!("{b:02x}")).collect()
    }
}

impl Recorder for HashRecorder {
    fn arrival(&mut self, t: TsNs, src: u32, msg: &Inbound) {
        self.line("A", &(t, src, msg));
    }
    fn replay(&mut self, t: TsNs, src: u32, msg: &ReplayMsg) {
        self.line("R", &(t, src, msg));
    }
    fn engine(&mut self, evs: &[Envelope]) {
        for e in evs {
            self.line("E", e);
        }
    }
    fn delivery(&mut self, owner: OwnerId, t: TsNs, engine_ts: TsNs, kind: DeliveryKind, n: usize) {
        self.line("D", &(owner, t, engine_ts, kind, n));
    }
    fn action(&mut self, owner: OwnerId, t_local: TsNs, t_sent: TsNs, t_arrive: TsNs, a: &Action) {
        self.line("S", &(owner, t_local, t_sent, t_arrive, a));
    }
}

// ===================================================================================================== kernel

#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord)]
pub struct EvKey {
    pub t: TsNs,
    pub tie: u64,
    pub src: u32,
    pub n: u64,
}

/// The agent request behind the message being processed.
#[derive(Clone, Copy)]
struct Pending {
    agent: usize,
    cl: ClOrdId,
    replace_cl: Option<ClOrdId>,
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum MdKind {
    Live,
    Snapshot,
    Glimpse,
}

enum Delivery {
    Md { batch_id: u64, engine_ts: TsNs, msgs: Rc<[MdMsg]>, kind: MdKind },
    Reports { engine_ts: TsNs, reps: Vec<ExecReport> },
}

enum Ev {
    Arrive { agent: usize, action: Action },
    Deliver { agent: usize, d: Delivery },
    Timer { agent: usize, tag: u64 },
    BgWake { comp: usize, gen: u64 },
    Script { s: usize },
    Replay { r: usize },
    Snap { agent: usize, depth: u16, every: TsNs },
}

struct Item {
    key: EvKey,
    ev: Ev,
}

impl PartialEq for Item {
    fn eq(&self, o: &Self) -> bool {
        self.key == o.key
    }
}
impl Eq for Item {}
impl PartialOrd for Item {
    fn partial_cmp(&self, o: &Self) -> Option<Ordering> {
        Some(self.cmp(o))
    }
}
impl Ord for Item {
    /// Reversed: `BinaryHeap` is a max-heap and the kernel pops the smallest key.
    fn cmp(&self, o: &Self) -> Ordering {
        o.key.cmp(&self.key)
    }
}

#[derive(Clone, Copy, Debug)]
pub struct SimConfig {
    pub seed: u64,
    pub run: u64,
    /// Kernel clock at start (ns since the session date's midnight).
    pub start_ns: TsNs,
    /// First exchange order id the kernel assigns (scripted sources use ids below it).
    pub first_order_id: OrderId,
}

impl Default for SimConfig {
    fn default() -> Self {
        SimConfig { seed: 0, run: 0, start_ns: 0, first_order_id: 1 }
    }
}

#[derive(Clone, Debug, Default, Serialize)]
pub struct KernelStats {
    pub events: u64,
    pub arrivals: u64,
    pub md_deliveries: u64,
    pub report_deliveries: u64,
    pub timers: u64,
    pub bg_wakes: u64,
    pub replay_msgs: u64,
    pub stale_wakes: u64,
    pub max_queue: usize,
}

pub struct Sim {
    engine: Engine,
    publisher: Publisher,
    publish: bool,
    key: Key,
    q: BinaryHeap<Item>,
    now: TsNs,
    started: bool,
    agents: Vec<Slot>,
    bgs: Vec<BgSlot>,
    scripts: Vec<Script>,
    replays: Vec<ReplaySlot>,
    warm_until: Option<TsNs>,
    warming: bool,
    next_order_id: OrderId,
    rate: VecDeque<TsNs>,
    need_rate: bool,
    evbuf: Vec<Envelope>,
    recorder: Option<Box<dyn Recorder>>,
    n_delivery: u64,
    n_snap: u64,
    pub stats: KernelStats,
}

impl Sim {
    pub fn new(profile: Profile, cfg: SimConfig) -> Self {
        assert!(cfg.first_order_id > 0 && cfg.first_order_id < SEED_ID_BASE);
        let key = Key::new(cfg.seed, cfg.run);
        let mut publisher = Publisher::new();
        let b = key.block(rng::streams::ORDER_IDS, 0, 0);
        publisher.set_public_ids(PublicIds::keyed([b[0], b[1]]));
        Sim {
            engine: Engine::new(profile),
            publisher,
            publish: false,
            key,
            q: BinaryHeap::new(),
            now: cfg.start_ns,
            started: false,
            agents: Vec::new(),
            bgs: Vec::new(),
            scripts: Vec::new(),
            replays: Vec::new(),
            warm_until: None,
            warming: false,
            next_order_id: cfg.first_order_id,
            rate: VecDeque::new(),
            need_rate: false,
            evbuf: Vec::with_capacity(64),
            recorder: None,
            n_delivery: 0,
            n_snap: 0,
            stats: KernelStats::default(),
        }
    }

    pub fn key(&self) -> Key {
        self.key
    }
    pub fn now(&self) -> TsNs {
        self.now
    }
    /// Privileged (tests, recorders, background calibration code). Not exported to strategies.
    pub fn engine(&self) -> &Engine {
        &self.engine
    }
    pub fn publisher(&self) -> &Publisher {
        &self.publisher
    }
    pub fn agent_stats(&self, owner: OwnerId) -> &AgentStats {
        &self.agents[owner as usize - 1].stats
    }
    pub fn queue_len(&self) -> usize {
        self.q.len()
    }

    /// Add a strategy; returns its owner id (1, 2, …).
    pub fn add_agent(&mut self, agent: Box<dyn Agent>, cfg: AgentCfg) -> OwnerId {
        assert!(!self.started, "agents must be added before start");
        let owner = self.agents.len() as OwnerId + 1;
        let lat = cfg.latency.build().expect("valid latency profile");
        self.need_rate |= lat.iter().any(Latency::uses_load);
        self.publisher.register(&cfg.sub);
        self.publish = true;
        self.agents.push(Slot {
            agent,
            owner,
            sub: cfg.sub,
            lat,
            lat_n: [0; 5],
            entry_last: None,
            ack_last: TsNs::MIN,
            feed_last: TsNs::MIN,
            n_msgs: 0,
            n_timers: 0,
            rng: self.key.stream(streams::STRATEGY_BASE + owner as u64, 0),
            next_cl: 0,
            id_of: FxHashMap::default(),
            cl_of: FxHashMap::default(),
            book: LocalBook::new(cfg.sub),
            now: self.now,
            out: Vec::new(),
            stats: AgentStats::default(),
            acct: Rc::new(RefCell::new(Account::new(FeeSchedule::default(), RiskLimits::default()))),
            rep_seq: 0,
        });
        owner
    }

    /// Fee schedule and risk limits of a strategy (before start). Without a call: zero fees, no limits.
    pub fn set_account(&mut self, owner: OwnerId, fees: FeeSchedule, limits: RiskLimits) {
        assert!(!self.started, "accounts must be set before start");
        *self.agents[owner as usize - 1].acct.borrow_mut() = Account::new(fees, limits);
    }

    /// A strategy's account (shared handle; the kernel updates it).
    pub fn account(&self, owner: OwnerId) -> Rc<RefCell<Account>> {
        self.agents[owner as usize - 1].acct.clone()
    }

    pub fn add_background(&mut self, comp: Box<dyn Background>) -> usize {
        assert!(!self.started, "background components must be added before start");
        self.bgs.push(BgSlot { comp, gen: 0, scheduled: None, n: 0 });
        self.bgs.len() - 1
    }

    /// Exogenous messages at fixed times (session schedule, LULD bands, test traffic). Owners and ids are used as
    /// given; ids must stay below `SimConfig::first_order_id`.
    pub fn add_script(&mut self, msgs: Vec<TimedInbound>) {
        assert!(!self.started, "scripts must be added before start");
        assert!(msgs.windows(2).all(|w| w[0].ts <= w[1].ts), "script times must be non-decreasing");
        self.scripts.push(Script { msgs, pos: 0, last: None });
    }

    /// A real message stream, replayed with M2 semantics: strategy orders trade against the real book and the real
    /// stream is adjusted for what they consume (`Engine::replay_m2`). Kernel order ids then start at
    /// `REPLAY_FIRST_SIM_ID` or above.
    pub fn add_replay(&mut self, src: Box<dyn ReplaySource>) {
        assert!(!self.started, "replay sources must be added before start");
        self.next_order_id = self.next_order_id.max(REPLAY_FIRST_SIM_ID);
        self.replays.push(ReplaySlot { src, next: None, last: None, n: 0 });
    }

    /// Warm start: the replay sources build the book silently until `t`; then strategies start at `t` and each
    /// receives a snapshot of its view (`DeliveryKind::Glimpse`) after its feed latency, like a participant joining
    /// mid-day.
    pub fn set_warm_start(&mut self, t: TsNs) {
        assert!(!self.started, "the warm start must be set before start");
        self.warm_until = Some(t);
    }

    pub fn set_recorder(&mut self, r: Box<dyn Recorder>) {
        self.publish |= r.wants_md();
        self.recorder = Some(r);
    }
    pub fn take_recorder(&mut self) -> Option<Box<dyn Recorder>> {
        self.recorder.take()
    }

    fn push(&mut self, key: EvKey, ev: Ev) {
        debug_assert!(key.t >= self.now, "event scheduled in the past");
        self.q.push(Item { key, ev });
        self.stats.max_queue = self.stats.max_queue.max(self.q.len());
    }

    fn tie(&self, src: u32, n: u64) -> u64 {
        self.key.block(streams::TIE, src as u64, n)[0] | 1
    }

    fn rate_per_s(&self) -> f64 {
        self.rate.len() as f64 * (1e9 / RATE_WINDOW_NS as f64)
    }

    fn fill_replay(&mut self, r: usize) {
        if self.replays[r].next.is_none() {
            self.replays[r].next = self.replays[r].src.next_item();
        }
    }

    fn apply_replay_item(&mut self, r: usize) {
        let (_, item) = self.replays[r].next.take().expect("scheduled replay item");
        self.stats.replay_msgs += 1;
        let src = REPLAY_SRC_BASE + r as u32;
        match item {
            ReplayItem::Msg(m) => self.process_input(src, Input::Replay(m), None),
            ReplayItem::Inbound(m) => self.process_input(src, Input::Inbound(m), None),
        }
    }

    fn schedule_replay(&mut self, r: usize) {
        self.fill_replay(r);
        let Some((t0, _)) = &self.replays[r].next else { return };
        let t = (*t0).max(self.now);
        let src = REPLAY_SRC_BASE + r as u32;
        let n = self.replays[r].n;
        self.replays[r].n += 1;
        let tie = match self.replays[r].last {
            Some((lt, ltie)) if lt == t => ltie,
            _ => self.tie(src, n),
        };
        self.replays[r].last = Some((t, tie));
        self.push(EvKey { t, tie, src, n }, Ev::Replay { r });
    }

    /// Warm phase: apply every replay item before `w` in time order (ties by source index); nothing is delivered to
    /// strategies and the background does not run.
    fn warm(&mut self, w: TsNs) {
        self.apply_replays_before(w);
        self.now = self.now.max(w);
        if let Some(r) = self.recorder.as_mut() {
            r.warm_end(self.now, self.publisher.batches(), self.publisher.book());
        }
    }

    /// The warm loop: every replay item with time < `w`, silently (backgrounds see the engine events).
    fn apply_replays_before(&mut self, w: TsNs) {
        self.warming = true;
        loop {
            let mut best: Option<(TsNs, usize)> = None;
            for r in 0..self.replays.len() {
                self.fill_replay(r);
                if let Some((t, _)) = &self.replays[r].next {
                    if *t < w && best.is_none_or(|(bt, _)| *t < bt) {
                        best = Some((*t, r));
                    }
                }
            }
            let Some((t, r)) = best else { break };
            self.now = self.now.max(t);
            self.apply_replay_item(r);
        }
        self.warming = false;
    }

    /// Fork driver (EXP-5, Stage 8 increment 6): advance a warm start in steps before `start`. Applies every replay
    /// item with time < `t`, exactly as the warm phase of `start` would, and leaves the warm start open: a later
    /// `set_warm_start(w)` with w ≥ `t` and `start` finish it. One warm pass can then be forked (copied by the OS) at
    /// many entry times, each copy ending the real stream there (`end_replays`), taking its own seed (`reseed`) and
    /// running on. A copy is the same run as a fresh simulation warm-started at that time (`tests/fork.rs`).
    pub fn warm_advance(&mut self, t: TsNs) {
        assert!(!self.started, "warm_advance is a warm-phase operation (before start)");
        self.apply_replays_before(t);
    }

    /// The real stream stops here: every replay source is dropped (before start). With a warm start at w, this is
    /// `ItchSource::open(…, end = w − 1)` after `warm_advance(w)`.
    pub fn end_replays(&mut self) {
        assert!(!self.started, "end_replays must come before start");
        for r in self.replays.iter_mut() {
            r.src = Box::new(Ended);
            r.next = None;
        }
    }

    /// Change the run's random key (seed, run) before start and before any agent (agents take their streams from
    /// the key when added). Nothing before start draws from the key, so this equals creating the simulation with
    /// that seed, except for the public-id permutation, which keeps the original key (used only by subscribers'
    /// feeds; the event log has engine ids).
    pub fn reseed(&mut self, seed: u64, run: u64) {
        assert!(!self.started && self.agents.is_empty(), "reseed must come before start and before any agent");
        self.key = Key::new(seed, run);
    }

    /// Market data is published (and the publisher's book kept) even without a subscriber or recorder, so that a
    /// recorder set later in a forked copy sees a complete book.
    pub fn set_publish(&mut self) {
        self.publish = true;
    }

    /// Call `on_start` on every agent and schedule the first events.
    pub fn start(&mut self) {
        assert!(!self.started);
        self.started = true;
        let warm = self.warm_until;
        if let Some(w) = warm {
            self.warm(w);
            for a in self.agents.iter_mut() {
                a.now = self.now;
            }
        }
        for s in 0..self.scripts.len() {
            self.schedule_script(s);
        }
        for r in 0..self.replays.len() {
            self.schedule_replay(r);
        }
        for i in 0..self.agents.len() {
            if let Subscription::Snapshot { depth, every_ns } = self.agents[i].sub {
                assert!(every_ns > 0, "snapshot interval must be positive");
                self.n_snap += 1;
                let key = EvKey { t: self.now + every_ns, tie: 0, src: SNAP_SRC, n: self.n_snap };
                self.push(key, Ev::Snap { agent: i, depth, every: every_ns });
            }
            self.call(i, |a, cx| a.on_start(cx));
            if warm.is_some() && self.agents[i].sub != Subscription::None {
                let g = self.publisher.glimpse(&self.agents[i].sub);
                if !g.is_empty() {
                    let b = self.publisher.batches();
                    self.schedule_md(i, b, Rc::from(g), MdKind::Glimpse);
                }
            }
        }
        self.reschedule_bg();
    }

    /// Call `on_end` on every agent (at the current kernel time).
    pub fn finish(&mut self) {
        for i in 0..self.agents.len() {
            self.agents[i].now = self.now;
            self.call(i, |a, cx| a.on_end(cx));
        }
    }

    pub fn is_started(&self) -> bool {
        self.started
    }

    /// Move the clock to `t` without processing events (all events up to `t` must have been processed).
    pub fn advance_to(&mut self, t: TsNs) {
        debug_assert!(self.peek_time().is_none_or(|x| x > t), "events pending before {t}");
        self.now = self.now.max(t);
    }

    pub fn n_agents(&self) -> usize {
        self.agents.len()
    }

    /// Ask every background for its next wake-up now (a driver changed a component's state from outside).
    pub fn reschedule_backgrounds(&mut self) {
        self.reschedule_bg();
    }

    pub fn peek_time(&self) -> Option<TsNs> {
        self.q.peek().map(|it| it.key.t)
    }

    /// Process every event with time <= `t_end`.
    pub fn run_until(&mut self, t_end: TsNs) {
        if !self.started {
            self.start();
        }
        while self.peek_time().is_some_and(|t| t <= t_end) {
            self.step();
        }
        self.now = self.now.max(t_end);
    }

    /// Process one kernel event; returns its key, or None when the queue is empty.
    pub fn step(&mut self) -> Option<EvKey> {
        if !self.started {
            self.start();
        }
        let Item { key, ev } = self.q.pop()?;
        self.now = key.t;
        self.stats.events += 1;
        match ev {
            Ev::Arrive { agent, action } => self.on_agent_arrival(agent, action),
            Ev::Deliver { agent, d } => self.on_delivery(agent, d),
            Ev::Timer { agent, tag } => {
                self.stats.timers += 1;
                self.agents[agent].stats.timers += 1;
                self.agents[agent].now = key.t;
                self.call(agent, |a, cx| a.on_timer(cx, tag));
            }
            Ev::BgWake { comp, gen } => self.on_bg_wake(comp, gen),
            Ev::Script { s } => {
                let m = self.scripts[s].msgs[self.scripts[s].pos].msg.clone();
                self.scripts[s].pos += 1;
                self.process_input(SCRIPT_SRC_BASE + s as u32, Input::Inbound(m), None);
                self.schedule_script(s);
            }
            Ev::Replay { r } => {
                self.apply_replay_item(r);
                self.schedule_replay(r);
            }
            Ev::Snap { agent, depth, every } => {
                let snap = self.publisher.snapshot(depth);
                let batch_id = self.publisher.batches();
                let msgs: Rc<[MdMsg]> = Rc::from(vec![snap]);
                self.schedule_md(agent, batch_id, msgs, MdKind::Snapshot);
                self.n_snap += 1;
                let k = EvKey { t: key.t + every, tie: 0, src: SNAP_SRC, n: self.n_snap };
                self.push(k, Ev::Snap { agent, depth, every });
            }
        }
        Some(key)
    }

    fn schedule_script(&mut self, s: usize) {
        let sc = &self.scripts[s];
        let Some(m) = sc.msgs.get(sc.pos) else { return };
        let (t, n) = (m.ts.max(self.now), sc.pos as u64);
        let src = SCRIPT_SRC_BASE + s as u32;
        let tie = match sc.last {
            Some((lt, ltie)) if lt == t => ltie,
            _ => self.tie(src, n),
        };
        self.scripts[s].last = Some((t, tie));
        self.push(EvKey { t, tie, src, n }, Ev::Script { s });
    }

    // ------------------------------------------------------------------------------------------- agents

    /// Run one agent callback, then turn its commands into scheduled events.
    fn call<F: FnOnce(&mut dyn Agent, &mut Ctx)>(&mut self, i: usize, f: F) {
        {
            let Slot { agent, owner, book, rng, next_cl, out, now, acct, .. } = &mut self.agents[i];
            let mut cx = Ctx { now: *now, owner: *owner, book, rng, next_cl, out, acct };
            f(agent.as_mut(), &mut cx);
        }
        self.flush(i);
    }

    fn flush(&mut self, i: usize) {
        if self.agents[i].out.is_empty() {
            return;
        }
        let cmds = std::mem::take(&mut self.agents[i].out);
        let rate = if self.need_rate { self.rate_per_s() } else { 0.0 };
        let key = self.key;
        let now = self.agents[i].now;
        let mut t_sent = None;
        let mut blocked: Vec<ExecReport> = Vec::new();
        for c in &cmds {
            match c {
                Cmd::Timer { at, tag } => {
                    let sl = &mut self.agents[i];
                    sl.n_timers += 1;
                    let k = EvKey { t: *at, tie: 0, src: sl.owner, n: sl.n_timers };
                    let tag = *tag;
                    self.push(k, Ev::Timer { agent: i, tag });
                }
                Cmd::Act(a) => {
                    {
                        let sl = &self.agents[i];
                        let mid = match (sl.book.best(Side::Buy), sl.book.best(Side::Sell)) {
                            (Some((b, _)), Some((s, _))) => Some((b + s) as f64 / 2.0),
                            _ => None,
                        };
                        let mut acct = sl.acct.borrow_mut();
                        if let Some((cl, rule, detail)) = acct.check(now, a, mid) {
                            acct.on_blocked(now, a, cl, rule, detail);
                            blocked.push(ExecReport { engine_ts: now, seq: 0, r: Report::RiskReject { cl, rule } });
                            continue;
                        }
                        acct.on_action(now, a);
                    }
                    // one computation delay per callback: every action of the callback leaves at the same time
                    let sent = *t_sent.get_or_insert_with(|| now + self.agents[i].draw(&key, COMPUTE, rate));
                    let layer = if a.is_cancel_type() { CANCEL } else { ENTRY };
                    let sl = &mut self.agents[i];
                    let mut arr = sent + sl.draw(&key, layer, rate);
                    let n = sl.n_msgs;
                    sl.n_msgs += 1;
                    let tie = match sl.entry_last {
                        Some((lt, ltie)) if arr <= lt => {
                            arr = lt;
                            ltie
                        }
                        _ => self.key.block(streams::TIE, sl.owner as u64, n)[0] | 1,
                    };
                    let sl = &mut self.agents[i];
                    sl.entry_last = Some((arr, tie));
                    sl.stats.actions += 1;
                    let owner = sl.owner;
                    if let Some(r) = self.recorder.as_mut() {
                        r.action(owner, now, sent, arr, a);
                    }
                    self.push(EvKey { t: arr, tie, src: owner, n }, Ev::Arrive { agent: i, action: a.clone() });
                }
            }
        }
        let mut cmds = cmds;
        cmds.clear();
        self.agents[i].out = cmds;
        if !blocked.is_empty() {
            self.n_delivery += 1;
            let k = EvKey { t: now, tie: 0, src: DELIVERY_SRC, n: self.n_delivery };
            self.push(k, Ev::Deliver { agent: i, d: Delivery::Reports { engine_ts: now, reps: blocked } });
        }
    }

    fn alloc_id(&mut self) -> OrderId {
        let id = self.next_order_id;
        self.next_order_id += 1;
        assert!(id < SEED_ID_BASE, "order id space exhausted");
        id
    }

    fn on_agent_arrival(&mut self, i: usize, a: Action) {
        let owner = self.agents[i].owner;
        let (msg, pending, replace_cl) = match a {
            Action::New { cl, spec } => {
                let id = self.alloc_id();
                let sl = &mut self.agents[i];
                sl.id_of.insert(cl, id);
                sl.cl_of.insert(id, cl);
                let o = NewOrder {
                    id,
                    owner,
                    side: spec.side,
                    ord_type: spec.ord_type,
                    price: spec.price,
                    qty: spec.qty,
                    display: spec.display,
                    tif: spec.tif,
                    post_only: spec.post_only,
                    non_displayed: spec.non_displayed,
                    elo: false,
                    stp: spec.stp.then_some(owner),
                };
                (Inbound::New(o), Some(cl), None)
            }
            Action::Cancel { cl } => {
                let id = self.agents[i].id_of.get(&cl).copied().unwrap_or(0);
                (Inbound::Cancel { owner, id }, Some(cl), None)
            }
            Action::ModifyQtyDown { cl, qty } => {
                let id = self.agents[i].id_of.get(&cl).copied().unwrap_or(0);
                (Inbound::ModifyQtyDown { owner, id, qty }, Some(cl), None)
            }
            Action::Replace { cl, new_cl, price, qty } => {
                let id = self.agents[i].id_of.get(&cl).copied().unwrap_or(0);
                let new_id = self.alloc_id();
                let sl = &mut self.agents[i];
                sl.id_of.insert(new_cl, new_id);
                sl.cl_of.insert(new_id, new_cl);
                (Inbound::Replace { owner, id, new_id, price, qty }, Some(cl), Some(new_cl))
            }
            Action::MassCancel { side } => (Inbound::MassCancel { owner, side }, None, None),
        };
        self.process_input(owner, Input::Inbound(msg), pending.map(|cl| Pending { agent: i, cl, replace_cl }));
    }

    fn on_delivery(&mut self, i: usize, d: Delivery) {
        self.agents[i].now = self.now;
        let owner = self.agents[i].owner;
        match d {
            Delivery::Reports { engine_ts, reps } => {
                self.stats.report_deliveries += 1;
                if let Some(r) = self.recorder.as_mut() {
                    r.delivery(owner, self.now, engine_ts, DeliveryKind::Reports, reps.len());
                    r.reports(owner, self.now, &reps);
                }
                self.agents[i].stats.reports += reps.len() as u64;
                for rep in &reps {
                    self.agents[i].acct.borrow_mut().on_report(self.now, rep);
                    self.call(i, |a, cx| a.on_report(cx, rep));
                }
            }
            Delivery::Md { batch_id, engine_ts, msgs, kind } => {
                self.stats.md_deliveries += 1;
                if let Some(r) = self.recorder.as_mut() {
                    let kind = match kind {
                        MdKind::Live => DeliveryKind::Md { batch_id },
                        MdKind::Snapshot => DeliveryKind::Snapshot { batch_id },
                        MdKind::Glimpse => DeliveryKind::Glimpse { batch_id },
                    };
                    r.delivery(owner, self.now, engine_ts, kind, msgs.len());
                }
                let sl = &mut self.agents[i];
                sl.stats.md_packets += 1;
                sl.stats.md_msgs += msgs.len() as u64;
                sl.book.feed_seq = batch_id;
                if sl.agent.batch_callbacks() {
                    for m in msgs.iter() {
                        sl.book.apply(m);
                    }
                    self.call(i, |a, cx| a.on_md_batch(cx, &msgs));
                } else {
                    for m in msgs.iter() {
                        self.agents[i].book.apply(m);
                        self.call(i, |a, cx| a.on_md(cx, m));
                    }
                }
            }
        }
    }

    fn schedule_md(&mut self, i: usize, batch_id: u64, msgs: Rc<[MdMsg]>, kind: MdKind) {
        let rate = if self.need_rate { self.rate_per_s() } else { 0.0 };
        let key = self.key;
        let engine_ts = self.now;
        let sl = &mut self.agents[i];
        let t = (engine_ts + sl.draw(&key, FEED, rate)).max(sl.feed_last);
        sl.feed_last = t;
        self.n_delivery += 1;
        let k = EvKey { t, tie: 0, src: DELIVERY_SRC, n: self.n_delivery };
        self.push(k, Ev::Deliver { agent: i, d: Delivery::Md { batch_id, engine_ts, msgs, kind } });
    }

    // ------------------------------------------------------------------------------------------- engine

    /// One message reaches the engine now. `pending`: the agent request it came from, used to answer cancels of
    /// unknown client ids and to name the replacement in a refused replace.
    fn process_input(&mut self, src: u32, input: Input, pending: Option<Pending>) {
        let t = self.now;
        self.stats.arrivals += 1;
        if let Some(r) = self.recorder.as_mut() {
            match &input {
                Input::Inbound(m) => r.arrival(t, src, m),
                Input::Replay(m) => r.replay(t, src, m),
            }
        }
        if self.need_rate {
            self.rate.push_back(t);
            while self.rate.front().is_some_and(|&x| x <= t - RATE_WINDOW_NS) {
                self.rate.pop_front();
            }
        }
        self.evbuf.clear();
        let evs = match &input {
            Input::Inbound(m) => self.engine.process(t, m),
            Input::Replay(m) => self.engine.replay_m2(t, m),
        };
        self.evbuf.extend_from_slice(evs);
        if let Some(r) = self.recorder.as_mut() {
            r.engine(&self.evbuf);
        }
        let batch = if self.publish { self.publisher.publish(t, &self.evbuf) } else { None };
        for b in self.bgs.iter_mut() {
            b.comp.on_events(&self.evbuf);
        }
        self.route_reports(pending);
        if let Some(b) = batch {
            if let Some(r) = self.recorder.as_mut() {
                r.md_batch(&b, self.publisher.book());
            }
            if !self.warming {
                for i in 0..self.agents.len() {
                    if let Some(msgs) = b.for_sub(&self.agents[i].sub) {
                        self.schedule_md(i, b.id, msgs, MdKind::Live);
                    }
                }
            }
        }
        if !self.warming {
            self.reschedule_bg();
        }
    }

    fn route_reports(&mut self, pending: Option<Pending>) {
        let pid = self.publisher.public_ids();
        let mut per: Vec<(usize, Vec<ExecReport>)> = Vec::new();
        for e in &self.evbuf {
            let owner = match e.ev {
                Event::Ack { owner, .. }
                | Event::Reject { owner, .. }
                | Event::Fill { owner, .. }
                | Event::CancelAck { owner, .. }
                | Event::CancelReject { owner, .. }
                | Event::ReplaceAck { owner, .. }
                | Event::Expired { owner, .. } => owner,
                _ => continue,
            };
            if owner == BACKGROUND_OWNER || owner as usize > self.agents.len() {
                continue;
            }
            let i = owner as usize - 1;
            self.agents[i].rep_seq += 1;
            let sl = &self.agents[i];
            let req = pending.filter(|p| p.agent == i);
            let fb = req.map(|p| p.cl);
            // reports carry the public id, as on the feed (`PublicIds`)
            let p = |id| pid.map(id);
            let r = match e.ev {
                Event::Ack { id, .. } => Report::Ack { cl: sl.cl_for(id, None), id: p(id) },
                Event::Reject { id, reason, .. } => Report::Reject { cl: sl.cl_for(id, fb), reason },
                Event::Fill { id, trade, price, qty, leaves, liq, .. } => {
                    Report::Fill { cl: sl.cl_for(id, None), id: p(id), trade, price, qty, leaves, liq }
                }
                Event::CancelAck { id, qty, .. } => Report::CancelAck { cl: sl.cl_for(id, None), id: p(id), qty },
                Event::CancelReject { id, reason, .. } => {
                    let cl = if id == 0 { fb.unwrap_or(0) } else { sl.cl_for(id, fb) };
                    Report::CancelReject { cl, reason, new_cl: req.and_then(|p| p.replace_cl) }
                }
                Event::ReplaceAck { id, new_id, .. } => {
                    Report::ReplaceAck { cl: sl.cl_for(id, None), new_cl: sl.cl_for(new_id, None), new_id: p(new_id) }
                }
                Event::Expired { id, qty, reason, .. } => {
                    Report::Expired { cl: sl.cl_for(id, None), id: p(id), qty, reason }
                }
                _ => unreachable!(),
            };
            let rep = ExecReport { engine_ts: e.ts, seq: sl.rep_seq, r };
            match per.iter_mut().find(|(a, _)| *a == i) {
                Some((_, v)) => v.push(rep),
                None => per.push((i, vec![rep])),
            }
        }
        let rate = if self.need_rate { self.rate_per_s() } else { 0.0 };
        let key = self.key;
        for (i, reps) in per {
            let sl = &mut self.agents[i];
            let t = (self.now + sl.draw(&key, ACK, rate)).max(sl.ack_last);
            sl.ack_last = t;
            self.n_delivery += 1;
            let k = EvKey { t, tie: 0, src: DELIVERY_SRC, n: self.n_delivery };
            let engine_ts = self.now;
            self.push(k, Ev::Deliver { agent: i, d: Delivery::Reports { engine_ts, reps } });
        }
    }

    // ------------------------------------------------------------------------------------------- background

    fn reschedule_bg(&mut self) {
        for j in 0..self.bgs.len() {
            let v = BgView {
                now: self.now,
                book: self.engine.book(),
                session: self.engine.session(),
                profile: self.engine.profile(),
            };
            let b = &mut self.bgs[j];
            let nw = b.comp.next_wake(self.now, &v).map(|t| t.max(self.now));
            if nw == b.scheduled {
                continue;
            }
            b.gen += 1;
            b.scheduled = nw;
            if let Some(t) = nw {
                let (gen, n) = (b.gen, b.n);
                b.n += 1;
                let src = BG_SRC_BASE + j as u32;
                let tie = self.tie(src, n);
                self.push(EvKey { t, tie, src, n }, Ev::BgWake { comp: j, gen });
            }
        }
    }

    fn on_bg_wake(&mut self, j: usize, gen: u64) {
        if self.bgs[j].gen != gen {
            self.stats.stale_wakes += 1;
            return;
        }
        self.stats.bg_wakes += 1;
        self.bgs[j].scheduled = None;
        let mut out = Vec::new();
        {
            let v = BgView {
                now: self.now,
                book: self.engine.book(),
                session: self.engine.session(),
                profile: self.engine.profile(),
            };
            let mut ids = IdAlloc { next: &mut self.next_order_id };
            self.bgs[j].comp.wake(self.now, &v, &mut ids, &mut out);
        }
        assert!(self.next_order_id < SEED_ID_BASE, "order id space exhausted");
        for m in out {
            self.process_input(BG_SRC_BASE + j as u32, Input::Inbound(m), None);
        }
        self.reschedule_bg();
    }
}
