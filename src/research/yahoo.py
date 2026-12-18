"""Yahoo Finance provider: bulk quotes, raw company payloads and daily prices."""

from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from typing import Callable, Iterable

import pandas as pd

from .http import QUIET, SourceError, yahoo_json
from .store import FIELDS

log = logging.getLogger("ibex.research.yahoo")

_QUOTE_URL = "https://query1.finance.yahoo.com/v7/finance/quote"
_SPARK_URL = "https://query1.finance.yahoo.com/v8/finance/spark"
_SUMMARY_URL = "https://query2.finance.yahoo.com/v10/finance/quoteSummary/{}"
_SERIES_URL = ("https://query2.finance.yahoo.com/ws/fundamentals-timeseries/v1/"
               "finance/timeseries/{}")

_MODULES = ("assetProfile,summaryDetail,defaultKeyStatistics,financialData,earningsTrend,"
            "calendarEvents,recommendationTrend,quoteType,netSharePurchaseActivity,"
            "earningsHistory,earnings,majorHoldersBreakdown")

# Our column name → Yahoo line item.  Yahoo no longer serves TotalRevenue,
# EBITDA or EPS as line items; those are derived in fundamentals.py.
LINE_ITEMS: dict[str, str] = {
    "revenue": "OperatingRevenue", "cost_of_revenue": "CostOfRevenue",
    "gross_profit": "GrossProfit", "operating_income": "OperatingIncome",
    "operating_income_reported": "TotalOperatingIncomeAsReported", "ebit": "EBIT",
    "ebitda_norm": "NormalizedEBITDA", "da": "ReconciledDepreciation",
    "net_income": "NetIncomeCommonStockholders", "net_income_all": "NetIncome",
    "net_income_norm": "NormalizedIncome", "interest_expense": "InterestExpense",
    "net_interest_income": "NetInterestIncome", "pretax": "PretaxIncome",
    "tax": "TaxProvision", "tax_rate": "TaxRateForCalcs", "rnd": "ResearchAndDevelopment",
    "amort_acquired": "AmortizationOfIntangiblesIncomeStatement",
    "assets": "TotalAssets", "current_assets": "CurrentAssets",
    "current_liabilities": "CurrentLiabilities",
    "liabilities": "TotalLiabilitiesNetMinorityInterest",
    "equity": "CommonStockEquity", "equity_all": "StockholdersEquity",
    "minority": "MinorityInterest", "preferred": "PreferredStock", "debt": "TotalDebt",
    "cash": "CashCashEquivalentsAndShortTermInvestments", "cash_only": "CashAndCashEquivalents",
    "retained": "RetainedEarnings", "invested_capital": "InvestedCapital",
    "tangible_book": "TangibleBookValue", "shares": "OrdinarySharesNumber",
    "cfo": "OperatingCashFlow", "capex": "CapitalExpenditure", "fcf": "FreeCashFlow",
    "sbc": "StockBasedCompensation", "dividends": "CashDividendsPaid",
    "buybacks": "RepurchaseOfCapitalStock",
    "gain_ppe": "GainOnSaleOfPPE",
    # Needed to put Spanish and US accounts on the same footing (fundamentals._same_footing).
    "leases": "CapitalLeaseObligations", "lease_now": "CurrentCapitalLeaseObligation",
    "interest_cff": "InterestPaidCFF", "hybrids": "OtherEquityInterest",
}
_BY_YAHOO = {v: k for k, v in LINE_ITEMS.items()}


# ── quotes ───────────────────────────────────────────────────────────────
def fetch_quotes(tickers: Iterable[str], chunk: int = 150) -> dict[str, dict]:
    """Quotes for any number of symbols, ~150 per request.

    While Yahoo asks to slow down, prices come from its chart service, which has fewer
    fields (they are marked ``partial`` and complete the quotes already known).
    """
    symbols = list(dict.fromkeys(tickers))
    if QUIET.on:
        return _prices_only(symbols[:240])
    out: dict[str, dict] = {}
    errors: list[str] = []
    for i in range(0, len(symbols), chunk):
        try:
            data = yahoo_json(_QUOTE_URL, {"symbols": ",".join(symbols[i:i + chunk])})
            for row in data["quoteResponse"]["result"]:
                out[row["symbol"]] = row
        except (SourceError, KeyError, TypeError) as exc:
            errors.append(str(exc))
    if not out and errors:
        if QUIET.on:
            return _prices_only(symbols[:240])
        raise SourceError(errors[0])
    return out


