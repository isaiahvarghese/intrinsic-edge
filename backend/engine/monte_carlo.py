"""Vectorised Monte Carlo DCF: no Python loop over simulations."""
from __future__ import annotations

import time

import numpy as np

from .dcf import MIN_SPREAD, YEARS, Assumptions, Bridge, clamp_g, run_core


def simulate(base_revenue: float, a: Assumptions, bridge: Bridge, wacc: float,
             price: float, n: int = 10_000, seed: int | None = 42,
             growth_sd: float = 0.03, margin_sd: float = 0.025,
             wacc_half_width: float = 0.015, bins: int = 40) -> dict:
    """Sample one growth shift and one margin shift per run (normal), WACC (triangular).

    Shifts are shared across years: a company that beats in Year 1 tends to keep
    beating. Independent yearly draws would average out and understate risk.
    Draws are independent of each other (no correlation is modelled).
    """
    start = time.perf_counter()
    rng = np.random.default_rng(seed)
    g = clamp_g(a.terminal_g)
    floor = g + MIN_SPREAD

    growth = np.clip(a.growth() + rng.normal(0.0, growth_sd, (n, 1)), -0.5, 2.0)
    margins = np.clip(a.margins() + rng.normal(0.0, margin_sd, (n, 1)), -0.5, 0.9)
    mode = max(wacc, floor)
    waccs = np.maximum(
        rng.triangular(mode - wacc_half_width, mode, mode + wacc_half_width, n), floor)

    values = run_core(base_revenue, a, bridge, growth.reshape(n, YEARS),
                      margins, waccs, np.full(n, g))["per_share"]
    values = np.maximum(values, 0.0)  # limited liability: a share cannot be negative

    p10, p25, p50, p75, p90 = np.percentile(values, [10, 25, 50, 75, 90])
    # Chart the middle 99% so outliers don't squash it. Percentiles use every run.
    lo, hi = np.percentile(values, [0.5, 99.5])
    if hi <= lo:
        lo, hi = lo - 0.5, hi + 0.5
    counts, edges = np.histogram(values, bins=bins, range=(lo, hi))
    prob = float((values > price).mean())
    elapsed = (time.perf_counter() - start) * 1000

    return {
        "n": n,
        "percentiles": {"p10": float(p10), "p25": float(p25), "p50": float(p50),
                        "p75": float(p75), "p90": float(p90)},
        "probability_undervalued": prob,
        "histogram": [{"lo": float(x), "hi": float(y), "mid": float((x + y) / 2), "count": int(c)}
                      for x, y, c in zip(edges[:-1], edges[1:], counts)],
        "execution_ms": round(elapsed, 3),
    }
