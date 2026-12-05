"""SEC EDGAR XBRL company facts -> annual statements (USD millions)."""
from __future__ import annotations

import os
from datetime import date

import httpx

# SEC requires a User-Agent that identifies you with a contact address.
USER_AGENT = os.getenv("SEC_USER_AGENT", "")

FLOW = {
    "revenue": ["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "SalesRevenueNet"],
    "ebit": ["OperatingIncomeLoss"],
    "pretax_income": [
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments"],
    "tax_expense": ["IncomeTaxExpenseBenefit"],
    "da": ["DepreciationDepletionAndAmortization", "DepreciationAmortizationAndAccretionNet",
           "DepreciationAmortizationAndOther", "Depreciation"],
    "capex": ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"],
    "sbc": ["ShareBasedCompensation"],
    "interest_expense": ["InterestExpense", "InterestExpenseNonoperating"],
    "diluted_shares": ["WeightedAverageNumberOfDilutedSharesOutstanding"],
}
INSTANT = {
    "current_assets": ["AssetsCurrent"],
    "current_liabilities": ["LiabilitiesCurrent"],
    "cash": ["CashAndCashEquivalentsAtCarryingValue"],
    "short_term_investments": ["ShortTermInvestments", "MarketableSecuritiesCurrent",
                               "AvailableForSaleSecuritiesDebtSecuritiesCurrent"],
    "long_term_investments": ["MarketableSecuritiesNoncurrent",
                              "AvailableForSaleSecuritiesDebtSecuritiesNoncurrent"],
    "debt_current": ["DebtCurrent"],
    "commercial_paper": ["CommercialPaper"],
    "short_borrowings": ["ShortTermBorrowings"],
    "ltd_current": ["LongTermDebtCurrent"],
    "ltd_noncurrent": ["LongTermDebtNoncurrent"],
    "net_ppe": ["PropertyPlantAndEquipmentNet",
                "PropertyPlantAndEquipmentAndFinanceLeaseRightOfUseAssetAfterAccumulatedDepreciationAndAmortization"],
    "goodwill": ["Goodwill"],
    "intangibles": ["IntangibleAssetsNetExcludingGoodwill", "FiniteLivedIntangibleAssetsNet"],
    "preferred_stock": ["PreferredStockValue"],
    "minority_interest": ["MinorityInterest"],
}


def _series(gaap: dict, tags: list[str], annual_flow: bool) -> dict[str, float]:
    """{period_end: value}. Earlier tags win; within a tag the latest filing wins."""
    out: dict[str, float] = {}
    for tag in tags:
        found: dict[str, tuple[str, float]] = {}
        for unit, facts in gaap.get(tag, {}).get("units", {}).items():
            if unit not in ("USD", "shares"):
                continue
            for f in facts:
                if f.get("form") not in ("10-K", "10-K/A"):
                    continue
                if annual_flow:
                    if "start" not in f:
                        continue
                    days = (date.fromisoformat(f["end"]) - date.fromisoformat(f["start"])).days
                    if not 340 <= days <= 385:
                        continue
                if f["end"] not in found or f["filed"] > found[f["end"]][0]:
                    found[f["end"]] = (f["filed"], f["val"] / 1e6)
        for end, (_, val) in found.items():
            out.setdefault(end, val)
    return out


def parse_company_facts(payload: dict, years: int = 5) -> dict:
    gaap = payload.get("facts", {}).get("us-gaap", {})
    flow = {k: _series(gaap, v, True) for k, v in FLOW.items()}
    inst = {k: _series(gaap, v, False) for k, v in INSTANT.items()}
    ends = sorted(set(flow["revenue"]) & set(flow["ebit"]))[-years:]
    if len(ends) < 2:
        raise ValueError("fewer than two years of revenue and operating income in SEC data")

    history = []
    for end in ends:
        row = {"period_end": end, **{k: s.get(end) for k, s in flow.items()},
               **{k: s.get(end) for k, s in inst.items()}}
        parts = [row[k] for k in ("commercial_paper", "short_borrowings", "ltd_current")]
        row["short_term_debt"] = (row["debt_current"] if row["debt_current"] is not None
                                  else sum(p or 0 for p in parts))
        history.append(row)

    last = history[-1]
    return {
        "name": payload.get("entityName"),
        "history": history,
        "cash_and_securities": sum(last[k] or 0 for k in
                                   ("cash", "short_term_investments", "long_term_investments")),
        "total_debt": last["short_term_debt"] + (last["ltd_noncurrent"] or 0),
        "preferred_stock": last["preferred_stock"] or 0,
        "minority_interest": last["minority_interest"] or 0,
        "interest_expense": last["interest_expense"],
        "diluted_shares": last["diluted_shares"],
    }


def fetch_company_facts(ticker: str, timeout: float = 8.0) -> dict:
    if not USER_AGENT:
        raise RuntimeError("set SEC_USER_AGENT='YourApp you@example.com' to use SEC EDGAR")
    with httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=timeout) as client:
        tickers = client.get("https://www.sec.gov/files/company_tickers.json")
        tickers.raise_for_status()
        wanted = ticker.replace(".", "-")
        cik = next((row["cik_str"] for row in tickers.json().values()
                    if row["ticker"] == wanted), None)
        if cik is None:
            raise ValueError(f"{ticker} not found in SEC ticker list")
        facts = client.get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json")
        facts.raise_for_status()
        return parse_company_facts(facts.json())