def _prices_only(symbols: list[str]) -> dict[str, dict]:
    """Price, time and change of today for up to a few hundred symbols."""
    out, now = {}, time.time()
    for i in range(0, len(symbols), 20):
        try:
            reply = yahoo_json(_SPARK_URL, {"symbols": ",".join(symbols[i:i + 20]), "range": "1d", "interval": "5m"}, attempts=1)
        except SourceError:
            continue
        for s, x in reply.items():
            closes = [c for c in (x.get("close") or []) if c] if isinstance(x, dict) else []
            if not closes or not x.get("timestamp"):
                continue
            price, before = x.get("fulldayPrice") or closes[-1], x.get("previousClose") or x.get("chartPreviousClose")
            kind = "INDEX" if s.startswith("^") else "FUTURE" if s.endswith("=F") else "CURRENCY" if s.endswith("=X") else "CRYPTOCURRENCY" if s.endswith(("-USD", "-EUR")) else "EQUITY"
            at_once = kind in ("CURRENCY", "CRYPTOCURRENCY") or s.endswith((".XD", ".XC")) or "." not in s and "=" not in s
            out[s] = {"symbol": s, "partial": True, "quoteType": kind, "regularMarketPrice": price, "regularMarketTime": int(x["timestamp"][-1]),
                      "regularMarketDayHigh": max(*closes, price), "regularMarketDayLow": min(*closes, price),
                      "marketState": "REGULAR" if (x.get("start") or 0) <= now <= (x.get("end") or 0) else "CLOSED", "quoteSourceName": "Real Time" if at_once else "Delayed Quote"}
            if before:
                out[s] |= {"regularMarketPreviousClose": before, "regularMarketChange": price - before, "regularMarketChangePercent": (price / before - 1) * 100}
    if symbols and not out:
        raise SourceError("Yahoo asks to slow down for a moment")
    return out


# ── statements + profile ─────────────────────────────────────────────────
def fetch_company(ticker: str) -> dict:
    """One company's raw payload: summary modules + statement time series."""
    summary = yahoo_json(_SUMMARY_URL.format(ticker), {
        "modules": _MODULES, "corsDomain": "finance.yahoo.com", "formatted": "false"})
    result = (summary.get("quoteSummary") or {}).get("result") or []
    if not result:
        raise SourceError(f"{ticker}: empty company summary")
    _complete_profile(ticker, result[0])
    result[0]["earnings"] = {"earningsChart": {"quarterly": reported_rows(result[0])}}          # the rest is already in the accounts
    types = ",".join(p + item for p in ("annual", "quarterly", "trailing")
                     for item in LINE_ITEMS.values())
    series = yahoo_json(_SERIES_URL.format(ticker), {
        "symbol": ticker, "type": types, "period1": 1262304000, "period2": int(time.time())})
    return {"summary": result[0], **compact_series(series)}


def reported_rows(summary: dict) -> list[dict]:
    """[{"periodEndDate", "reportedDate"}…]: when the results of each of the last quarters came out."""
    rows = ((summary.get("earnings") or {}).get("earningsChart") or {}).get("quarterly") or []
    return [{k: r[k] for k in ("periodEndDate", "reportedDate")} for r in rows if r.get("periodEndDate") and r.get("reportedDate")]


def fetch_reported(ticker: str) -> dict[str, int]:
    """End of each of the last quarters → moment its results came out."""
    reply = yahoo_json(_SUMMARY_URL.format(ticker), {"modules": "earnings", "formatted": "false"})
    result = (reply.get("quoteSummary") or {}).get("result") or [{}]
    return {datetime.fromtimestamp(r["periodEndDate"], timezone.utc).date().isoformat(): int(r["reportedDate"]) for r in reported_rows(result[0])}


def _complete_profile(ticker: str, summary: dict) -> None:
    """A share that changed its ticker can lose its profile: take it from another listing of the same company.

    Without a sector the share would be valued against companies of every kind.
    """
    if (summary.get("assetProfile") or {}).get("sector"):
        return
    from .fundamentals import clean_name                  # it imports this module
    def plain(name: str) -> str:
        return "".join(ch for ch in clean_name(name).casefold() if ch.isalnum())
    names = summary.get("quoteType") or {}
    name = names.get("longName") or names.get("shortName") or ""
    try:
        others = [s["ticker"] for s in search_shares(clean_name(name), 8) if s["ticker"] != ticker and plain(s["name"]) == plain(name)] if plain(name) else []
        for other in others[:3]:
            reply = yahoo_json(_SUMMARY_URL.format(other), {"modules": "assetProfile", "corsDomain": "finance.yahoo.com", "formatted": "false"})
            found = (((reply.get("quoteSummary") or {}).get("result") or [{}])[0].get("assetProfile")) or {}
            if found.get("sector"):
                summary["assetProfile"] = found
                return
    except SourceError as exc:
        log.info("No profile for %s elsewhere: %s", ticker, exc)


def compact_series(series: dict) -> dict:
    """Shrink the verbose time-series payload to what the parser needs."""
    compact: dict[str, list] = {}
    currencies: dict[str, int] = {}
    segments: dict[str, list] = {}
    for entry in (series.get("timeseries") or {}).get("result") or []:
        kind = entry["meta"]["type"][0]
        values = [v for v in entry.get(kind) or [] if v and v.get("reportedValue")]
        if not values:
            continue
        compact[kind] = [[v["asOfDate"], v["reportedValue"].get("raw")] for v in values]
        for v in values:
            code = v.get("currencyCode")
            if code:
                currencies[code] = currencies.get(code, 0) + 1
        if kind == "annualOperatingRevenue":
            for v in values:
                for key, label in (("businessSegmentData", "business"),
                                   ("geographicSegmentData", "geography")):
                    rows = [[s.get("segmentName"), s.get("dataValue")] for s in v.get(key) or []
                            if s.get("segmentName") and s.get("dataValue")]
                    if rows:
                        segments.setdefault(label, []).append([v["asOfDate"], rows])
    return {"series": compact, "segments": segments,
            "currency": max(currencies, key=currencies.get) if currencies else None}


