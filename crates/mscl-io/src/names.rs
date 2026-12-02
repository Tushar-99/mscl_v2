//! String forms of enums in the logs. They are the serde variant names, so readers can parse them with serde, and
//! each list is the fixed dictionary of its column (identical in every record batch). A unit test keeps the lists
//! and the serde names in step.

use mscl_core::*;
use mscl_kernel::DeliveryKind;

pub const SIDE: &[&str] = &["Buy", "Sell"];
pub const ORD_TYPE: &[&str] = &["Limit", "Market"];
pub const TIF: &[&str] = &["Day", "Ioc", "Fok"];
pub const INBOUND: &[&str] = &[
    "New",
    "Cancel",
    "ModifyQtyDown",
    "Replace",
    "MassCancel",
    "Session",
    "SetBand",
    "ReplayAdd",
    "ReplayReduce",
    "ReplayDelete",
    "ReplayExecute",
    "ReplayHidden",
    "ReplayNop",
];
pub const SESSION_CMD: &[&str] = &["Open", "Halt", "Resume", "Close"];
pub const SESSION_STATE: &[&str] = &["Closed", "Continuous", "Halted"];
pub const EVENT: &[&str] = &[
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
];
pub const LIQ: &[&str] = &["Add", "HiddenAdd", "Remove"];
/// Reject, cancel-reject and expiry reasons share one column (their names are distinct).
pub const REASON: &[&str] = &[
    "InvalidPrice",
    "Tick",
    "Size",
    "MaxSize",
    "PriceBand",
    "Session",
    "PostOnlyWouldTake",
    "FokUnfillable",
    "DuplicateId",
    "Unknown",
    "TooLate",
    "InvalidQty",
    "Ioc",
    "MarketRemainder",
    "NoLiquidity",
    "Stp",
    "SessionClose",
];
pub const DELIVERY: &[&str] = &["Md", "Snapshot", "Glimpse", "Reports"];
pub const ACTION: &[&str] = &["New", "Cancel", "ModifyQtyDown", "Replace", "MassCancel"];
pub const REPORT: &[&str] = &["Ack", "Reject", "Fill", "CancelAck", "CancelReject", "ReplaceAck", "Expired"];

pub fn side(s: Side) -> &'static str {
    SIDE[s.idx()]
}

pub fn ord_type(o: OrdType) -> &'static str {
    match o {
        OrdType::Limit => "Limit",
        OrdType::Market => "Market",
    }
}

pub fn tif(t: Tif) -> &'static str {
    match t {
        Tif::Day => "Day",
        Tif::Ioc => "Ioc",
        Tif::Fok => "Fok",
    }
}

pub fn session_cmd(c: SessionCmd) -> &'static str {
    match c {
        SessionCmd::Open => "Open",
        SessionCmd::Halt => "Halt",
        SessionCmd::Resume => "Resume",
        SessionCmd::Close => "Close",
    }
}

pub fn session_state(s: SessionState) -> &'static str {
    match s {
        SessionState::Closed => "Closed",
        SessionState::Continuous => "Continuous",
        SessionState::Halted => "Halted",
    }
}

pub fn liq(l: Liquidity) -> &'static str {
    match l {
        Liquidity::Add => "Add",
        Liquidity::HiddenAdd => "HiddenAdd",
        Liquidity::Remove => "Remove",
    }
}

pub fn reject(r: RejectReason) -> &'static str {
    match r {
        RejectReason::InvalidPrice => "InvalidPrice",
        RejectReason::Tick => "Tick",
        RejectReason::Size => "Size",
        RejectReason::MaxSize => "MaxSize",
        RejectReason::PriceBand => "PriceBand",
        RejectReason::Session => "Session",
        RejectReason::PostOnlyWouldTake => "PostOnlyWouldTake",
        RejectReason::FokUnfillable => "FokUnfillable",
        RejectReason::DuplicateId => "DuplicateId",
    }
}

pub fn cancel_reject(r: CancelRejectReason) -> &'static str {
    match r {
        CancelRejectReason::Unknown => "Unknown",
        CancelRejectReason::TooLate => "TooLate",
        CancelRejectReason::InvalidQty => "InvalidQty",
    }
}

pub fn expire(r: ExpireReason) -> &'static str {
    match r {
        ExpireReason::Ioc => "Ioc",
        ExpireReason::MarketRemainder => "MarketRemainder",
        ExpireReason::NoLiquidity => "NoLiquidity",
        ExpireReason::Stp => "Stp",
        ExpireReason::SessionClose => "SessionClose",
    }
}

pub fn delivery(k: &DeliveryKind) -> (&'static str, Option<u64>) {
    match k {
        DeliveryKind::Md { batch_id } => ("Md", Some(*batch_id)),
        DeliveryKind::Snapshot { batch_id } => ("Snapshot", Some(*batch_id)),
        DeliveryKind::Glimpse { batch_id } => ("Glimpse", Some(*batch_id)),
        DeliveryKind::Reports => ("Reports", None),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde::Serialize;

    fn serde_name<T: Serialize>(x: T) -> String {
        serde_json::to_value(x).unwrap().as_str().unwrap().to_string()
    }

    #[test]
    fn names_are_serde_names_and_in_their_dictionaries() {
        for s in [Side::Buy, Side::Sell] {
            assert_eq!(side(s), serde_name(s));
        }
        for o in [OrdType::Limit, OrdType::Market] {
            assert!(ORD_TYPE.contains(&ord_type(o)) && ord_type(o) == serde_name(o));
        }
        for t in [Tif::Day, Tif::Ioc, Tif::Fok] {
            assert!(TIF.contains(&tif(t)) && tif(t) == serde_name(t));
        }
        for c in [SessionCmd::Open, SessionCmd::Halt, SessionCmd::Resume, SessionCmd::Close] {
            assert!(SESSION_CMD.contains(&session_cmd(c)) && session_cmd(c) == serde_name(c));
        }
        for s in [SessionState::Closed, SessionState::Continuous, SessionState::Halted] {
            assert!(SESSION_STATE.contains(&session_state(s)) && session_state(s) == serde_name(s));
        }
        for l in [Liquidity::Add, Liquidity::HiddenAdd, Liquidity::Remove] {
            assert!(LIQ.contains(&liq(l)) && liq(l) == serde_name(l));
        }
        use RejectReason as R;
        for r in [
            R::InvalidPrice,
            R::Tick,
            R::Size,
            R::MaxSize,
            R::PriceBand,
            R::Session,
            R::PostOnlyWouldTake,
            R::FokUnfillable,
            R::DuplicateId,
        ] {
            assert!(REASON.contains(&reject(r)) && reject(r) == serde_name(r));
        }
        for r in [CancelRejectReason::Unknown, CancelRejectReason::TooLate, CancelRejectReason::InvalidQty] {
            assert!(REASON.contains(&cancel_reject(r)) && cancel_reject(r) == serde_name(r));
        }
        use ExpireReason as E;
        for r in [E::Ioc, E::MarketRemainder, E::NoLiquidity, E::Stp, E::SessionClose] {
            assert!(REASON.contains(&expire(r)) && expire(r) == serde_name(r));
        }
        let mut all = REASON.to_vec();
        all.sort();
        all.dedup();
        assert_eq!(all.len(), REASON.len(), "reason names must be distinct");
    }
}
