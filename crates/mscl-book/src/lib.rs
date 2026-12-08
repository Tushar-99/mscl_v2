//! Market-by-order (MBO) limit order book (`matching_engine_specification.md` §2).
//!
//! * One `BTreeMap<Price, Level>` per side. Each level holds one FIFO queue per priority class
//!   (ELO-displayed, displayed, non-displayed), plus incrementally maintained displayed / hidden totals.
//! * Orders live in a slab arena with intrusive doubly-linked queues, so cancels are O(1) and
//!   add-to-existing-level is O(1) plus the level lookup. An id → slot hash map gives O(1) id lookup.
//! * Deviation from the spec: the dense price ladder of §2 is replaced by a `BTreeMap` (O(log levels) per level
//!   lookup). The ladder is an optimisation to adopt only if EXP-13 shows the map is the bottleneck.
//!
//! The book is a passive data structure: it never matches. Matching rules live in `mscl-engine`.

use mscl_core::{OrderId, OwnerId, Price, PriorityClass, Qty, Side};
use rustc_hash::FxHashMap;
use std::collections::btree_map;
use std::collections::BTreeMap;

pub const NIL: u32 = u32::MAX;
const N_CLASSES: usize = 3;

/// A resting order. `entry` is the priority key within its class queue (strictly increasing from head to tail);
/// regular orders get positive increasing entries, replay seeds negative decreasing ones (they predate the data).
#[derive(Clone, Debug)]
pub struct Node {
    pub id: OrderId,
    pub owner: OwnerId,
    pub side: Side,
    pub price: Price,
    /// Displayed quantity (0 for non-displayed orders).
    pub disp: Qty,
    /// Hidden quantity: the whole order for non-displayed orders, the reserve for iceberg orders.
    pub hidden: Qty,
    /// Display tranche of a reserve order (0 if not a reserve order).
    pub refresh: Qty,
    pub class: PriorityClass,
    pub entry: i64,
    pub stp: Option<u32>,
    /// Synthetic replay order standing for volume that predates the data.
    pub seed: bool,
    prev: u32,
    next: u32,
    live: bool,
}

impl Node {
    #[allow(clippy::too_many_arguments)]
    pub fn new(
        id: OrderId,
        owner: OwnerId,
        side: Side,
        price: Price,
        disp: Qty,
        hidden: Qty,
        refresh: Qty,
        class: PriorityClass,
        entry: i64,
        stp: Option<u32>,
        seed: bool,
    ) -> Self {
        Node {
            id,
            owner,
            side,
            price,
            disp,
            hidden,
            refresh,
            class,
            entry,
            stp,
            seed,
            prev: NIL,
            next: NIL,
            live: true,
        }
    }
    #[inline]
    pub fn total(&self) -> Qty {
        self.disp + self.hidden
    }
}

#[derive(Clone, Copy, Debug)]
pub struct ClassQueue {
    pub head: u32,
    pub tail: u32,
    pub len: u32,
}

impl Default for ClassQueue {
    fn default() -> Self {
        ClassQueue { head: NIL, tail: NIL, len: 0 }
    }
}

#[derive(Clone, Debug, Default)]
pub struct Level {
    pub classes: [ClassQueue; N_CLASSES],
    pub disp: Qty,
    pub hidden: Qty,
    pub n: u32,
}

