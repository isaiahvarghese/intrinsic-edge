"""Vectorised Monte Carlo DCF: no Python loop over simulations."""
from __future__ import annotations

import time

import numpy as np

from .dcf import (G_MAX, G_MIN, MIN_SPREAD, YEARS, Assumptions, Bridge, clamp_g,
                  run_core)


# Order: revenue growth, operating margin, WACC, terminal growth.
CORRELATION = np.array([
    [1.00, 0.60, -0.30, 0.15],
    [0.60, 1.00, -0.20, 0.00],
    [-0.30, -0.20, 1.00, 0.00],
    [0.15, 0.00, 0.00, 1.00],
])
CHOLESKY = np.linalg.cholesky(CORRELATION)  # raises if not positive definite


def correlated_shocks(rng: np.random.Generator, n: int, sds) -> np.ndarray:
    """(n, 4) zero-mean multivariate normal draws with CORRELATION."""
    return rng.standard_normal((n, 4)) @ CHOLESKY.T * np.asarray(sds)


def simulate(base_revenue: float, a: Assumptions, bridge: Bridge, wacc: float,
             price: float, n: int = 10_000, seed: int | None = 42,
             growth_sd: float = 0.03, margin_sd: float = 0.025,
             wacc_sd: float = 0.006, g_sd: float = 0.005, bins: int = 40) -> dict:
    """Correlated draws of growth, margin, WACC and terminal growth.

    Growth and margin shocks are shared across Years 1-5: a company that beats
    in Year 1 tends to keep beating. Limits applied after sampling weaken the
    correlations slightly when many draws hit them.
    """
    start = time.perf_counter()
    rng = np.random.default_rng(seed)
    shocks = correlated_shocks(rng, n, [growth_sd, margin_sd, wacc_sd, g_sd])

    growth = np.clip(a.growth() + shocks[:, [0]], -0.5, 2.0)
    margins = np.clip(a.margins() + shocks[:, [1]], -0.5, 0.9)
    terminal_g = np.clip(clamp_g(a.terminal_g) + shocks[:, 3], G_MIN, G_MAX)
    if a.terminal_roic is not None:  # a manual RONIC must stay above g
        terminal_g = np.minimum(terminal_g, a.terminal_roic - 1e-4)
    waccs = np.maximum(wacc + shocks[:, 2], terminal_g + MIN_SPREAD)

    values = run_core(base_revenue, a, bridge, growth.reshape(n, YEARS),
                      margins, waccs, terminal_g)["per_share"]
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
