//! Market profiles: the venue's rules as data, so that the matching engine contains no venue-specific constants
//! (DR-03, `lob_mechanics.md` §5). Profiles are JSON files (`configs/profiles/*.json`); the YAML sketch in
//! `lob_mechanics.md` maps one-to-one onto these fields.

use mscl_core::{Price, Qty};
use serde::{Deserialize, Serialize};

/// Minimum price increment `tick` for prices `>= min_price` (until the next band).
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct TickBand {
    pub min_price: Price,
    pub tick: Price,
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
pub enum StpMode {
    /// Cancel the incoming (aggressing) order's remainder.
    #[default]
    CancelNewest,
    /// Cancel the resting order and continue matching.
    CancelOldest,
    /// Cancel both.
    CancelBoth,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Profile {
    pub name: String,
    /// Rules in force on this date (ISO), e.g. "2025-12-08".
    pub version: String,
    /// Dollars per integer price unit (1e-4 for the LOBSTER convention).
    pub price_unit: f64,
    /// Sorted by `min_price`; the first band must start at 0. [REG] Reg NMS Rule 612.
    pub tick_table: Vec<TickBand>,
    /// Orders above this size are rejected (`MaxSize`).
    pub max_order_qty: Qty,
    /// Market-order protection collar, in basis points of the best opposite price at arrival [SIM] (AS-02).
    pub market_collar_bps: i64,
    /// Post-only orders that would take liquidity: slide one tick behind the opposite best (true) or reject (false).
    pub post_only_slide: bool,
    pub stp_mode: StpMode,
    /// Keep finished background-order ids (enables `TooLate` answers for background cancels; costs memory).
    pub track_done_ids_for_background: bool,
    /// Engine starts in continuous trading (true) or closed (false).
    pub start_open: bool,
}

impl Profile {
    /// Profile `nasdaq_equity` for the 2025 rules as specified in `lob_mechanics.md` §2. The $0.005 second
    /// increment is not included: its compliance status is unverified (AS-01, task T-M1).
    pub fn nasdaq_equity() -> Self {
        Profile {
            name: "nasdaq_equity".into(),
            version: "2025-12-08".into(),
            price_unit: 1e-4,
            tick_table: vec![TickBand { min_price: 0, tick: 1 }, TickBand { min_price: 10_000, tick: 100 }],
            max_order_qty: 1_000_000,
            market_collar_bps: 500,
            post_only_slide: false,
            stp_mode: StpMode::CancelNewest,
            track_done_ids_for_background: false,
            start_open: true,
        }
    }

    pub fn from_json(s: &str) -> Result<Self, String> {
        let p: Profile = serde_json::from_str(s).map_err(|e| e.to_string())?;
        p.validate()?;
        Ok(p)
    }

    pub fn validate(&self) -> Result<(), String> {
        if self.tick_table.is_empty() || self.tick_table[0].min_price != 0 {
            return Err("tick_table must start at min_price 0".into());
        }
        for w in self.tick_table.windows(2) {
            if w[1].min_price <= w[0].min_price {
                return Err("tick_table must be strictly increasing in min_price".into());
            }
        }
        for b in &self.tick_table {
            if b.tick <= 0 {
                return Err("ticks must be positive".into());
            }
            if b.min_price % b.tick != 0 {
                return Err(format!("band start {} is not on its own tick grid {}", b.min_price, b.tick));
            }
        }
        if self.max_order_qty == 0 {
            return Err("max_order_qty must be positive".into());
        }
        Ok(())
    }

    /// Tick size in force at `price` (prices below 0 use the first band).
    #[inline]
    pub fn tick_at(&self, price: Price) -> Price {
        let mut t = self.tick_table[0].tick;
        for b in &self.tick_table {
            if price >= b.min_price {
                t = b.tick;
            } else {
                break;
            }
        }
        t
    }

    /// Is `price` a valid positive price on the grid?
    #[inline]
    pub fn on_grid(&self, price: Price) -> bool {
        price > 0 && price % self.tick_at(price) == 0
    }

    /// Largest grid price <= `x` (at least the smallest positive tick).
    pub fn floor_to_tick(&self, x: Price) -> Price {
        if x <= 0 {
            return self.tick_table[0].tick;
        }
        let t = self.tick_at(x);
        x - x.rem_euclid(t)
    }

    /// Smallest grid price >= `x`.
    pub fn ceil_to_tick(&self, x: Price) -> Price {
        if x <= 0 {
            return self.tick_table[0].tick;
        }
        let t = self.tick_at(x);
        let r = x.rem_euclid(t);
        let c = if r == 0 { x } else { x + t - r };
        // crossing into a coarser band can leave c off its own grid (e.g. 9_999.5 → band 100): re-check
        if self.on_grid(c) {
            c
        } else {
            self.ceil_to_tick(c + 1)
        }
    }

    /// Largest grid price strictly below `p`.
    pub fn tick_below(&self, p: Price) -> Price {
        self.floor_to_tick(p - 1)
    }

    /// Smallest grid price strictly above `p`.
    pub fn tick_above(&self, p: Price) -> Price {
        self.ceil_to_tick(p + 1)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn nasdaq_grid() {
        let p = Profile::nasdaq_equity();
        p.validate().unwrap();
        assert_eq!(p.tick_at(9_999), 1);
        assert_eq!(p.tick_at(10_000), 100);
        assert!(p.on_grid(1_000_000));
        assert!(!p.on_grid(1_000_050));
        assert!(p.on_grid(9_999));
        assert_eq!(p.floor_to_tick(1_000_099), 1_000_000);
        assert_eq!(p.ceil_to_tick(1_000_001), 1_000_100);
        assert_eq!(p.tick_below(1_000_000), 999_900);
        assert_eq!(p.tick_below(10_000), 9_999);
        assert_eq!(p.tick_above(9_999), 10_000);
        assert_eq!(p.tick_above(1_000_000), 1_000_100);
        assert!(!p.on_grid(0));
        assert!(!p.on_grid(-100));
    }

    #[test]
    fn json_roundtrip() {
        let p = Profile::nasdaq_equity();
        let s = serde_json::to_string_pretty(&p).unwrap();
        assert_eq!(Profile::from_json(&s).unwrap(), p);
    }
}

#[cfg(test)]
mod config_file {
    /// The shipped config file and the code-defined profile must not drift apart.
    #[test]
    fn nasdaq_equity_json_matches_code() {
        let path = concat!(env!("CARGO_MANIFEST_DIR"), "/../../configs/profiles/nasdaq_equity.json");
        let s = std::fs::read_to_string(path).unwrap();
        assert_eq!(super::Profile::from_json(&s).unwrap(), super::Profile::nasdaq_equity());
    }
}
