"""Reverse DCF: what must be true for today's price to be fair? (Brent's method)"""
from __future__ import annotations

from dataclasses import replace
from typing import Callable

from scipy.optimize import brentq

from .dcf import MIN_SPREAD, Assumptions, Bridge, clamp_g, value_company


def _solve(f: Callable[[float], float], lo: float, hi: float) -> float | None:
    """Root of f on [lo, hi], or None when the target is outside that range."""
    f_lo, f_hi = f(lo), f(hi)
    if f_lo * f_hi > 0:
        return None
    return float(brentq(f, lo, hi, xtol=1e-10, maxiter=200))


def implied_growth(price: float, base_revenue: float, a: Assumptions,
                   bridge: Bridge, wacc: float) -> dict:
    """Shift the whole Year 1-5 growth path (keeping its fade) to match `price`."""
    if price <= 0:
        raise ValueError("price must be positive")
    base = a.growth()

    def shifted(s: float) -> Assumptions:
        return replace(a, growth_path=tuple(base + s), round_dp=None)

    def gap(s: float) -> float:
        return value_company(base_revenue, shifted(s), bridge, wacc)["value_per_share"] - price

    # Keep every year's growth above -50%; allow up to +150 points of extra growth.
    shift = _solve(gap, -0.5 - float(base.min()), 1.5)
    if shift is None:
        return {"solved": False, "reason": "No growth path in range reproduces the price "
                "(growth may destroy value at these margins)."}
    path = shifted(shift).growth()
    return {"solved": True, "shift": shift, "growth_path": path.tolist(),
            "average_growth": float(path.mean()),
            "growth_y1": float(path[0]), "growth_y5": float(path[-1])}


def implied_wacc(price: float, base_revenue: float, a: Assumptions, bridge: Bridge) -> dict:
    """Discount rate the market is using, given these operating assumptions."""
    if price <= 0:
        raise ValueError("price must be positive")
    exact = replace(a, round_dp=None)

    def gap(w: float) -> float:
        return value_company(base_revenue, exact, bridge, w)["value_per_share"] - price

    w = _solve(gap, clamp_g(a.terminal_g) + MIN_SPREAD, 0.60)
    if w is None:
        return {"solved": False, "reason": "No discount rate up to 60% reproduces the price."}
    return {"solved": True, "wacc": w}
