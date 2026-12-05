"""Turn raw statements into historical averages and starting assumptions."""
from __future__ import annotations

import numpy as np

from engine.dcf import target_tax_rate


def _mean(values: list[float], default: float) -> float:
    return float(np.mean(values)) if values else default


def _ratio(history: list[dict], key: str, default: float = 0.0) -> float:
    return _mean([h[key] / h["revenue"] for h in history
                  if h.get(key) is not None and h["revenue"]], default)


def _nwc(h: dict) -> float | None:
    """Non-cash NWC: excludes cash, short-term investments and short-term debt."""
    if h.get("current_assets") is None or h.get("current_liabilities") is None:
        return None
    return ((h["current_assets"] - (h.get("cash") or 0) - (h.get("short_term_investments") or 0))
            - (h["current_liabilities"] - (h.get("short_term_debt") or 0)))


def invested_capital(history: list[dict]) -> float | None:
    """Latest operating invested capital: non-cash NWC + net PP&E + goodwill + intangibles."""
    last = max(history, key=lambda x: x["period_end"])
    nwc = _nwc(last)
    if nwc is None or last.get("net_ppe") is None:
        return None
    return nwc + last["net_ppe"] + (last.get("goodwill") or 0) + (last.get("intangibles") or 0)


def historical_averages(history: list[dict]) -> dict:
    h = sorted(history, key=lambda x: x["period_end"])[-5:]
    growth = [b["revenue"] / a["revenue"] - 1 for a, b in zip(h, h[1:]) if a["revenue"]]
    tax = [x["tax_expense"] / x["pretax_income"] for x in h
           if x.get("tax_expense") is not None and (x.get("pretax_income") or 0) > 0]
    d_nwc = d_rev = 0.0
    for a, b in zip(h, h[1:]):
        na, nb = _nwc(a), _nwc(b)
        if na is not None and nb is not None:
            d_nwc += nb - na
            d_rev += b["revenue"] - a["revenue"]
    return {
        "years_used": len(h),
        "revenue_growth": _mean(growth, 0.05),
        "operating_margin": _ratio(h, "ebit"),
        "latest_operating_margin": h[-1]["ebit"] / h[-1]["revenue"],
        "tax_rate": _mean(tax, 0.21),
        "da_pct": _ratio(h, "da"),
        "capex_pct": _ratio(h, "capex"),
        "sbc_pct": _ratio(h, "sbc"),
        # Aggregate ratio: single-year ratios explode when revenue barely moves.
        "nwc_pct": d_nwc / d_rev if abs(d_rev) > 0.01 * h[-1]["revenue"] else 0.0,
    }


def baseline_assumptions(avg: dict) -> dict:
    """Starting point derived from history. These are NOT analyst consensus estimates."""
    clip = lambda x, lo, hi: float(min(max(x, lo), hi))
    g1 = clip(avg["revenue_growth"], -0.05, 0.35)
    latest = avg["latest_operating_margin"]
    return {
        "growth_y1": g1,
        "growth_y5": clip(g1 * 0.4, 0.025, 0.15),
        "margin_y1": clip(latest, -0.3, 0.75),
        "margin_y5": clip((latest + avg["operating_margin"]) / 2, -0.3, 0.75),
        "tax_rate": clip(avg["tax_rate"], 0.0, 0.35),
        # Tier on the unclipped rate so negative outliers normalise to 21%.
        "tax_rate_y5": target_tax_rate(avg["tax_rate"]),
        "da_pct": clip(avg["da_pct"], 0.0, 0.4),
        "capex_pct": clip(avg["capex_pct"], 0.0, 0.5),
        "nwc_pct": clip(avg["nwc_pct"], -0.2, 0.4),
        "sbc_pct": clip(avg["sbc_pct"], 0.0, 0.4),
        "terminal_g": 0.025,
    }


def presets(base: dict, wacc: float) -> dict:
    def make(growth_x: float, margin_add: float, wacc_add: float) -> dict:
        return {"growth_y1": round(base["growth_y1"] * growth_x, 4),
                "margin_y5": round(base["margin_y5"] + margin_add, 4),
                "wacc": round(wacc + wacc_add, 4)}
    return {"conservative": make(0.6, -0.03, 0.01),
            "base": make(1.0, 0.0, 0.0),
            "high_conviction": make(1.3, 0.03, -0.005)}