/// Iterator over a side's levels from the best price outward.
pub enum LevelIter<'a> {
    Fwd(btree_map::Iter<'a, Price, Level>),
    Rev(std::iter::Rev<btree_map::Iter<'a, Price, Level>>),
}

impl<'a> Iterator for LevelIter<'a> {
    type Item = (&'a Price, &'a Level);
    #[inline]
    fn next(&mut self) -> Option<Self::Item> {
        match self {
            LevelIter::Fwd(i) => i.next(),
            LevelIter::Rev(i) => i.next(),
        }
    }
}

#[derive(Default)]
pub struct Book {
    levels: [BTreeMap<Price, Level>; 2],
    nodes: Vec<Node>,
    free: Vec<u32>,
    index: FxHashMap<OrderId, u32>,
}

impl Book {
    pub fn new() -> Self {
        Self::default()
    }

    /// Number of resting orders.
    pub fn len(&self) -> usize {
        self.index.len()
    }
    pub fn is_empty(&self) -> bool {
        self.index.is_empty()
    }

    #[inline]
    pub fn get(&self, id: OrderId) -> Option<u32> {
        self.index.get(&id).copied()
    }
    #[inline]
    pub fn node(&self, idx: u32) -> &Node {
        &self.nodes[idx as usize]
    }
    #[inline]
    pub fn level(&self, side: Side, price: Price) -> Option<&Level> {
        self.levels[side.idx()].get(&price)
    }
    pub fn n_levels(&self, side: Side) -> usize {
        self.levels[side.idx()].len()
    }

    /// Levels of `side` from the best price outward (bids descending, asks ascending).
    pub fn levels_from_best(&self, side: Side) -> LevelIter<'_> {
        match side {
            Side::Buy => LevelIter::Rev(self.levels[0].iter().rev()),
            Side::Sell => LevelIter::Fwd(self.levels[1].iter()),
        }
    }

    /// Best price with any resting interest (displayed or hidden).
    #[inline]
    pub fn best_any(&self, side: Side) -> Option<Price> {
        match side {
            Side::Buy => self.levels[0].last_key_value().map(|(p, _)| *p),
            Side::Sell => self.levels[1].first_key_value().map(|(p, _)| *p),
        }
    }

    /// Best price with displayed interest (what the venue publishes as the BBO).
    pub fn best_displayed(&self, side: Side) -> Option<Price> {
        self.levels_from_best(side).find(|(_, l)| l.disp > 0).map(|(p, _)| *p)
    }

    /// Top `n` displayed levels (price, displayed qty) from the best, skipping hidden-only levels.
    pub fn top_displayed(&self, side: Side, n: usize, out: &mut Vec<(Price, Qty)>) {
        out.clear();
        for (p, l) in self.levels_from_best(side) {
            if out.len() >= n {
                break;
            }
            if l.disp > 0 {
                out.push((*p, l.disp));
            }
        }
    }

    /// Total executable quantity (displayed + hidden) on the side opposite to an incoming `side` order with limit
    /// `limit` (FOK check).
    pub fn executable_qty(&self, side: Side, limit: Price) -> Qty {
        let mut q = 0;
        for (p, l) in self.levels_from_best(side.opposite()) {
            if !side.crosses(limit, *p) {
                break;
            }
            q += l.disp + l.hidden;
        }
        q
    }

    /// Highest-priority resting order at (side, price): head of the first non-empty class queue.
    #[inline]
    pub fn head(&self, side: Side, price: Price) -> Option<u32> {
        let l = self.levels[side.idx()].get(&price)?;
        l.classes.iter().find(|q| q.head != NIL).map(|q| q.head)
    }

    /// Slots of the queue (side, price, class) from head to tail.
    pub fn queue(&self, side: Side, price: Price, class: PriorityClass) -> Vec<u32> {
        let mut v = Vec::new();
        if let Some(l) = self.level(side, price) {
            let mut i = l.classes[class.idx()].head;
            while i != NIL {
                v.push(i);
                i = self.nodes[i as usize].next;
            }
        }
        v
    }

    /// Nodes of the queue (side, price, class) from head to tail, without allocating.
    pub fn queue_nodes(&self, side: Side, price: Price, class: PriorityClass) -> impl Iterator<Item = &Node> + '_ {
        let head = self.level(side, price).map_or(NIL, |l| l.classes[class.idx()].head);
        std::iter::successors((head != NIL).then_some(head), move |&i| {
            let n = self.nodes[i as usize].next;
            (n != NIL).then_some(n)
        })
        .map(move |i| &self.nodes[i as usize])
    }

    /// First non-seed order in the queue (side, price, class): the head among orders seen in the data.
    pub fn first_nonseed(&self, side: Side, price: Price, class: PriorityClass) -> Option<u32> {
        let l = self.level(side, price)?;
        let mut i = l.classes[class.idx()].head;
        while i != NIL {
            if !self.nodes[i as usize].seed {
                return Some(i);
            }
            i = self.nodes[i as usize].next;
        }
        None
    }

    /// Front node of the queue (side, price, class), if any.
    pub fn front(&self, side: Side, price: Price, class: PriorityClass) -> Option<u32> {
        let l = self.level(side, price)?;
        let h = l.classes[class.idx()].head;
        (h != NIL).then_some(h)
    }

    /// Live orders of `owner` (optionally one side), sorted by priority entry.
    pub fn orders_of(&self, owner: OwnerId, side: Option<Side>) -> Vec<u32> {
        let mut v: Vec<u32> = self
            .index
            .values()
            .copied()
            .filter(|&i| {
                let n = &self.nodes[i as usize];
                n.owner == owner && side.is_none_or(|s| n.side == s)
            })
            .collect();
        v.sort_by_key(|&i| (self.nodes[i as usize].entry, self.nodes[i as usize].id));
        v
    }

    /// All live orders sorted by priority entry (deterministic order for session close).
    pub fn all_orders(&self) -> Vec<u32> {
        let mut v: Vec<u32> = self.index.values().copied().collect();
        v.sort_by_key(|&i| (self.nodes[i as usize].entry, self.nodes[i as usize].id));
        v
    }

    // ------------------------------------------------------------------ mutations

    /// Insert a node at the tail (or, for replay seeds, the front) of its class queue. The id must not be live.
    pub fn insert(&mut self, mut n: Node, front: bool) -> u32 {
        debug_assert!(!self.index.contains_key(&n.id), "duplicate id {}", n.id);
        debug_assert!(n.total() > 0, "zero-size order {}", n.id);
        n.prev = NIL;
        n.next = NIL;
        n.live = true;
        let idx = match self.free.pop() {
            Some(i) => {
                self.nodes[i as usize] = n;
                i
            }
            None => {
                self.nodes.push(n);
                (self.nodes.len() - 1) as u32
            }
        };
        let (side, price, class, disp, hidden, id) = {
            let n = &self.nodes[idx as usize];
            (n.side, n.price, n.class, n.disp, n.hidden, n.id)
        };
        let level = self.levels[side.idx()].entry(price).or_default();
        level.disp += disp;
        level.hidden += hidden;
        level.n += 1;
        let q = &mut level.classes[class.idx()];
        link(&mut self.nodes, q, idx, front);
        self.index.insert(id, idx);
        idx
    }

    /// Remove a live node from the book; returns a copy of it.
    pub fn remove(&mut self, idx: u32) -> Node {
        let (side, price, class, disp, hidden, id) = {
            let n = &self.nodes[idx as usize];
            debug_assert!(n.live);
            (n.side, n.price, n.class, n.disp, n.hidden, n.id)
        };
        let map = &mut self.levels[side.idx()];
        let level = map.get_mut(&price).expect("level of a live order exists");
        unlink(&mut self.nodes, &mut level.classes[class.idx()], idx);
        level.disp -= disp;
        level.hidden -= hidden;
        level.n -= 1;
        if level.n == 0 {
            map.remove(&price);
        }
        self.index.remove(&id);
        let n = &mut self.nodes[idx as usize];
        n.live = false;
        let copy = n.clone();
        self.free.push(idx);
        copy
    }

    /// Decrease a node's displayed / hidden quantities (the node stays in place, even if it reaches zero; callers
    /// remove zero-size nodes).
    pub fn reduce(&mut self, idx: u32, disp_dec: Qty, hidden_dec: Qty) {
        let n = &mut self.nodes[idx as usize];
        debug_assert!(n.disp >= disp_dec && n.hidden >= hidden_dec);
        n.disp -= disp_dec;
        n.hidden -= hidden_dec;
        let level = self.levels[n.side.idx()].get_mut(&n.price).expect("level exists");
        level.disp -= disp_dec;
        level.hidden -= hidden_dec;
    }

    /// Increase a node's displayed / hidden quantities in place (replay seeds, reserve refresh).
    pub fn increase(&mut self, idx: u32, disp_inc: Qty, hidden_inc: Qty) {
        let n = &mut self.nodes[idx as usize];
        n.disp += disp_inc;
        n.hidden += hidden_inc;
        let level = self.levels[n.side.idx()].get_mut(&n.price).expect("level exists");
        level.disp += disp_inc;
        level.hidden += hidden_inc;
    }

    /// Move a node to the tail of its class queue with a new priority entry (reserve refresh).
    pub fn move_to_tail(&mut self, idx: u32, entry: i64) {
        let (side, price, class) = {
            let n = &self.nodes[idx as usize];
            (n.side, n.price, n.class)
        };
        let level = self.levels[side.idx()].get_mut(&price).expect("level exists");
        let q = &mut level.classes[class.idx()];
        unlink(&mut self.nodes, q, idx);
        link(&mut self.nodes, q, idx, false);
        self.nodes[idx as usize].entry = entry;
    }

    // ------------------------------------------------------------------ invariants (INV-2, INV-3, INV-4, INV-10)

    /// Full consistency check (O(orders)). Returns the first violation found.
    pub fn check_invariants(&self) -> Result<(), String> {
        let mut seen = 0usize;
        for side in [Side::Buy, Side::Sell] {
            for (&price, level) in &self.levels[side.idx()] {
                let (mut d, mut h, mut n) = (0, 0, 0u32);
                for class in PriorityClass::ALL {
                    let q = &level.classes[class.idx()];
                    let mut i = q.head;
                    let mut prev = NIL;
                    let mut last_entry = i64::MIN;
                    let mut len = 0u32;
                    while i != NIL {
                        let node = &self.nodes[i as usize];
                        if !node.live {
                            return Err(format!("dead node {} linked at {price}", node.id));
                        }
                        if node.side != side || node.price != price || node.class != class {
                            return Err(format!("node {} in wrong queue", node.id));
                        }
                        if node.prev != prev {
                            return Err(format!("broken back link at node {}", node.id));
                        }
                        if node.entry <= last_entry {
                            return Err(format!("INV-3: entry order violated at node {} ({price})", node.id));
                        }
                        if node.total() == 0 {
                            return Err(format!("INV-4: zero-size resting order {}", node.id));
                        }
                        if !class.displayed() && node.disp != 0 {
                            return Err(format!("non-displayed order {} has displayed qty", node.id));
                        }
                        if class.displayed() && node.disp == 0 {
                            return Err(format!("displayed order {} has no displayed qty", node.id));
                        }
                        if self.index.get(&node.id) != Some(&i) {
                            return Err(format!("INV-10: index mismatch for {}", node.id));
                        }
                        last_entry = node.entry;
                        d += node.disp;
                        h += node.hidden;
                        len += 1;
                        prev = i;
                        i = node.next;
                    }
                    if q.tail != prev || q.len != len {
                        return Err(format!("queue tail/len mismatch at {price} class {class:?}"));
                    }
                    n += len;
                }
                if d != level.disp || h != level.hidden || n != level.n {
                    return Err(format!(
                        "INV-2: level aggregates at {side:?} {price}: disp {} vs {d}, hidden {} vs {h}, n {} vs {n}",
                        level.disp, level.hidden, level.n
                    ));
                }
                if n == 0 {
                    return Err(format!("empty level kept at {price}"));
                }
                seen += n as usize;
            }
        }
        if seen != self.index.len() {
            return Err(format!("INV-10: {} linked orders vs {} indexed", seen, self.index.len()));
        }
        Ok(())
    }
}

