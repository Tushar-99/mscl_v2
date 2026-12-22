"""Shared settings of the Stage 7 development experiments (development data only, `calibration_methodology.md` §2)."""

from __future__ import annotations

import pickle
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "data"
FLOW_REAL = DATA / "flow" / "real"

# Eras of the 20 raw ITCH days (scripts/cluster/itch_days.txt). Calibration never pools eras (§9).
ERAS = {
    "A": ["2019-01-30", "2019-03-27", "2019-05-30", "2019-07-30", "2019-08-30", "2019-10-18", "2019-10-30",
          "2019-12-30", "2020-01-30", "2021-07-13", "2021-08-13"],
    "C": ["2025-11-28", "2025-12-08", "2025-12-09", "2025-12-10", "2025-12-11", "2025-12-12", "2026-05-15",
          "2026-05-18", "2026-06-12"],
}
# Days whose regular session is not the full 09:30–16:00 (the D-D window 09:45–15:45 would contain extended hours):
# excluded from the Stage 7 screens from increment 2 on.
HALF_DAYS = {"2025-11-28": "early close 13:00 (day after Thanksgiving); 13:00–15:45 is post-close extended trading"}

# Development stocks (experimental_protocol.md: 2 small-tick, 2 large-tick; EV-04)
DEV = ["AMD", "MSFT", "INTC", "NVDA"]

# Confirmation study (runs/confirm/PREREGISTRATION.md). Out-of-time days: era-C calendar, never in a development
# fold (screen_days and the folds read ERAS only); models for them are fitted on the full era-C development days.
OOT_DAYS = ["2025-12-16", "2025-12-17", "2025-12-18"]
# Out-of-instrument set: the ingested instruments never used in development.
OOI = ["AAPL", "ADBE", "AMZN", "AVGO", "CMCSA", "COST", "CSCO", "EA", "FB", "META", "GOOG", "MU", "NFLX", "PEP", "PFE",
       "PYPL", "QCOM", "SBUX", "T", "TSLA", "VZ"]
# Tickers that name a different security in the other era (Facebook: FB until June 2022, META after).
EXCLUDED = {("FB", "C"), ("META", "A")}


def era_of(date: str) -> str:
    if date in OOT_DAYS:
        return "C"
    for e, days in ERAS.items():
        if date in days:
            return e
    raise KeyError(date)


def real_stem(sym: str, date: str) -> Path:
    return FLOW_REAL / date / sym


def save_pickle(obj, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "wb") as f:
        pickle.dump(obj, f, protocol=pickle.HIGHEST_PROTOCOL)
    tmp.replace(path)


def load_pickle(path: Path):
    with open(path, "rb") as f:
        return pickle.load(f)
