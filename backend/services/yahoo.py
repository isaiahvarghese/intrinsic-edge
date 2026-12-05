"""yfinance: market data, plus statements when SEC EDGAR is unavailable."""
from __future__ import annotations

import math
from datetime import date


def _get(frame, column, *labels) -> float | None:
    for label in labels:
        if frame is not None and label in frame.index and column in frame.columns:
            value = frame.at[label, column]
            if value is not None and not (isinstance(value, float) and math.isnan(value)):
                return float(value) / 1e6
    return None


def fetch_market(ticker: str) -> dict:
    import yfinance as yf

    stock = yf.Ticker(ticker.replace(".", "-"))
    info = stock.info or {}
    price = info.get("currentPrice") or info.get("regularMarketPrice")
    if not price:
        raise ValueError(f"no live price for {ticker}")
    if info.get("financialCurrency") not in (None, info.get("currency")):
        raise ValueError("statements and share price are in different currencies")
    tnx = yf.Ticker("^TNX").history(period="5d")["Close"].dropna()
    shares = info.get("sharesOutstanding")
    return {
        "name": info.get("longName") or ticker,
        "price": float(price),
        "beta": float(info.get("beta") or 1.0),
        "beta_is_default": not info.get("beta"),
        "risk_free_rate": float(tnx.iloc[-1]) / 100 if len(tnx) else 0.045,
        "risk_free_is_default": not len(tnx),
        "shares_outstanding": shares / 1e6 if shares else None,
        "as_of": date.today().isoformat(),
    }


def fetch_statements(ticker: str, years: int = 5) -> dict:
    import yfinance as yf

    stock = yf.Ticker(ticker.replace(".", "-"))
    inc, bs, cf = stock.income_stmt, stock.balance_sheet, stock.cashflow
    if inc is None or inc.empty:
        raise ValueError(f"no statements for {ticker}")

    history = []
    for col in sorted(inc.columns)[-years:]:
        capex = _get(cf, col, "Capital Expenditure")
        row = {
            "period_end": col.date().isoformat(),
            "revenue": _get(inc, col, "Total Revenue"),
            "ebit": _get(inc, col, "Operating Income"),
            "pretax_income": _get(inc, col, "Pretax Income"),
            "tax_expense": _get(inc, col, "Tax Provision"),
            "interest_expense": _get(inc, col, "Interest Expense"),
            "diluted_shares": _get(inc, col, "Diluted Average Shares"),
            "da": _get(cf, col, "Depreciation And Amortization", "Depreciation Amortization Depletion"),
            "capex": abs(capex) if capex is not None else None,
            "sbc": _get(cf, col, "Stock Based Compensation"),
            "current_assets": _get(bs, col, "Current Assets"),
            "current_liabilities": _get(bs, col, "Current Liabilities"),
            "cash": _get(bs, col, "Cash And Cash Equivalents"),
            "short_term_investments": _get(bs, col, "Other Short Term Investments"),
            "long_term_investments": _get(bs, col, "Available For Sale Securities"),
            "short_term_debt": _get(bs, col, "Current Debt And Capital Lease Obligation", "Current Debt"),
            "total_debt": _get(bs, col, "Total Debt"),
            "net_ppe": _get(bs, col, "Net PPE"),
            "goodwill": _get(bs, col, "Goodwill"),
            "intangibles": _get(bs, col, "Other Intangible Assets"),
            "preferred_stock": _get(bs, col, "Preferred Stock"),
            "minority_interest": _get(bs, col, "Minority Interest"),
        }
        if row["revenue"] and row["ebit"] is not None:
            history.append(row)
    if len(history) < 2:
        raise ValueError("fewer than two usable years from yfinance")

    last = history[-1]
    return {
        "history": history,
        "cash_and_securities": sum(last[k] or 0 for k in
                                   ("cash", "short_term_investments", "long_term_investments")),
        "total_debt": last["total_debt"] or 0,
        "preferred_stock": last["preferred_stock"] or 0,
        "minority_interest": last["minority_interest"] or 0,
        "interest_expense": last["interest_expense"],
        "diluted_shares": last["diluted_shares"],
    }
