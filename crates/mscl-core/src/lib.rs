//! Primitive types and the message schema of MSCL v2 (`matching_engine_specification.md` §3).
//!
//! Conventions (DR-02, DR-11):
//! * prices are integers in the profile's price unit (1e-4 $ for `nasdaq_equity`, the LOBSTER convention);
//! * quantities are integer shares;
//! * time is integer nanoseconds since the session date's midnight in exchange time;
//! * every outbound message carries the engine sequence number, which totally orders events with equal timestamps.

use serde::{Deserialize, Serialize};

pub type Price = i64;
pub type Qty = u64;
pub type OrderId = u64;
pub type OwnerId = u32;
pub type TsNs = i64;
pub type Seq = u64;
pub type TradeId = u64;

/// Owner id of the background population. By default the engine keeps no record of finished background orders,
/// so a cancel of a finished background order is answered `Unknown` rather than `TooLate` (memory bound).
pub const BACKGROUND_OWNER: OwnerId = 0;

/// Ids at or above this value are reserved for synthetic "seed" orders created in replay mode for resting
/// volume that predates the data (pre-open orders).
pub const SEED_ID_BASE: OrderId = 1 << 62;

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, PartialOrd, Ord, Serialize, Deserialize)]
pub enum Side {
    Buy,
    Sell,
}

impl Side {
    #[inline]
    pub fn idx(self) -> usize {
        match self {
            Side::Buy => 0,
            Side::Sell => 1,
        }
    }
    #[inline]
    pub fn opposite(self) -> Side {
        match self {
            Side::Buy => Side::Sell,
            Side::Sell => Side::Buy,
        }
    }
    /// Can an incoming order on `self` with limit `limit` execute against resting interest at `opp_price`?
    #[inline]
    pub fn crosses(self, limit: Price, opp_price: Price) -> bool {
        match self {
            Side::Buy => opp_price <= limit,
            Side::Sell => opp_price >= limit,
        }
    }
    /// Is price `a` better than `b` for orders resting on `self`?
    #[inline]
    pub fn better(self, a: Price, b: Price) -> bool {
        match self {
            Side::Buy => a > b,
            Side::Sell => a < b,
        }
    }
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
pub enum OrdType {
    #[default]
    Limit,
    Market,
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
pub enum Tif {
    #[default]
    Day,
    Ioc,
    Fok,
}

/// Priority classes within a price level, in rank order (Nasdaq Rule 4757: ELO displayed, displayed, then
/// non-displayed; DR-21).
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Hash, Serialize, Deserialize)]
pub enum PriorityClass {
    EloDisplayed = 0,
    Displayed = 1,
    NonDisplayed = 2,
}

impl PriorityClass {
    pub const ALL: [PriorityClass; 3] =
        [PriorityClass::EloDisplayed, PriorityClass::Displayed, PriorityClass::NonDisplayed];
    #[inline]
    pub fn idx(self) -> usize {
        self as usize
    }
    #[inline]
    pub fn displayed(self) -> bool {
        !matches!(self, PriorityClass::NonDisplayed)
    }
}

