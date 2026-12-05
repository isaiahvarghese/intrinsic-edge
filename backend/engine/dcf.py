"""Driver-based FCFF DCF.

One vectorised core (`run_core`) serves the single valuation, the sensitivity
grid, the reverse-DCF solver and the Monte Carlo, so they cannot drift apart.
Rates are decimals (0.09 == 9%). Money and share counts are in millions.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

YEARS = 5
G_MIN, G_MAX = 0.01, 0.04
STATUTORY_TAX = 0.21
STRUCTURAL_TAX_FLOOR = 0.155
RONIC_CAP_MULTIPLE = 2.0
RONIC_FALLBACK_MULTIPLE = 1.25


def target_tax_rate(effective: float) -> float:
    """Year 5 tax rate, tiered on the historical effective rate.

    Below 0% or above 25%: outlier, normalise to 21%. From 0% to under 15%:
    rise to 15.5%. From 15% to 25%: hold the company's own rate.
    """
    if effective < 0 or effective > 0.25:
        return STATUTORY_TAX
    if effective < 0.15:
        return STRUCTURAL_TAX_FLOOR
    return effective
MIN_SPREAD = 0.005  # WACC must exceed terminal g by at least this much


@dataclass(frozen=True)
class Assumptions:
    growth_y1: float
    growth_y5: float
    margin_y1: float
    margin_y5: float
    tax_rate: float              # Year 1; fades linearly to tax_rate_y5
    da_pct: float
    capex_pct: float
    nwc_pct: float               # change in NWC as a share of change in revenue
    sbc_pct: float = 0.0
    terminal_g: float = 0.025
    # Off by default: GAAP operating margin already includes SBC expense, so
    # turning this on deducts it a second time (a deliberate stress test).
    sbc_as_cash: bool = False
    mid_year: bool = True
    tax_rate_y5: float | None = None  # None: tiered from tax_rate
    # "value_driver": NOPAT(6) x (1 - g/RONIC) / (WACC - g).
    # "carry_forward": FCFF(6) = FCFF(5) x (1+g), kept for the spreadsheet benchmark.
    terminal_method: str = "value_driver"
    terminal_roic: float | None = None  # RONIC override; None derives it
    invested_capital: float | None = None  # latest balance sheet, $M
    growth_path: tuple[float, ...] | None = None  # overrides the linear fade
    margin_path: tuple[float, ...] | None = None
    round_dp: int | None = None  # round each line item, as a spreadsheet model would

    def growth(self) -> np.ndarray:
        return _path(self.growth_path, self.growth_y1, self.growth_y5)

    def margins(self) -> np.ndarray:
        return _path(self.margin_path, self.margin_y1, self.margin_y5)

    def tax_rates(self) -> np.ndarray:
        end = target_tax_rate(self.tax_rate) if self.tax_rate_y5 is None else self.tax_rate_y5
        return np.linspace(self.tax_rate, end, YEARS)


@dataclass(frozen=True)
class Bridge:
    cash: float
    debt: float
    preferred: float = 0.0
    minority: float = 0.0
    shares: float = 1.0

    @property
    def net_claims(self) -> float:
        """Amount to add to EV to get equity value."""
        return self.cash - self.debt - self.preferred - self.minority


def _path(explicit, start: float, end: float) -> np.ndarray:
    if explicit is None:
        return np.linspace(start, end, YEARS)
    if len(explicit) != YEARS:
        raise ValueError(f"explicit paths need {YEARS} values")
    return np.asarray(explicit, dtype=float)


def clamp_g(g: float) -> float:
    return float(min(max(g, G_MIN), G_MAX))


def compute_wacc(equity: float, debt: float, beta: float, risk_free: float,
                 interest_expense: float | None, tax_rate: float,
                 erp: float = 0.045) -> dict:
    """Market-weighted WACC with CAPM cost of equity."""
    if equity <= 0:
        raise ValueError("market capitalisation must be positive")
    cost_equity = risk_free + beta * erp
    if debt > 0 and interest_expense:
        # Guard against stale or partial filings producing nonsense rates.
        cost_debt = float(np.clip(abs(interest_expense) / debt, 0.02, 0.12))
        kd_source = "interest expense / total debt"
    else:
        cost_debt, kd_source = risk_free + 0.015, "risk-free + 1.5% (no interest data)"
    value = equity + debt
    we, wd = equity / value, debt / value
    return {
        "wacc": we * cost_equity + wd * cost_debt * (1 - tax_rate),
        "cost_of_equity": cost_equity, "cost_of_debt": cost_debt,
        "weight_equity": we, "weight_debt": wd,
        "equity_risk_premium": erp, "cost_of_debt_source": kd_source,
    }


def run_core(base_revenue: float, a: Assumptions, bridge: Bridge,
             growth: np.ndarray, margins: np.ndarray,
             wacc: np.ndarray, terminal_g: np.ndarray) -> dict:
    """Value N scenarios at once. growth/margins: (N, 5); wacc/terminal_g: (N,)."""
    if a.round_dp is None:
        r = lambda x: x
    else:  # round half up, like a spreadsheet
        r = lambda x: np.round(x + 1e-9, a.round_dp)

    revenue = base_revenue * np.cumprod(1 + growth, axis=1)
    if a.round_dp is not None:  # each year compounds from the rounded prior year
        level = np.full(len(growth), base_revenue, dtype=float)
        for t in range(YEARS):  # loops over years, never over scenarios
            level = r(level * (1 + growth[:, t]))
            revenue[:, t] = level
    prior = np.concatenate([np.full((len(revenue), 1), base_revenue), revenue[:, :-1]], axis=1)

    ebit = r(revenue * margins)
    nopat = r(np.where(ebit > 0, ebit * (1 - a.tax_rates()), ebit))  # no tax credit on losses
    da = r(revenue * a.da_pct)
    capex = r(revenue * a.capex_pct)
    dnwc = r((revenue - prior) * a.nwc_pct)
    sbc = r(revenue * a.sbc_pct) if a.sbc_as_cash else np.zeros_like(revenue)
    fcff = r(nopat + da - capex - dnwc - sbc)

    # Mid-year: 0.5, 1.5, 2.5, 3.5, 4.5
    period = np.arange(1, YEARS + 1) - (0.5 if a.mid_year else 0.0)
    pv_fcff = r(fcff / (1 + wacc[:, None]) ** period)

    # Invested capital rolled forward by net reinvestment over Years 1-5.
    if a.invested_capital is not None and a.invested_capital > 0:
        capital_5 = a.invested_capital + (capex - da + dnwc).sum(axis=1)
    else:
        capital_5 = np.full_like(wacc, np.nan)
    usable = capital_5 > 0  # False for NaN too
    roic_5 = np.where(usable, nopat[:, -1] / np.where(usable, capital_5, 1.0), np.nan)
    if a.terminal_roic is not None:
        ronic = np.full_like(wacc, a.terminal_roic)
    else:
        ronic = np.where(usable, np.clip(roic_5, wacc, RONIC_CAP_MULTIPLE * wacc),
                         RONIC_FALLBACK_MULTIPLE * wacc)

    nopat_t = nopat[:, -1] * (1 + terminal_g)
    if a.terminal_method == "carry_forward":
        fcff_t = r(fcff[:, -1] * (1 + terminal_g))
        ronic = reinvest_rate = np.full_like(wacc, np.nan)  # not used by this method
    elif a.terminal_method == "value_driver":
        if np.any(ronic <= terminal_g):
            raise ValueError("terminal RONIC must be greater than terminal growth")
        reinvest_rate = terminal_g / ronic
        # SBC toggle (off by default) applies to the terminal year as well.
        sbc_t = revenue[:, -1] * (1 + terminal_g) * a.sbc_pct if a.sbc_as_cash else 0.0
        fcff_t = r(nopat_t * (1 - reinvest_rate) - sbc_t)
    else:
        raise ValueError(f"unknown terminal_method {a.terminal_method!r}")

    spread = wacc - terminal_g
    if np.any(spread <= 0):
        raise ValueError("WACC must be greater than terminal growth")
    tv = r(fcff_t / spread)
    # TV is discounted a full 5 years, also under mid-year discounting.
    pv_tv = r(tv / (1 + wacc) ** YEARS)
    ev = pv_fcff.sum(axis=1) + pv_tv
    equity = ev + bridge.net_claims
    return {
        "revenue": revenue, "ebit": ebit, "nopat": nopat, "da": da, "capex": capex,
        "dnwc": dnwc, "sbc": sbc, "fcff": fcff, "pv_fcff": pv_fcff,
        "terminal_fcff": fcff_t, "terminal_nopat": nopat_t,
        "terminal_roic": ronic, "terminal_reinvestment_rate": reinvest_rate,
        "year5_roic": roic_5, "invested_capital_y5": capital_5,
        "terminal_value": tv, "pv_terminal": pv_tv, "ev": ev, "equity": equity,
        "per_share": equity / bridge.shares,
    }


def _ronic_source(a: Assumptions, roic_5: float, wacc: float) -> str:
    if a.terminal_method != "value_driver":
        return "not used"
    if a.terminal_roic is not None:
        return "set manually"
    if np.isnan(roic_5):
        return "fallback: 1.25 x WACC (no usable invested capital)"
    if roic_5 > RONIC_CAP_MULTIPLE * wacc:
        return "capped at 2 x WACC"
    if roic_5 < wacc:
        return "floored at WACC"
    return "Year 5 ROIC"


def value_company(base_revenue: float, a: Assumptions, bridge: Bridge,
                  wacc: float, enforce_g_cap: bool = True) -> dict:
    """Single deterministic valuation with the full year-by-year table."""
    if base_revenue <= 0 or bridge.shares <= 0:
        raise ValueError("revenue and diluted shares must be positive")
    g = clamp_g(a.terminal_g) if enforce_g_cap else a.terminal_g
    if wacc - g < MIN_SPREAD - 1e-12:
        raise ValueError(f"WACC ({wacc:.2%}) must exceed terminal growth ({g:.2%}) by 0.5%")
    growth, margins = a.growth(), a.margins()
    c = run_core(base_revenue, a, bridge, growth[None], margins[None],
                 np.array([wacc]), np.array([g]))
    keys = ("revenue", "ebit", "nopat", "da", "capex", "dnwc", "sbc", "fcff", "pv_fcff")
    table = [
        {"year": t + 1, "growth": float(growth[t]), "margin": float(margins[t]),
         "tax_rate": float(a.tax_rates()[t]),
         **{k: float(c[k][0, t]) for k in keys}}
        for t in range(YEARS)
    ]
    ebitda_n = float(c["ebit"][0, -1] + c["da"][0, -1])
    tv, ev = float(c["terminal_value"][0]), float(c["ev"][0])
    return {
        "projections": table,
        "wacc": wacc, "terminal_g": g,
        "terminal_fcff": float(c["terminal_fcff"][0]),
        **{k: None if np.isnan(c[k][0]) else float(c[k][0])
           for k in ("terminal_roic", "terminal_reinvestment_rate",
                     "year5_roic", "invested_capital_y5")},
        "ronic_source": _ronic_source(a, float(c["year5_roic"][0]), wacc),
        "terminal_nopat": float(c["terminal_nopat"][0]),
        "terminal_value": tv, "pv_terminal": float(c["pv_terminal"][0]),
        "pv_stage1": float(c["pv_fcff"][0].sum()),
        "terminal_share_of_ev": float(c["pv_terminal"][0]) / ev if ev > 0 else None,
        "enterprise_value": ev,
        "equity_value": float(c["equity"][0]),
        "value_per_share": float(c["per_share"][0]),
        "implied_exit_ev_ebitda": tv / ebitda_n if ebitda_n > 0 else None,
    }


def sensitivity_grid(base_revenue: float, a: Assumptions, bridge: Bridge, wacc: float) -> dict:
    """5x5 WACC x terminal-g grid. Cells with WACC too close to g are None."""
    base_g = clamp_g(a.terminal_g)
    waccs = wacc + np.array([-0.01, -0.005, 0.0, 0.005, 0.01])
    gs = base_g + np.array([-0.005, -0.0025, 0.0, 0.0025, 0.005])
    w, g = (m.ravel() for m in np.meshgrid(waccs, gs, indexing="ij"))
    ok = w - g >= MIN_SPREAD - 1e-12
    values = np.full(25, np.nan)
    n = int(ok.sum())
    if n:
        values[ok] = run_core(base_revenue, a, bridge, np.tile(a.growth(), (n, 1)),
                              np.tile(a.margins(), (n, 1)), w[ok], g[ok])["per_share"]
    return {
        "waccs": waccs.tolist(), "terminal_gs": gs.tolist(),
        "values": [[None if np.isnan(v) else float(v) for v in row]
                   for row in values.reshape(5, 5)],
    }
