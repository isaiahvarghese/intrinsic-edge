import pytest
from fastapi.testclient import TestClient

import main
from services import ingestion
from services.sec import parse_company_facts


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setenv("INTRINSIC_OFFLINE", "1")
    ingestion._cache.clear()
    return TestClient(main.app)


@pytest.mark.parametrize("ticker", ["NVDA", "AAPL", "MSFT"])
def test_snapshot_valuation(client, ticker):
    r = client.post("/api/v1/valuation", json={"ticker": ticker})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["dcf"]["value_per_share"] > 0
    assert len(body["dcf"]["projections"]) == 5
    assert body["monte_carlo"]["n"] == 10_000


def test_errors(client):
    assert client.get("/api/v1/financials/ZZZZ").status_code == 503
    assert client.get("/api/v1/financials/..%5Cetc").status_code in (404, 422)
    assert client.post("/api/v1/valuation",
                       json={"ticker": "AAPL", "overrides": {"terminal_g": 0.1}}).status_code == 422


def test_sec_parser_picks_annual_latest_filing():
    def fact(end, val, filed, start=None, form="10-K"):
        d = {"end": end, "val": val, "filed": filed, "form": form}
        return {**d, "start": start} if start else d

    flow = [fact("2024-12-31", 100e6, "2025-02-01", "2024-01-01"),
            fact("2025-12-31", 120e6, "2026-02-01", "2025-01-01"),
            fact("2025-12-31", 121e6, "2026-03-01", "2025-01-01", "10-K/A"),
            fact("2025-12-31", 40e6, "2026-02-01", "2025-10-01")]  # a quarter: ignored
    gaap = {"Revenues": {"units": {"USD": flow}},
            "OperatingIncomeLoss": {"units": {"USD": flow}},
            "CommercialPaper": {"units": {"USD": [fact("2025-12-31", 5e6, "2026-02-01")]}},
            "LongTermDebtNoncurrent": {"units": {"USD": [fact("2025-12-31", 20e6, "2026-02-01")]}}}
    out = parse_company_facts({"entityName": "X", "facts": {"us-gaap": gaap}})
    assert [h["revenue"] for h in out["history"]] == [100, 121]
    assert out["total_debt"] == 25
