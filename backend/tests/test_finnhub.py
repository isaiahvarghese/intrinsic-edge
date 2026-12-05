"""Finnhub + SEC path against fake HTTP responses (no network)."""
import httpx
import pytest

from services import finnhub, ingestion, sec


def _client(price=182.5):
    def handle(request):
        path = request.url.path
        if "fredgraph" in path:
            return httpx.Response(200, text="observation_date,DGS10\n2026-12-03,5.08\n2026-12-04,.\n")
        assert request.headers["X-Finnhub-Token"] == "test-key"
        assert "test-key" not in str(request.url)
        body = {"/api/v1/quote": {"c": price, "t": 1796418000},  # 2026-12-04 16:00 New York
                "/api/v1/stock/profile2": {"name": "Fake Co", "currency": "USD", "shareOutstanding": 50},
                "/api/v1/stock/metric": {"metric": {"beta": 1.2}}}[path]
        return httpx.Response(200, json=body)

    return httpx.Client(transport=httpx.MockTransport(handle))


@pytest.fixture(autouse=True)
def key(monkeypatch):
    monkeypatch.setenv("FINNHUB_API_KEY", "test-key")
    monkeypatch.delenv("INTRINSIC_OFFLINE", raising=False)
    ingestion._cache.clear()
    yield
    ingestion._cache.clear()


def test_market_fields():
    m = finnhub.fetch_market("FAKE", _client())
    assert (m["price"], m["beta"], m["risk_free_rate"]) == (182.5, 1.2, 0.0508)
    assert m["as_of"] == "2026-12-04" and m["shares_outstanding"] == 50


def test_unknown_symbol_is_rejected():
    with pytest.raises(ValueError):
        finnhub.fetch_market("NOPE", _client(price=0))


def test_ingestion_uses_finnhub_with_sec(monkeypatch):
    market = finnhub.fetch_market("FAKE", _client())
    monkeypatch.setattr(finnhub, "fetch_market", lambda t: market)
    year = {"revenue": 1000, "ebit": 200, "pretax_income": 190, "tax_expense": 40}
    monkeypatch.setattr(sec, "fetch_company_facts", lambda t: {
        "history": [{**year, "period_end": "2024-12-31"}, {**year, "period_end": "2025-12-31"}],
        "cash_and_securities": 100, "total_debt": 200, "preferred_stock": 0,
        "minority_interest": 0, "interest_expense": 10, "diluted_shares": 51})
    d = ingestion.get_financials("FAKE")
    assert d["source"] == "SEC EDGAR + Finnhub" and d["price"] == 182.5