def fetch_companies(tickers: list[str], on_result: Callable[[str, dict | None, str], None],
                    workers: int = 6, stop: Callable[[], bool] = lambda: False) -> None:
    """Fetch many companies concurrently, reporting each one as it lands."""
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="research-fetch") as pool:
        jobs = {pool.submit(fetch_company, t): t for t in tickers}
        for job in as_completed(jobs):
            if stop():
                pool.shutdown(wait=False, cancel_futures=True)
                return
            ticker = jobs[job]
            try:
                on_result(ticker, job.result(), "")
            except Exception as exc:  # noqa: BLE001 - one company must not stop the rest
                on_result(ticker, None, str(exc))


# ── daily prices ─────────────────────────────────────────────────────────
def fetch_prices(tickers: list[str], period: str = "5y", interval: str = "1d",
                 chunk: int = 100) -> dict[str, pd.DataFrame]:
    """Split- and dividend-adjusted OHLCV as ``{field: wide DataFrame}``."""
    import yfinance as yf
    parts: dict[str, list[pd.DataFrame]] = {f: [] for f in FIELDS}
    for i in range(0, len(tickers), chunk):
        batch = tickers[i:i + chunk]
        try:
            raw = yf.download(batch, period=period, interval=interval, auto_adjust=True,
                              progress=False, threads=8, group_by="column", timeout=30)
        except Exception as exc:  # noqa: BLE001
            log.warning("Price batch failed: %s", exc)
            continue
        if raw is None or raw.empty:
            continue
        for f in FIELDS:
            col = raw[f.capitalize()]
            if isinstance(col, pd.Series):
                col = col.to_frame(batch[0])
            index = pd.DatetimeIndex(col.index)
            if index.tz is not None:
                index = index.tz_localize(None)
            col.index = index.normalize()
            parts[f].append(col[~col.index.duplicated(keep="last")])
    if not parts["close"]:
        raise SourceError("No price history could be downloaded")
    out = {f: pd.concat(parts[f], axis=1).sort_index().astype("float64") for f in FIELDS}
    return {f: df.loc[:, ~df.columns.duplicated()] for f, df in out.items()}


def fetch_long_history(ticker: str) -> pd.DataFrame:
    """Maximum weekly history for one symbol (used on demand for long charts)."""
    import yfinance as yf
    raw = yf.download(ticker, period="max", interval="1wk", auto_adjust=True,
                      progress=False, threads=False, timeout=30)
    if raw is None or raw.empty:
        raise SourceError(f"{ticker}: no long history")
    if isinstance(raw.columns, pd.MultiIndex):
        raw.columns = raw.columns.get_level_values(0)
    raw.columns = [c.lower() for c in raw.columns]
    index = pd.DatetimeIndex(raw.index)
    raw.index = index.tz_localize(None) if index.tz is not None else index
    return raw[list(FIELDS)].dropna(subset=["close"])


def search_shares(text: str, count: int = 8) -> list[dict]:
    """Company shares whose name or ticker matches, on any exchange."""
    data = yahoo_json("https://query2.finance.yahoo.com/v1/finance/search", {
        "q": text, "quotesCount": count * 2, "newsCount": 0, "enableFuzzyQuery": "true"})
    return [{"ticker": q["symbol"], "name": q.get("longname") or q.get("shortname") or q["symbol"],
             "exchange": q.get("exchDisp") or q.get("exchange") or ""}
            for q in data.get("quotes") or [] if q.get("quoteType") == "EQUITY" and q.get("symbol")][:count]


def fetch_news(ticker: str, name: str = "", count: int = 12) -> list[dict]:
    """Recent headlines about one company, newest first."""
    for query in dict.fromkeys((ticker, name)):        # Spanish shares are only found by name
        if not query:
            continue
        data = yahoo_json("https://query2.finance.yahoo.com/v1/finance/search", {
            "q": query, "quotesCount": 0, "newsCount": count, "enableFuzzyQuery": "false"})
        items = [{"title": n.get("title") or "", "link": n.get("link") or "", "publisher": n.get("publisher") or "",
                  "time": n.get("providerPublishTime") or 0} for n in data.get("news") or []]
        items = [i for i in items if i["title"] and str(i["link"]).startswith("http")]
        if items:
            return sorted(items, key=lambda i: -i["time"])
    return []


def column_for(yahoo_type: str) -> tuple[str, str] | None:
    """``annualOperatingRevenue`` → ``("annual", "revenue")``."""
    for prefix in ("annual", "quarterly", "trailing"):
        if yahoo_type.startswith(prefix):
            name = _BY_YAHOO.get(yahoo_type[len(prefix):])
            return (prefix, name) if name else None
    return None
