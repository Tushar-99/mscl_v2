//! Deterministic random inbound-message streams for fuzzing (T-15), determinism tests (T-13), differential testing
//! against the Python reference engine, and engine throughput benchmarks (EXP-13).
//!
//! The generator does not look at the engine: it tracks the ids it has sent, so it naturally produces cancels of
//! filled orders, duplicate ids, wrong owners, off-grid prices and other edge cases.

use mscl_core::*;
use mscl_profile::Profile;

/// xorshift64* (deterministic, dependency-free).
#[derive(Clone, Debug)]
pub struct Rng(u64);

impl Rng {
    pub fn new(seed: u64) -> Self {
        Rng(seed.wrapping_mul(0x9E37_79B9_7F4A_7C15) | 1)
    }
    #[inline]
    pub fn next_u64(&mut self) -> u64 {
        let mut x = self.0;
        x ^= x >> 12;
        x ^= x << 25;
        x ^= x >> 27;
        self.0 = x;
        x.wrapping_mul(0x2545_F491_4F6C_DD1D)
    }
    #[inline]
    pub fn below(&mut self, n: u64) -> u64 {
        self.next_u64() % n
    }
    #[inline]
    pub fn chance(&mut self, p_per_mille: u64) -> bool {
        self.below(1000) < p_per_mille
    }
    pub fn range_i64(&mut self, lo: i64, hi: i64) -> i64 {
        lo + self.below((hi - lo + 1) as u64) as i64
    }
}

#[derive(Clone, Debug)]
pub struct GenCfg {
    pub n_owners: u32,
    /// Centre of the price walk (integer price units).
    pub center: Price,
    /// Typical half-width of order placement, in ticks of the profile at the centre.
    pub width_ticks: i64,
    /// Include malformed messages (off-grid prices, zero sizes, duplicates).
    pub edge_cases: bool,
    /// Include session changes and price bands.
    pub sessions: bool,
}

impl Default for GenCfg {
    fn default() -> Self {
        GenCfg { n_owners: 5, center: 1_000_000, width_ticks: 6, edge_cases: true, sessions: true }
    }
}

pub struct StreamGen {
    rng: Rng,
    profile: Profile,
    cfg: GenCfg,
    mid: Price,
    ts: TsNs,
    next_id: OrderId,
    recent: Vec<(OrderId, OwnerId, Side)>,
}

const SIZES: [Qty; 9] = [1, 5, 10, 40, 50, 100, 200, 300, 500];

impl StreamGen {
    pub fn new(seed: u64, profile: Profile, cfg: GenCfg) -> Self {
        let mid = cfg.center;
        StreamGen { rng: Rng::new(seed), profile, cfg, mid, ts: 34_200_000_000_000, next_id: 1, recent: Vec::new() }
    }

    fn remember(&mut self, id: OrderId, owner: OwnerId, side: Side) {
        if self.recent.len() >= 512 {
            let k = self.rng.below(512) as usize;
            self.recent.swap_remove(k);
        }
        self.recent.push((id, owner, side));
    }

    fn pick_recent(&mut self) -> Option<(OrderId, OwnerId, Side)> {
        if self.recent.is_empty() {
            return None;
        }
        // bias towards recent ids
        let n = self.recent.len() as u64;
        let k = if self.rng.chance(700) { n - 1 - self.rng.below(n.min(32)) } else { self.rng.below(n) };
        Some(self.recent[k as usize])
    }

    fn price_near(&mut self, side: Side, aggressive: bool) -> Price {
        let t = self.profile.tick_at(self.mid);
        let off = self.rng.range_i64(0, self.cfg.width_ticks);
        let raw = match (side, aggressive) {
            (Side::Buy, false) => self.mid - off * t,
            (Side::Buy, true) => self.mid + off * t,
            (Side::Sell, false) => self.mid + off * t,
            (Side::Sell, true) => self.mid - off * t,
        };
        self.profile.floor_to_tick(raw.max(1))
    }

    fn owner(&mut self) -> OwnerId {
        self.rng.below(self.cfg.n_owners as u64) as OwnerId
    }

