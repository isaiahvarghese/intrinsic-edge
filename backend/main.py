"""IntrinsicEdge API."""
from __future__ import annotations


from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from engine.dcf import Assumptions, Bridge, sensitivity_grid, value_company
from engine.monte_carlo import simulate
from engine.reverse_dcf import implied_growth, implied_wacc
from services.ingestion import DataUnavailable, get_financials

app = FastAPI(title="IntrinsicEdge", version="1.0.0")


class Overrides(BaseModel):
    """Anything left as null uses the historical baseline."""
    growth_y1: float | None = Field(None, ge=-0.5, le=1.5)
    growth_y5: float | None = Field(None, ge=-0.5, le=1.0)
    margin_y1: float | None = Field(None, ge=-0.5, le=0.9)
    margin_y5: float | None = Field(None, ge=-0.5, le=0.9)
    tax_rate: float | None = Field(None, ge=0, le=0.6)
    tax_rate_y5: float | None = Field(None, ge=0, le=0.6)
    da_pct: float | None = Field(None, ge=0, le=0.6)
    capex_pct: float | None = Field(None, ge=0, le=0.8)
    nwc_pct: float | None = Field(None, ge=-1, le=1)
    sbc_pct: float | None = Field(None, ge=0, le=0.6)
    terminal_g: float | None = Field(None, ge=0.01, le=0.04)
    wacc: float | None = Field(None, ge=0.03, le=0.4)
    terminal_roic: float | None = Field(None, ge=0.05, le=1.0)  # RONIC; null: derived
    sbc_as_cash: bool = False
    mid_year: bool = True


class ValuationRequest(BaseModel):
    ticker: str
    overrides: Overrides = Overrides()


def _inputs(req: ValuationRequest):
    data = get_financials(req.ticker)
    o = req.overrides.model_dump(exclude_none=True)
    wacc = o.pop("wacc", data["wacc"]["wacc"])
    base = dict(data["baseline"])
    # If only Year 1 growth moves, keep the baseline fade ratio for Year 5.
    if "growth_y1" in o and "growth_y5" not in o:
        base["growth_y5"] = min(max(o["growth_y1"] * 0.4, 0.025), 0.15)
    if "tax_rate" in o and "tax_rate_y5" not in o:
        base["tax_rate_y5"] = None  # re-tier from the overridden Year 1 rate
    a = Assumptions(**{**base, **o}, invested_capital=data["invested_capital"])
    bridge = Bridge(cash=data["cash_and_securities"], debt=data["total_debt"],
                    preferred=data["preferred_stock"], minority=data["minority_interest"],
                    shares=data["diluted_shares"])
    return data, a, bridge, wacc


@app.exception_handler(DataUnavailable)
def _unavailable(_: Request, exc: DataUnavailable):
    return JSONResponse(status_code=503, content={"detail": str(exc)})


@app.exception_handler(ValueError)
def _bad_value(_: Request, exc: ValueError):
    return JSONResponse(status_code=422, content={"detail": str(exc)})


@app.get("/api/v1/health")
def health():
    return {"status": "ok"}


@app.get("/api/v1/financials/{ticker}")
def financials(ticker: str):
    return get_financials(ticker)


def _summary(price: float, value: float, rev: dict, prob: float, average_growth: float) -> str:
    upside = value / price - 1
    market = (f"Today's price needs about {rev['average_growth']:.1%} yearly revenue growth "
              f"for 5 years (you assume {average_growth:.1%})."
              if rev["solved"] else "No realistic growth rate explains today's price.")
    direction = "upside" if upside >= 0 else "downside"
    return (f"{market} Your assumptions suggest {abs(upside):.0%} {direction}, and "
            f"{prob:.0%} of simulated scenarios come out above the current price.")


@app.post("/api/v1/valuation")
def valuation(req: ValuationRequest):
    data, a, bridge, wacc = _inputs(req)
    price, revenue = data["price"], data["base_revenue"]
    dcf = value_company(revenue, a, bridge, wacc)
    mc = simulate(revenue, a, bridge, wacc, price)
    rev_g = implied_growth(price, revenue, a, bridge, wacc)
    value = dcf["value_per_share"]
    return {
        "price": price,
        "upside": value / price - 1,
        "dcf": dcf,
        "monte_carlo": mc,
        "sensitivity": sensitivity_grid(revenue, a, bridge, wacc),
        "reverse": {"growth": rev_g, "wacc": implied_wacc(price, revenue, a, bridge)},
        "assumptions": {**a.__dict__, "wacc": wacc},
        "summary": _summary(price, value, rev_g, mc["probability_undervalued"],
                            float(a.growth().mean())),
    }


@app.post("/api/v1/reverse-dcf/growth")
def reverse_growth(req: ValuationRequest):
    data, a, bridge, wacc = _inputs(req)
    return implied_growth(data["price"], data["base_revenue"], a, bridge, wacc)


@app.post("/api/v1/reverse-dcf/wacc")
def reverse_wacc(req: ValuationRequest):
    data, a, bridge, _ = _inputs(req)
    return implied_wacc(data["price"], data["base_revenue"], a, bridge)


@app.post("/api/v1/monte-carlo")
def monte_carlo(req: ValuationRequest):
    data, a, bridge, wacc = _inputs(req)
    return simulate(data["base_revenue"], a, bridge, wacc, data["price"])