/// A new order as sent by a participant (background or strategy).
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct NewOrder {
    pub id: OrderId,
    pub owner: OwnerId,
    pub side: Side,
    #[serde(default)]
    pub ord_type: OrdType,
    /// Limit price; ignored for market orders.
    #[serde(default)]
    pub price: Option<Price>,
    pub qty: Qty,
    /// Displayed quantity of a reserve (iceberg) order; `None` = fully displayed.
    #[serde(default)]
    pub display: Option<Qty>,
    #[serde(default)]
    pub tif: Tif,
    #[serde(default)]
    pub post_only: bool,
    #[serde(default)]
    pub non_displayed: bool,
    /// Extended Life Priority (only meaningful for displayed orders).
    #[serde(default)]
    pub elo: bool,
    /// Self-trade-prevention group; orders of the same group never trade with each other.
    #[serde(default)]
    pub stp: Option<u32>,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub enum SessionCmd {
    Open,
    Halt,
    Resume,
    Close,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub enum SessionState {
    Closed,
    Continuous,
    Halted,
}

/// Inbound messages (participant → engine, delivered by the event kernel).
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(tag = "type")]
pub enum Inbound {
    New(NewOrder),
    Cancel {
        owner: OwnerId,
        id: OrderId,
    },
    /// Reduce the order's total quantity to `qty` (keeps priority; `qty` = 0 is a cancel).
    ModifyQtyDown {
        owner: OwnerId,
        id: OrderId,
        qty: Qty,
    },
    /// Cancel/replace: the new order (new id, price, quantity) loses priority.
    Replace {
        owner: OwnerId,
        id: OrderId,
        new_id: OrderId,
        price: Price,
        qty: Qty,
    },
    MassCancel {
        owner: OwnerId,
        side: Option<Side>,
    },
    /// Kernel-only.
    Session {
        cmd: SessionCmd,
    },
    /// Kernel-only: price band (LULD) in force; `None` = unbounded.
    SetBand {
        lo: Option<Price>,
        hi: Option<Price>,
    },
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub enum Liquidity {
    /// Resting displayed order executed (adds liquidity).
    Add,
    /// Resting non-displayed order executed.
    HiddenAdd,
    /// Aggressor (removes liquidity).
    Remove,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub enum RejectReason {
    InvalidPrice,
    Tick,
    Size,
    MaxSize,
    PriceBand,
    Session,
    PostOnlyWouldTake,
    FokUnfillable,
    DuplicateId,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub enum CancelRejectReason {
    Unknown,
    TooLate,
    InvalidQty,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub enum ExpireReason {
    /// IOC / FOK remainder.
    Ioc,
    /// Market-order remainder beyond the protection collar.
    MarketRemainder,
    /// Market order with no contra interest.
    NoLiquidity,
    /// Self-trade prevention.
    Stp,
    SessionClose,
}

/// Outbound events. Private (execution reports) go to the owner; `Md*` are public market data (MBO).
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "kind")]
pub enum Event {
    Ack { id: OrderId, owner: OwnerId },
    Reject { id: OrderId, owner: OwnerId, reason: RejectReason },
    Fill { id: OrderId, owner: OwnerId, trade: TradeId, price: Price, qty: Qty, leaves: Qty, liq: Liquidity },
    CancelAck { id: OrderId, owner: OwnerId, qty: Qty },
    CancelReject { id: OrderId, owner: OwnerId, reason: CancelRejectReason },
    ReplaceAck { id: OrderId, new_id: OrderId, owner: OwnerId },
    Expired { id: OrderId, owner: OwnerId, qty: Qty, reason: ExpireReason },
    MdAdd { id: OrderId, side: Side, price: Price, qty: Qty },
    MdExecute { id: OrderId, side: Side, price: Price, qty: Qty, trade: TradeId },
    MdReduce { id: OrderId, side: Side, price: Price, qty: Qty },
    MdDelete { id: OrderId, side: Side, price: Price },
    MdHiddenTrade { side: Side, price: Price, qty: Qty, trade: TradeId },
    MdSession { state: SessionState },
}

impl Event {
    /// Public market-data event?
    pub fn is_public(&self) -> bool {
        matches!(
            self,
            Event::MdAdd { .. }
                | Event::MdExecute { .. }
                | Event::MdReduce { .. }
                | Event::MdDelete { .. }
                | Event::MdHiddenTrade { .. }
                | Event::MdSession { .. }
        )
    }
}

/// An outbound event with its engine timestamp and sequence number.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct Envelope {
    pub ts: TsNs,
    pub seq: Seq,
    pub ev: Event,
}

/// One inbound message with its arrival time (the JSONL format of `mscl-run` and the Python reference engine).
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct TimedInbound {
    pub ts: TsNs,
    pub msg: Inbound,
}