    pub fn next_msg(&mut self) -> TimedInbound {
        self.ts += 1 + self.rng.below(2_000) as i64;
        if self.rng.chance(20) {
            let t = self.profile.tick_at(self.mid);
            let step = if self.rng.chance(500) { t } else { -t };
            self.mid = self.profile.floor_to_tick((self.mid + step).max(2 * t));
        }
        let r = self.rng.below(1000);
        let msg = if self.cfg.sessions && r < 6 {
            // halts and closes are rare and short-lived, so most of the stream is continuous trading
            let cmd = match self.rng.below(100) {
                0..=9 => SessionCmd::Halt,
                10..=12 => SessionCmd::Close,
                13..=56 => SessionCmd::Resume,
                _ => SessionCmd::Open,
            };
            Inbound::Session { cmd }
        } else if self.cfg.sessions && r < 12 {
            if self.rng.chance(300) {
                Inbound::SetBand { lo: None, hi: None }
            } else {
                let w = self.mid / 50;
                Inbound::SetBand {
                    lo: Some(self.profile.ceil_to_tick(self.mid - w)),
                    hi: Some(self.profile.floor_to_tick(self.mid + w)),
                }
            }
        } else if r < 22 {
            Inbound::MassCancel {
                owner: self.owner(),
                side: if self.rng.chance(500) { None } else { Some(Side::Sell) },
            }
        } else if r < 230 {
            match self.pick_recent() {
                Some((id, owner, _)) => {
                    let owner = if self.rng.chance(50) { (owner + 1) % self.cfg.n_owners } else { owner };
                    Inbound::Cancel { owner, id }
                }
                None => self.new_order(),
            }
        } else if r < 310 {
            match self.pick_recent() {
                Some((id, owner, _)) => {
                    let qty = if self.rng.chance(100) { 0 } else { SIZES[self.rng.below(SIZES.len() as u64) as usize] };
                    Inbound::ModifyQtyDown { owner, id, qty }
                }
                None => self.new_order(),
            }
        } else if r < 390 {
            match self.pick_recent() {
                Some((id, owner, side)) => {
                    let new_id = self.next_id;
                    self.next_id += 1;
                    let aggressive = self.rng.chance(200);
                    let mut price = self.price_near(side, aggressive);
                    if self.cfg.edge_cases && self.rng.chance(30) {
                        price += 1; // off grid (unless the tick is 1)
                    }
                    let qty = SIZES[self.rng.below(SIZES.len() as u64) as usize];
                    self.remember(new_id, owner, side);
                    Inbound::Replace { owner, id, new_id, price, qty }
                }
                None => self.new_order(),
            }
        } else {
            self.new_order()
        };
        TimedInbound { ts: self.ts, msg }
    }

    fn new_order(&mut self) -> Inbound {
        let side = if self.rng.chance(500) { Side::Buy } else { Side::Sell };
        let owner = self.owner();
        let mut id = self.next_id;
        self.next_id += 1;
        let ord_type = if self.rng.chance(50) { OrdType::Market } else { OrdType::Limit };
        let aggressive = self.rng.chance(250);
        let mut price = Some(self.price_near(side, aggressive));
        let mut qty = SIZES[self.rng.below(SIZES.len() as u64) as usize];
        let tif = match self.rng.below(100) {
            0..=84 => Tif::Day,
            85..=94 => Tif::Ioc,
            _ => Tif::Fok,
        };
        let post_only = self.rng.chance(60);
        let non_displayed = self.rng.chance(70);
        let elo = self.rng.chance(50);
        let display = if !non_displayed && qty >= 3 && self.rng.chance(60) { Some((qty / 3).max(1)) } else { None };
        // owners 1 and 2 share STP group 1 half of the time
        let stp = if (owner == 1 || owner == 2) && self.rng.chance(500) { Some(1) } else { None };
        if self.cfg.edge_cases && self.rng.chance(40) {
            match self.rng.below(6) {
                0 => price = price.map(|p| p + 1),
                1 => qty = 0,
                2 => price = None,
                3 => {
                    if let Some((rid, _, _)) = self.pick_recent() {
                        id = rid; // duplicate (or finished) id
                    }
                }
                4 => qty = 5_000_000,
                _ => price = Some(-100),
            }
        }
        self.remember(id, owner, side);
        Inbound::New(NewOrder {
            id,
            owner,
            side,
            ord_type,
            price: if ord_type == OrdType::Market { None } else { price },
            qty,
            display,
            tif,
            post_only,
            non_displayed,
            elo,
            stp,
        })
    }
}