fn link(nodes: &mut [Node], q: &mut ClassQueue, idx: u32, front: bool) {
    if q.head == NIL {
        q.head = idx;
        q.tail = idx;
        nodes[idx as usize].prev = NIL;
        nodes[idx as usize].next = NIL;
    } else if front {
        nodes[idx as usize].prev = NIL;
        nodes[idx as usize].next = q.head;
        nodes[q.head as usize].prev = idx;
        q.head = idx;
    } else {
        nodes[idx as usize].prev = q.tail;
        nodes[idx as usize].next = NIL;
        nodes[q.tail as usize].next = idx;
        q.tail = idx;
    }
    q.len += 1;
}

fn unlink(nodes: &mut [Node], q: &mut ClassQueue, idx: u32) {
    let (prev, next) = (nodes[idx as usize].prev, nodes[idx as usize].next);
    if prev != NIL {
        nodes[prev as usize].next = next;
    } else {
        q.head = next;
    }
    if next != NIL {
        nodes[next as usize].prev = prev;
    } else {
        q.tail = prev;
    }
    nodes[idx as usize].prev = NIL;
    nodes[idx as usize].next = NIL;
    q.len -= 1;
}

#[cfg(test)]
mod tests {
    use super::*;

    fn n(id: u64, side: Side, price: i64, q: u64, entry: i64) -> Node {
        Node::new(id, 0, side, price, q, 0, 0, PriorityClass::Displayed, entry, None, false)
    }

