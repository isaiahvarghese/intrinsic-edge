"""Exercises the live adapters against a fake yfinance (no network)."""
import sys
import types

import pandas as pd

from services import ingestion, sec


def _fake_yfinance():
    cols = [pd.Timestamp("2025-12-31"), pd.Timestamp("2024-12-31")]
    frame = lambda rows: pd.DataFrame(
        {c: [v[i] * 1e6 for v in rows.values()] for i, c in enumerate(cols)}, index=list(rows))

    class Ticker:
        def __init__(self, symbol):
            self.info = {"regularMarketPrice": 50.0, "beta": 1.1, "longName": "Fake Co",
                         "currency": "USD", "financialCurrency": "USD", "sharesOutstanding": 50e6}
            self.income_stmt = frame({"Total Revenue": (1100, 1000), "Operating Income": (220, 190),
                                      "Pretax Income": (210, 180), "Tax Provision": (50, 45),
                                      "Diluted Average Shares": (51, 52)})
            self.balance_sheet = frame({"Current Assets": (500, 450), "Current Liabilities": (300, 280),
                                        "Cash And Cash Equivalents": (150, 120), "Total Debt": (400, 420),
                                        "Net PPE": (300, 280), "Goodwill": (60, 60)})
            self.cashflow = frame({"Depreciation And Amortization": (44, 40),
                                   "Capital Expenditure": (-55, -50)})

        def history(self, period):
            return pd.DataFrame({"Close": [4.2]})

    return types.SimpleNamespace(Ticker=Ticker)


def test_yfinance_fallback_when_sec_fails(monkeypatch):
    monkeypatch.setitem(sys.modules, "yfinance", _fake_yfinance())
    monkeypatch.delenv("INTRINSIC_OFFLINE", raising=False)
    monkeypatch.delenv("FINNHUB_API_KEY", raising=False)
    monkeypatch.setattr(sec, "USER_AGENT", "")
    ingestion._cache.clear()
    d = ingestion.get_financials("FAKE")
    assert d["source"] == "yfinance"
    assert d["base_revenue"] == 1100 and d["total_debt"] == 400
    assert d["risk_free_rate"] == 0.042
    assert round(d["averages"]["capex_pct"], 3) == 0.05
    # NWC (500-150) - 300 = 50, plus PP&E 300 and goodwill 60
    assert d["invested_capital"] == 410
    ingestion._cache.clear()
