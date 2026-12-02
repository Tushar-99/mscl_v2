//! A kernel `ReplaySource` over an ingested ITCH symbol table (modes M1 / M2).
//!
//! * **Messages:** A / F → add; E / C → execute (side and price from the source's own order map); X → reduce;
//!   D → delete; U → delete + add; P → hidden trade.
//! * **Trading state (H):** H / P / Q → session halt, T → resume (only on a change).
//! * **Unknown references** are counted and skipped (0 from the feed start, see `replay::Integrity`).
//! * **Laziness:** rows are read one record batch at a time.

use crate::ingest::Row;
use crate::replay::RowStream;
use mscl_core::*;
use mscl_engine::ReplayMsg;
use mscl_kernel::{ReplayItem, ReplaySource};
use std::collections::{HashMap, VecDeque};
use std::path::Path;

pub struct ItchSource {
    batches: Box<dyn Iterator<Item = Result<Vec<Row>, String>>>,
    rows: VecDeque<Row>,
    orders: HashMap<OrderId, (Side, Price, Qty)>,
    pending: VecDeque<(TsNs, ReplayItem)>,
    halted: bool,
    end: Option<TsNs>,
    pub rows_read: u64,
    pub unknown_refs: u64,
    pub error: Option<String>,
}

impl ItchSource {
    /// Stream `path` (an ingested `<SYM>.arrow`) up to `end` (inclusive; None = whole day).
    pub fn open(path: &Path, end: Option<TsNs>) -> Result<Self, String> {
        Ok(ItchSource {
            batches: Box::new(RowStream::open(path)?.batches()),
            rows: VecDeque::new(),
            orders: HashMap::new(),
            pending: VecDeque::new(),
            halted: false,
            end,
            rows_read: 0,
            unknown_refs: 0,
            error: None,
        })
    }

    fn next_row(&mut self) -> Option<Row> {
        while self.rows.is_empty() {
            match self.batches.next()? {
                Ok(v) => self.rows.extend(v),
                Err(e) => {
                    self.error = Some(e);
                    return None;
                }
            }
        }
        self.rows_read += 1;
        self.rows.pop_front()
    }

    fn convert(&mut self, r: &Row) {
        let t = r.ts;
        let side = |c: Option<u8>| match c {
            Some(b'B') => Some(Side::Buy),
            Some(b'S') => Some(Side::Sell),
            _ => None,
        };
        let mut push = |m: ReplayMsg| self.pending.push_back((t, ReplayItem::Msg(m)));
        match r.typ {
            b'A' | b'F' => {
                let (id, s, q, p) = (r.r#ref.unwrap(), side(r.side).unwrap(), r.shares.unwrap(), r.price.unwrap());
                self.orders.insert(id, (s, p, q));
                push(ReplayMsg::Add { id, side: s, price: p, qty: q });
            }
            b'E' | b'C' | b'X' => {
                let (id, q) = (r.r#ref.unwrap(), r.shares.unwrap());
                let Some(o) = self.orders.get_mut(&id) else {
                    self.unknown_refs += 1;
                    return;
                };
                let (s, p) = (o.0, o.1);
                o.2 = o.2.saturating_sub(q);
                if o.2 == 0 {
                    self.orders.remove(&id);
                }
                let mut push = |m: ReplayMsg| self.pending.push_back((t, ReplayItem::Msg(m)));
                if r.typ == b'X' {
                    push(ReplayMsg::Reduce { id, side: s, price: p, qty: q });
                } else {
                    push(ReplayMsg::Execute { id, side: s, price: p, qty: q });
                }
            }
            b'D' => {
                let id = r.r#ref.unwrap();
                match self.orders.remove(&id) {
                    None => self.unknown_refs += 1,
                    Some((s, p, q)) => push(ReplayMsg::Delete { id, side: s, price: p, qty: q }),
                }
            }
            b'U' => {
                let (id, nid, q, np) = (r.r#ref.unwrap(), r.new_ref.unwrap(), r.shares.unwrap(), r.price.unwrap());
                match self.orders.remove(&id) {
                    None => self.unknown_refs += 1,
                    Some((s, p, left)) => {
                        self.pending
                            .push_back((t, ReplayItem::Msg(ReplayMsg::Delete { id, side: s, price: p, qty: left })));
                        self.orders.insert(nid, (s, np, q));
                        self.pending
                            .push_back((t, ReplayItem::Msg(ReplayMsg::Add { id: nid, side: s, price: np, qty: q })));
                    }
                }
            }
            b'P' => {
                if let Some(s) = side(r.side) {
                    push(ReplayMsg::HiddenTrade { side: s, price: r.price.unwrap(), qty: r.shares.unwrap() });
                }
            }
            b'H' => {
                let halt = matches!(r.code, Some(b'H' | b'P' | b'Q'));
                if halt != self.halted {
                    self.halted = halt;
                    let cmd = if halt { SessionCmd::Halt } else { SessionCmd::Resume };
                    self.pending.push_back((t, ReplayItem::Inbound(Inbound::Session { cmd })));
                }
            }
            _ => {}
        }
    }
}

impl ReplaySource for ItchSource {
    fn next_item(&mut self) -> Option<(TsNs, ReplayItem)> {
        loop {
            if let Some(x) = self.pending.pop_front() {
                return Some(x);
            }
            let r = self.next_row()?;
            if self.end.is_some_and(|e| r.ts > e) {
                return None;
            }
            self.convert(&r);
        }
    }
}
