"""Ten-plus years of US company accounts from the SEC's public XBRL API."""

from __future__ import annotations

import time

import pandas as pd

from .http import SourceError, web_get
from .store import RawStore

_TAGS: dict[str, tuple[str, ...]] = {
    "revenue": ("RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "SalesRevenueNet",
                "RevenueFromContractWithCustomerIncludingAssessedTax", "RevenuesNetOfInterestExpense",
                "SalesRevenueGoodsNet"),
    "net_income": ("NetIncomeLoss", "ProfitLoss"),
    "operating_income": ("OperatingIncomeLoss",),
    "eps": ("EarningsPerShareDiluted",),
    "cfo": ("NetCashProvidedByUsedInOperatingActivities",
            "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"),
    "capex": ("PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"),
    "dividends": ("PaymentsOfDividendsCommonStock", "PaymentsOfDividends"),
}


def parse_facts(facts: dict) -> dict[str, dict[str, float]]:
    """Full-year values keyed by fiscal-year end; the newest filing wins."""
    gaap = facts.get("facts", {}).get("us-gaap", {})
    out: dict[str, dict[str, float]] = {}
    for name, tags in _TAGS.items():
        merged: dict[str, float] = {}
        for tag in reversed(tags):                       # preferred tags overwrite fallbacks
            found: dict[str, tuple[str, float]] = {}
            for unit, rows in gaap.get(tag, {}).get("units", {}).items():
                if not unit.startswith("USD"):
                    continue
                for r in rows:
                    if not r.get("start") or not str(r.get("form", "")).startswith(("10-K", "20-F", "40-F")):
                        continue
                    days = (pd.Timestamp(r["end"]) - pd.Timestamp(r["start"])).days
                    if 345 <= days <= 380 and r.get("filed", "") >= found.get(r["end"], ("", 0))[0]:
                        found[r["end"]] = (r.get("filed", ""), float(r["val"]))
            merged.update({end: v for end, (_, v) in found.items()})
        out[name] = merged
    return out


def long_accounts(cik: str, store: RawStore, max_age_days: int = 30) -> pd.DataFrame:
    """Annual accounts in USD, indexed by fiscal-year end (oldest first)."""
    if not cik:
        raise SourceError("No SEC filings for this company")
    key = f"sec:{cik}"
    hit = store.get(key)
    if hit and time.time() - hit[1] < max_age_days * 86400:
        data = hit[0]
    else:
        try:
            resp = web_get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json",
                           timeout=40, accept="application/json")
            data = parse_facts(resp.json())
            store.put(key, data)
        except (SourceError, ValueError):
            if not hit:
                raise
            data = hit[0]
    df = pd.DataFrame(data)
    df.index = pd.to_datetime(df.index)
    df = df.sort_index()
    if {"cfo", "capex"} <= set(df.columns):
        df["fcf"] = df["cfo"] - df["capex"].fillna(0.0)
    df = df[df.index >= pd.Timestamp.now() - pd.Timedelta(days=366 * 16)]
    return df.dropna(how="all")