    #[test]
    fn insert_remove_aggregates() {
        let mut b = Book::new();
        let a = b.insert(n(1, Side::Buy, 100, 10, 1), false);
        let c = b.insert(n(2, Side::Buy, 100, 5, 2), false);
        b.insert(n(3, Side::Buy, 99, 7, 3), false);
        b.insert(n(4, Side::Sell, 101, 3, 4), false);
        b.check_invariants().unwrap();
        assert_eq!(b.best_any(Side::Buy), Some(100));
        assert_eq!(b.best_any(Side::Sell), Some(101));
        assert_eq!(b.level(Side::Buy, 100).unwrap().disp, 15);
        assert_eq!(b.head(Side::Buy, 100), Some(a));
        b.remove(a);
        assert_eq!(b.head(Side::Buy, 100), Some(c));
        b.remove(c);
        assert!(b.level(Side::Buy, 100).is_none());
        assert_eq!(b.best_any(Side::Buy), Some(99));
        b.check_invariants().unwrap();
        let mut out = Vec::new();
        b.top_displayed(Side::Buy, 10, &mut out);
        assert_eq!(out, vec![(99, 7)]);
    }

    #[test]
    fn slots_are_reused_and_front_insert() {
        let mut b = Book::new();
        let a = b.insert(n(1, Side::Sell, 200, 1, 1), false);
        b.remove(a);
        let c = b.insert(n(2, Side::Sell, 200, 2, 2), false);
        assert_eq!(a, c);
        let s = b.insert(n(9, Side::Sell, 200, 4, -1), true);
        assert_eq!(b.head(Side::Sell, 200), Some(s));
        b.move_to_tail(s, 5);
        assert_eq!(b.head(Side::Sell, 200), Some(c));
        b.check_invariants().unwrap();
    }
}
