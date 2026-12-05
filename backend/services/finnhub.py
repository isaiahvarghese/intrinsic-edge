"""Market data from Finnhub (needs a key) and the 10Y yield from FRED (no key).

Yahoo Finance rejects requests from many cloud servers, so hosted deployments
should set FINNHUB_API_KEY.
"""
from __future__ import annotations

import os
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx

BASE = "https://finnhub.io/api/v1"
FRED_10Y = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DGS10"


def api_key() -> str:
    return os.getenv("FINNHUB_API_KEY", "").strip()


def _get(client: httpx.Client, path: str, **params) -> dict:
    # The key travels in a header so it never appears in URLs, errors or logs.
    res = client.get(f"{BASE}{path}", params=params, headers={"X-Finnhub-Token": api_key()})
    if res.status_code != 200:
        raise RuntimeError(f"Finnhub returned HTTP {res.status_code} for {path}")
    return res.json()


def fetch_risk_free(client: httpx.Client) -> float | None:
    try:
        res = client.get(FRED_10Y)
        res.raise_for_status()
        for line in reversed(res.text.strip().splitlines()[1:]):
            value = line.split(",")[-1].strip()
            if value not in ("", "."):  # "." marks a holiday
                return float(value) / 100
    except (httpx.HTTPError, ValueError):
        pass
    return None


def fetch_market(ticker: str, client: httpx.Client | None = None) -> dict:
    own = client is None
    client = client or httpx.Client(timeout=8.0, follow_redirects=True)
    try:
        symbol = ticker.replace("-", ".")
        quote = _get(client, "/quote", symbol=symbol)
        if not quote.get("c"):  # unknown symbols come back as zeros
            raise ValueError(f"Finnhub has no price for {ticker}")
        profile = _get(client, "/stock/profile2", symbol=symbol)
        if profile.get("currency") not in (None, "USD"):
            raise ValueError("only companies reporting in USD are supported")
        beta = _get(client, "/stock/metric", symbol=symbol, metric="all").get("metric", {}).get("beta")
        risk_free = fetch_risk_free(client)
    finally:
        if own:
            client.close()

    new_york = ZoneInfo("America/New_York")
    traded = datetime.fromtimestamp(quote["t"], new_york) if quote.get("t") else datetime.now(new_york)
    return {
        "name": profile.get("name") or ticker,
        "price": float(quote["c"]),
        "beta": float(beta) if beta is not None else 1.0,
        "beta_is_default": beta is None,
        "risk_free_rate": risk_free if risk_free is not None else 0.045,
        "risk_free_is_default": risk_free is None,
        "shares_outstanding": profile.get("shareOutstanding"),  # already in millions
        "as_of": traded.date().isoformat(),
    }
