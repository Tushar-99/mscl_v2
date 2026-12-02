"""Real-to-real (R2R) bands and the pass rule (`benchmark_design.md` §3, `statistical_fidelity.md` §3–4).

For one stock and era: the band of a metric is the q-quantile (q = 0.9) of the distances between all pairs of real
units. A simulated unit passes when its distance from its own real unit is at most the band. The metric passes
when the pass rate is not significantly below q (one-sided exact binomial test, α = 0.05). The scale-free summary
is ρ = d(sim, real) / median(R2R distances).

Development-grade simplifications (stated in the report): one regime class per era (no volatility terciles, too
few days); days are the units, so the binomial test is on day-level indicators directly.
"""

from __future__ import annotations

from itertools import combinations
from math import comb

import numpy as np

from .metrics import METRICS, distance, sim_distance


def binom_cdf(k: int, n: int, p: float) -> float:
    return float(sum(comb(n, j) * p**j * (1 - p) ** (n - j) for j in range(k + 1)))


def bands(real: dict[str, dict], q: float = 0.9) -> dict[str, dict]:
    """real: day → unit statistics. Returns metric → {band, median, n_pairs, distances}."""
    days = sorted(real)
    out = {}
    for mid, _, _ in METRICS:
        d = [distance(mid, real[a], real[b]) for a, b in combinations(days, 2)]
        d = np.array([x for x in d if np.isfinite(x)])
        out[mid] = {
            "band": float(np.quantile(d, q)) if len(d) else float("nan"),
            "median": float(np.median(d)) if len(d) else float("nan"),
            "n_pairs": int(len(d)),
            "distances": d.tolist(),
        }
    return out


def evaluate(real: dict[str, dict], sim: dict[str, dict], bnd: dict[str, dict], q: float = 0.9, alpha: float = 0.05):
    """sim: day → simulated statistics (seeds merged) for days present in `real`. Returns metric → result."""
    out = {}
    for mid, tier, name in METRICS:
        b = bnd[mid]
        per_day = {}
        for day in sorted(sim):
            if day not in real:
                continue
            d = sim_distance(mid, sim[day], real[day])
            per_day[day] = d
        valid = {k: v for k, v in per_day.items() if np.isfinite(v)}
        n = len(valid)
        if n == 0 or not np.isfinite(b["band"]):
            out[mid] = {"tier": tier, "name": name, "status": "insufficient", "n": n}
            continue
        k = sum(v <= b["band"] for v in valid.values())
        p = binom_cdf(k, n, q)
        d = np.array(list(valid.values()))
        # ρ = d / median R2R; when real days never differ (median 0), ρ is 0 for d = 0 and infinite otherwise
        rho = d / b["median"] if b["median"] > 0 else np.where(d == 0, 0.0, np.inf)
        out[mid] = {
            "tier": tier,
            "name": name,
            "n": n,
            "passes": int(k),
            "pass_rate": k / n,
            "p_value": p,
            "status": "fail" if p < alpha else "pass",
            "band": b["band"],
            "r2r_median": b["median"],
            "rho_median": float(np.nanmedian(rho)),
            "per_day": per_day,
        }
    return out
