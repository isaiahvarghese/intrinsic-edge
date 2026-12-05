"""Live data (SEC EDGAR + yfinance) with a bundled fallback for NVDA, AAPL, MSFT."""
from __future__ import annotations

import json
import logging
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from engine.dcf import compute_wacc

from . import finnhub, sec, yahoo
from .normalize import (baseline_assumptions, historical_averages, invested_capital,
                        presets)

log = logging.getLogger("intrinsicedge")
DATA = Path(__file__).resolve().parent.parent / "data"
TICKER_RE = re.compile(r"^[A-Z]{1,5}([.-][A-Z])?$")
LIVE_TIMEOUT = float(os.getenv("LIVE_TIMEOUT", "30"))
TTL = 15 * 60
_cache: dict[str, tuple[float, dict]] = {}
_pool = ThreadPoolExecutor(max_workers=4)


class DataUnavailable(Exception):
    pass


def _fetch_live(ticker: str) -> dict:
    if finnhub.api_key():
        market, quotes = finnhub.fetch_market(ticker), "Finnhub"
    else:
        market, quotes = yahoo.fetch_market(ticker), "yfinance"
    warnings: list[str] = []
    try:
        statements, source = sec.fetch_company_facts(ticker), f"SEC EDGAR + {quotes}"
    except Exception as exc:  # any SEC failure falls through to yfinance
        warnings.append(f"SEC EDGAR unavailable ({exc}); statements are from yfinance.")
        try:
            statements = yahoo.fetch_statements(ticker)
        except Exception as fallback:  # report both reasons, not just the last
            raise RuntimeError(f"SEC EDGAR: {exc}; yfinance: {fallback}") from exc
        source = quotes if quotes == "yfinance" else f"yfinance statements + {quotes} prices"

    raw = {**statements, **{k: v for k, v in market.items() if k != "name"},
           "ticker": ticker, "name": market["name"], "source": source}
    current, diluted = market.get("shares_outstanding"), raw.get("diluted_shares")
    if not diluted:
        raw["diluted_shares"] = current
        warnings.append("Diluted share count missing; using current shares outstanding.")
    elif current and not 0.67 < current / diluted < 1.5:
        raw["diluted_shares"] = current
        warnings.append("Share count changed sharply since the last filing (split?); using current.")
    if market.get("beta_is_default"):
        warnings.append("No beta available; assumed 1.0.")
    if market.get("risk_free_is_default"):
        warnings.append("10Y yield unavailable; assumed 4.5%.")
    for key in ("da", "capex", "sbc", "current_assets"):
        if all(h.get(key) is None for h in raw["history"]):
            warnings.append(f"No '{key}' data found; treated as zero.")
    if not raw.get("total_debt"):
        warnings.append("No debt found in the filings data; check the balance sheet.")
    if not raw.get("diluted_shares"):
        raise ValueError("no share count")
    raw["notes"] = warnings
    return raw


def _load_fallback(ticker: str) -> dict | None:
    path = DATA / f"{ticker}.json"
    if not path.exists():
        return None
    return {**json.loads(path.read_text()), "source": "bundled snapshot"}


def _enrich(raw: dict) -> dict:
    avg = historical_averages(raw["history"])
    base = baseline_assumptions(avg)
    market_cap = raw["price"] * raw["diluted_shares"]
    wacc = compute_wacc(market_cap, raw["total_debt"], raw["beta"], raw["risk_free_rate"],
                        raw.get("interest_expense"), base["tax_rate"])
    return {**raw, "market_cap": market_cap,
            "base_revenue": sorted(raw["history"], key=lambda h: h["period_end"])[-1]["revenue"],
            "averages": avg, "baseline": base, "wacc": wacc,
            "invested_capital": invested_capital(raw["history"]),
            "presets": presets(base, wacc["wacc"])}


def get_financials(ticker: str) -> dict:
    ticker = ticker.strip().upper()
    if not TICKER_RE.match(ticker):
        raise ValueError("invalid ticker symbol")
    hit = _cache.get(ticker)
    if hit and time.time() - hit[0] < TTL:
        return hit[1]

    error = "offline mode"
    if os.getenv("INTRINSIC_OFFLINE") != "1":
        try:
            data = _enrich(_pool.submit(_fetch_live, ticker).result(timeout=LIVE_TIMEOUT))
            _cache[ticker] = (time.time(), data)
            return data
        except Exception as exc:
            error = str(exc) or type(exc).__name__
            log.warning("live fetch failed for %s: %s", ticker, error)

    raw = _load_fallback(ticker)
    if raw is None:
        raise DataUnavailable(f"Could not load {ticker}: {error}")
    raw["notes"] = [f"Live data unavailable ({error}). Showing a saved snapshot ({raw['as_of']}).",
                    *raw.get("notes", [])]
    data = _enrich(raw)
    # Cache briefly so an outage doesn't cost a timeout on every slider move.
    _cache[ticker] = (time.time() - TTL + 60, data)
    return data
