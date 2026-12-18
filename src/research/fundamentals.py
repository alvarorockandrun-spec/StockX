"""Turn a raw provider payload into clean, comparable company fundamentals.

Conventions
-----------
* All money is in the **share-price currency** (a company that reports in USD
  but trades in EUR is converted once, at today's rate, so growth rates stay
  those of the reported accounts).
* ``ttm`` holds the last twelve months for flows and the latest balance sheet
  for stocks.  If no trailing figures exist it falls back to the last annual
  report, and ``basis`` says so.
* Missing stays missing (NaN).  A metric is never guessed to fill a table.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

import numpy as np
import pandas as pd

from .yahoo import LINE_ITEMS, column_for

NAN = float("nan")
FLOWS = {"revenue", "cost_of_revenue", "gross_profit", "operating_income",
         "operating_income_reported", "ebit", "ebitda_norm", "da", "net_income",
         "net_income_all", "net_income_norm", "interest_expense", "net_interest_income",
         "pretax", "tax", "rnd", "amort_acquired", "cfo", "capex", "fcf", "sbc",
         "dividends", "buybacks", "gain_ppe", "tax_rate", "interest_cff"}
NOT_MONEY = {"tax_rate", "shares"}


def num(value: Any) -> float:
    """Coerce provider values (raw or ``{"raw": x}``) to float, NaN if absent."""
    if isinstance(value, dict):
        value = value.get("raw")
    try:
        out = float(value)
    except (TypeError, ValueError):
        return NAN
    return out if math.isfinite(out) else NAN


def ok(*values: float) -> bool:
    return all(v is not None and math.isfinite(v) for v in values)


def first(*values: float) -> float:
    return next((v for v in values if ok(v)), NAN)


def div(a: float, b: float) -> float:
    return a / b if ok(a, b) and b != 0 else NAN


def cagr(start: float, end: float, years: float) -> float:
    if not ok(start, end, years) or start <= 0 or end <= 0 or years <= 0:
        return NAN
    return (end / start) ** (1.0 / years) - 1.0


@dataclass
class Fundamentals:
    ticker: str
    name: str
    currency: str = ""
    report_currency: str = ""
    sector: str = ""
    industry: str = ""
    country: str = ""
    website: str = ""
    employees: float = NAN
    description: str = ""
    kind: str = "standard"             # drives which valuation models apply
    price: float = NAN
    market_cap: float = NAN
    shares: float = NAN
    beta: float = NAN
    annual: pd.DataFrame = field(default_factory=pd.DataFrame)
    quarterly: pd.DataFrame = field(default_factory=pd.DataFrame)
    ttm: dict[str, float] = field(default_factory=dict)
    basis: str = ""                    # what the trailing figures are based on
    ratios: dict[str, float] = field(default_factory=dict)
    estimates: dict[str, float] = field(default_factory=dict)
    analyst: dict[str, Any] = field(default_factory=dict)
    events: dict[str, Any] = field(default_factory=dict)
    ownership: dict[str, float] = field(default_factory=dict)
    surprises: list[dict[str, Any]] = field(default_factory=list)
    segments: dict[str, list[tuple[str, float]]] = field(default_factory=dict)
    flags: list[str] = field(default_factory=list)
    capital_mismatch: bool = False     # accounts don't describe today's share base
    as_of: str = ""
    fetched: float = 0.0

    def m(self, key: str) -> float:
        """Trailing-twelve-month (or latest balance-sheet) money figure."""
        return self.ttm.get(key, NAN)

    def r(self, key: str) -> float:
        return self.ratios.get(key, NAN)

    def e(self, key: str) -> float:
        return self.estimates.get(key, NAN)


# ── classification ───────────────────────────────────────────────────────
_CYCLICAL = ("Oil & Gas", "Steel", "Copper", "Aluminum", "Chemicals", "Agricultural Inputs",
             "Auto Manufacturers", "Auto Parts", "Airlines", "Semiconductor",
             "Residential Construction", "Other Industrial Metals", "Lumber", "Paper",
             "Coking Coal", "Thermal Coal", "Marine Shipping", "Trucking", "Gold", "Silver",
             "Building Materials", "Computer Hardware", "Travel Services", "Resorts & Casinos",
             "Lodging", "Farm & Heavy Construction Machinery")
BALANCE_SHEET_KINDS = {"bank", "insurer", "financial"}


def classify(sector: str, industry: str) -> str:
    if sector == "Real Estate" and "Services" not in industry:
        return "reit"
    if industry.startswith("Banks"):
        return "bank"
    if industry.startswith("Insurance") and "Brokers" not in industry:
        return "insurer"
    if industry in ("Credit Services", "Capital Markets", "Mortgage Finance"):
        return "financial"
    if sector == "Utilities":
        return "utility"
    if sector in ("Energy", "Basic Materials") and "Midstream" not in industry:
        return "cyclical"
    if any(industry.startswith(key) for key in _CYCLICAL):
        return "cyclical"
    return "standard"


# ── parsing ──────────────────────────────────────────────────────────────
def _frame(series: dict[str, list], prefix: str) -> pd.DataFrame:
    columns: dict[str, dict[str, float]] = {}
    for kind, values in series.items():
        spec = column_for(kind)
        if spec and spec[0] == prefix:
            columns[spec[1]] = {d: num(v) for d, v in values}
    df = pd.DataFrame(columns)
    if df.empty:
        return pd.DataFrame(columns=list(LINE_ITEMS), dtype="float64", index=pd.DatetimeIndex([]))
    df.index = pd.to_datetime(df.index)
    return df.sort_index().reindex(columns=list(LINE_ITEMS)).astype("float64")


# US-listed companies in the covered indices that report under international rules, as all Spanish ones do.
_IFRS_ABROAD = {"AZN", "CCEP", "FER", "TRI"}


def reports_ifrs(ticker: str) -> bool:
    return ticker.endswith(".MC") or ticker in _IFRS_ABROAD


def _same_footing(df: pd.DataFrame, ifrs: bool, year_part: float) -> pd.DataFrame:
    """Make international (IFRS) and US accounts comparable, treating rent as a cost and not as debt.

    * International rules keep rent out of operating cash flow and EBITDA, US rules
      mostly do not.  The lease principal due within a year stands in for the rent.
    * Future rents appear as debt in both.  Having taken the rent off profits and
      cash, counting them again as debt would charge shareholders twice.
    * Some companies book the interest they pay outside operating cash flow.
    * Perpetual bonds count as equity under international rules, but their
      holders are paid before shareholders, so they move from one to the other.
    """
    rents = df["leases"].fillna(0.0).abs()
    df["debt"] = (df["debt"] - rents).clip(lower=0.0)
    df["fcf"] = df["fcf"] - df["interest_cff"].fillna(0.0).abs()
    if ifrs:
        principal = df["lease_now"].fillna(0.0).abs() * year_part
        df["fcf"] = df["fcf"] - principal
        df["ebitda"] = df["ebitda"] - principal - 0.04 * rents * year_part      # 4% is a typical rate inside the rent
        hybrids = df["hybrids"].clip(lower=0.0)
        df["equity"] = df["equity"] - hybrids.fillna(0.0)
        df["preferred"] = df["preferred"].fillna(0.0).add(hybrids.fillna(0.0)).where(df["preferred"].notna() | hybrids.notna())
    return df


def _derive(df: pd.DataFrame, ifrs: bool = False, year_part: float = 1.0) -> pd.DataFrame:
    """Rebuild the headline lines Yahoo no longer publishes."""
    df = df.copy()
    if df.empty:
        return df.assign(ebitda=np.nan, net_debt=np.nan)
    df["revenue"] = df["revenue"].fillna(df["cost_of_revenue"] + df["gross_profit"])
    df["gross_profit"] = df["gross_profit"].fillna(df["revenue"] - df["cost_of_revenue"])
    df["operating_income"] = (df["operating_income"].fillna(df["operating_income_reported"])
                              .fillna(df["ebit"]))
    df["ebit"] = df["ebit"].fillna(df["operating_income"])
    df["ebitda"] = df["ebitda_norm"].fillna(df["ebit"] + df["da"])
    df["net_income"] = df["net_income"].fillna(df["net_income_all"])
    df["net_income_norm"] = df["net_income_norm"].fillna(df["net_income"])
    df["equity"] = df["equity"].fillna(df["equity_all"])
    df["cash"] = df["cash"].fillna(df["cash_only"])
    df["capex"] = -df["capex"].abs()
    df["fcf"] = df["fcf"].fillna(df["cfo"] + df["capex"].fillna(0.0))
    df = _same_footing(df, ifrs, year_part)
    df["dividends"] = df["dividends"].abs()
    df["buybacks"] = df["buybacks"].abs()
    df["net_debt"] = (df["debt"].fillna(0.0) - df["cash"].fillna(0.0)).where(
        df["debt"].notna() | df["cash"].notna())
    return df


def _perpetual_bonds(annual: pd.DataFrame, quarterly: pd.DataFrame) -> float:
    """Latest amount of perpetual bonds under international rules.

    The annual figure is the dependable one: interim reports often lump other
    reserves into the same line.  One exception is worth a closer look.
    Iberdrola's annual accounts put its bonds among minority interests and its
    interim ones list them apart, which shows as money moving between the two.
    """
    last = lambda frame, key: float(frame[key].dropna().iloc[-1]) if len(frame) and frame[key].notna().any() else 0.0   # noqa: E731
    yearly, interim = last(annual, "hybrids"), last(quarterly, "hybrids")
    moved = last(annual, "minority") - last(quarterly, "minority")
    apart = len(quarterly) > 0 and moved > 0.4 * last(annual, "minority") > 0 and interim - yearly > 0.6 * moved
    return max(interim if apart else yearly, 0.0)


def _trailing(series: dict[str, list], quarterly: pd.DataFrame,
              annual: pd.DataFrame, ifrs: bool = False, quoted_debt: float = NAN) -> tuple[dict[str, float], str, str]:
    """Last-twelve-months flows + latest balance sheet, with their basis."""
    if not len(annual) and not len(quarterly):
        return {}, "no accounts available", ""
    latest_annual = annual.iloc[-1] if len(annual) else pd.Series(dtype=float)
    last_annual_date = annual.index[-1] if len(annual) else pd.Timestamp("1990-01-01")
    trailing = _frame(series, "trailing")
    basis, stamp = "last annual report", last_annual_date
    flows: dict[str, float] = {}

    recent = trailing[trailing.index >= last_annual_date]
    if len(recent) and recent.iloc[-1][["revenue", "net_income"]].notna().any():
        row = recent.iloc[-1]
        flows = {k: num(row.get(k)) for k in FLOWS}
        basis, stamp = "last 12 months", recent.index[-1]
    elif len(quarterly) >= 4:
        last4 = quarterly.iloc[-4:]
        if 250 <= (last4.index[-1] - last4.index[0]).days <= 290 \
                and last4.index[-1] >= last_annual_date and last4["revenue"].notna().all():
            flows = {k: (float(last4[k].mean() if k == "tax_rate" else last4[k].sum())
                         if last4[k].notna().all() else NAN) for k in FLOWS}
            basis, stamp = "last four quarters", last4.index[-1]
    for key in FLOWS:
        if not ok(flows.get(key, NAN)):
            flows[key] = num(latest_annual.get(key))

    balance = pd.concat([x for x in (annual, quarterly) if len(x)]).sort_index()
    newest = balance.index[-1]
    stocks: dict[str, float] = {}
    for key in LINE_ITEMS:
        if key in FLOWS:
            continue
        col = balance[key].dropna()
        # Never pair today's price with a balance-sheet line over ~15 months old.
        fresh = len(col) and (newest - col.index[-1]).days <= 460
        stocks[key] = float(col.iloc[-1]) if fresh else NAN
    # Some half-year reports list only part of the debt (Telefónica's shows just its leases).
    if ok(quoted_debt, stocks["debt"]) and quoted_debt > 1.4 * stocks["debt"]:
        stocks["debt"] = quoted_debt
    stocks["hybrids"] = _perpetual_bonds(annual, quarterly) if ifrs else NAN
    merged = pd.DataFrame([{**flows, **stocks}], index=[stamp]).reindex(columns=list(LINE_ITEMS))
    derived = _derive(merged.astype("float64"), ifrs).iloc[0]
    return {k: num(v) for k, v in derived.items()}, basis, stamp.date().isoformat()


def _estimates(summary: dict) -> dict[str, float]:
    out: dict[str, float] = {}
    for row in (summary.get("earningsTrend") or {}).get("trend") or []:
        key = {"0y": "cur", "+1y": "next", "0q": "q0", "+1q": "q1"}.get(row.get("period"))
        if not key:
            continue
        eps, rev = row.get("earningsEstimate") or {}, row.get("revenueEstimate") or {}
        trend, revs = row.get("epsTrend") or {}, row.get("epsRevisions") or {}
        out[f"eps_{key}"] = num(eps.get("avg"))
        out[f"eps_{key}_low"], out[f"eps_{key}_high"] = num(eps.get("low")), num(eps.get("high"))
        out[f"eps_{key}_growth"] = num(eps.get("growth"))
        out[f"eps_{key}_n"] = num(eps.get("numberOfAnalysts"))
        revenue = num(rev.get("avg"))
        out[f"rev_{key}"] = revenue if ok(revenue) and revenue > 0 else NAN
        out[f"rev_{key}_growth"] = num(rev.get("growth")) if ok(out[f"rev_{key}"]) else NAN
        now, ago = num(trend.get("current")), num(trend.get("90daysAgo"))
        out[f"eps_{key}_rev90"] = (now - ago) / abs(ago) if ok(now, ago) and abs(ago) > 0.01 else NAN
        out[f"up30_{key}"] = num(revs.get("upLast30days"))
        out[f"down30_{key}"] = num(revs.get("downLast30days"))
    return out


def _date(value: Any) -> str:
    stamp = num(value)
    if not ok(stamp) or stamp <= 0:
        return ""
    return datetime.fromtimestamp(stamp, tz=timezone.utc).date().isoformat()


_NAME_TAILS = re.compile(
    r"(,? (Inc|Incorporated|Corp|Corporation|Ltd|Limited|plc|PLC|N\.?V|S\.?A|S\.?E|S\.p\.A|L\.?P|Co|Company|"
    r"Group Holdings|Holdings|Ordinary Shares|New York Registry Shares|American Depositary Shares|"
    r"Common Stock|\(The\)))\.?$")


def clean_name(name: str) -> str:
    """``Lilly (Eli)`` → ``Eli Lilly``; ``Adobe Inc.`` → ``Adobe``."""
    name = re.sub(r"\s+([.,])", r"\1", " ".join(str(name).split()))
    share_class = ""
    if hit := re.search(r"\s*\((Class \w+)\)$", name):
        share_class, name = f" ({hit.group(1)})", name[:hit.start()]
    if (hit := re.fullmatch(r"([\w&'.\- ]+) \(([A-Z][\w. ]+)\)", name)) and hit.group(2) != "The":
        name = f"{hit.group(2)} {hit.group(1)}"
    for _ in range(4):
        shorter = _NAME_TAILS.sub("", name).strip(" ,&")
        if shorter == name or len(shorter) < 3:
            break
        name = shorter
    return name + share_class


def parse_company(ticker: str, raw: dict, quote: dict, *, name: str = "",
                  fx=lambda a, b: 1.0 if a == b else NAN, fetched: float = 0.0) -> Fundamentals:
    """Build :class:`Fundamentals` from one stored payload and a live quote."""
    s = raw.get("summary") or {}
    profile, stats = s.get("assetProfile") or {}, s.get("defaultKeyStatistics") or {}
    fin, detail = s.get("financialData") or {}, s.get("summaryDetail") or {}
    series = raw.get("series") or {}

    f = Fundamentals(ticker=ticker, fetched=fetched, name=clean_name(
        name or quote.get("longName") or quote.get("shortName") or ticker))
    f.sector, f.industry = profile.get("sector") or "", profile.get("industry") or ""
    f.country, f.website = profile.get("country") or "", profile.get("website") or ""
    f.employees = num(profile.get("fullTimeEmployees"))
    f.description = (profile.get("longBusinessSummary") or "").strip()
    f.kind = classify(f.sector, f.industry)

    f.currency = quote.get("currency") or detail.get("currency") or ""
    f.report_currency = (raw.get("currency") or quote.get("financialCurrency")
                         or fin.get("financialCurrency") or f.currency)
    f.price = num(quote.get("regularMarketPrice"))
    f.market_cap = first(num(quote.get("marketCap")), num(detail.get("marketCap")))
    f.shares = first(div(f.market_cap, f.price), num(stats.get("impliedSharesOutstanding")))
    f.beta = first(num(stats.get("beta")), num(detail.get("beta")))

    rate = fx(f.report_currency, f.currency)
    if not ok(rate):
        f.flags.append(f"No {f.report_currency}/{f.currency} exchange rate, so the accounts "
                       "could not be converted")
        rate = NAN
    annual, quarterly = _frame(series, "annual"), _frame(series, "quarterly")
    ifrs = reports_ifrs(ticker)
    f.ttm, f.basis, f.as_of = _trailing(series, quarterly, annual, ifrs, num(fin.get("totalDebt")))
    if ifrs and len(quarterly):
        quarterly["hybrids"] = quarterly["hybrids"].clip(upper=_perpetual_bonds(annual, quarterly))
    annual, quarterly = _derive(annual, ifrs), _derive(quarterly, ifrs, 0.25)
    if f.report_currency != f.currency:
        for frame in (annual, quarterly):
            cols = [c for c in frame.columns if c not in NOT_MONEY]
            frame[cols] = frame[cols] * rate
        f.ttm = {k: (v * rate if k not in NOT_MONEY else v) for k, v in f.ttm.items()}
        f.flags.append(f"Reports in {f.report_currency}; figures converted to {f.currency}")
    f.annual = annual[annual[["revenue", "net_income", "equity"]].notna().any(axis=1)]
    f.quarterly = quarterly

    fee_business = f.industry == "Credit Services" and not first(
        div(f.m("net_interest_income"), f.m("revenue")), 0.0) > 0.05
    if f.kind == "financial" and (fee_business or div(f.m("equity"), f.m("assets")) > 0.22):
        f.kind = "standard"            # card networks etc. earn fees, not a lending spread

    if f.kind == "standard" and f.sector == "Financial Services" \
            and div(f.m("equity"), f.m("assets")) < 0.12:
        # Asset managers: client money runs through the cash-flow statement.
        f.ttm["fcf"] = f.ttm["cfo"] = NAN
        f.annual = f.annual.assign(fcf=np.nan, cfo=np.nan)

    f.estimates = _estimates(s)
    f.estimates["eps_fwd"] = first(num(quote.get("epsForward")), f.e("eps_next"))
    f.estimates["eps_ttm_quoted"] = first(num(quote.get("epsTrailingTwelveMonths")),
                                          num(stats.get("trailingEps")))
    out = {_date(r["periodEndDate"]): int(r["reportedDate"]) for r in ((s.get("earnings") or {}).get("earningsChart") or {}).get("quarterly") or [] if r.get("reportedDate")}
    f.surprises = [{"quarter": _date(h.get("quarter")), "actual": num(h.get("epsActual")),
                    "estimate": num(h.get("epsEstimate")), "surprise": num(h.get("surprisePercent")), "reported": out.get(_date(h.get("quarter")))}
                   for h in (s.get("earningsHistory") or {}).get("history") or []
                   if ok(num(h.get("epsActual")))]

    trend = (s.get("recommendationTrend") or {}).get("trend") or []
    f.analyst = {
        "target": num(fin.get("targetMeanPrice")), "target_median": num(fin.get("targetMedianPrice")),
        "low": num(fin.get("targetLowPrice")), "high": num(fin.get("targetHighPrice")),
        "n": num(fin.get("numberOfAnalystOpinions")), "rating": num(fin.get("recommendationMean")),
        "votes": {k: int(first(num(trend[0].get(k)), 0.0))
                  for k in ("strongBuy", "buy", "hold", "sell", "strongSell")} if trend else {},
    }
    cal = s.get("calendarEvents") or {}
    earn = cal.get("earnings") or {}
    dates = earn.get("earningsDate") or []
    f.events = {"next_earnings": _date(dates[0]) if dates else "",
                "earnings_estimated": bool(earn.get("isEarningsDateEstimate")),
                "ex_dividend": _date(cal.get("exDividendDate")),
                "dividend_date": _date(cal.get("dividendDate"))}
    insider = s.get("netSharePurchaseActivity") or {}
    f.ownership = {"insiders": num(stats.get("heldPercentInsiders")),
                   "institutions": num(stats.get("heldPercentInstitutions")),
                   "short_float": num(stats.get("shortPercentOfFloat")),
                   "insider_buys": num(insider.get("buyInfoCount")),
                   "insider_sells": num(insider.get("sellInfoCount")),
                   "insider_net_pct": num(insider.get("netPercentInsiderShares"))}
    for label, rows in (raw.get("segments") or {}).items():
        f.segments[label] = sorted(((str(n), num(v) * first(rate, 1.0)) for n, v in rows[-1][1]
                                    if ok(num(v)) and num(v) > 0), key=lambda x: -x[1])

    f.ratios = compute_ratios(f, quote, detail)
    _check_quality(f)
    return f


# ── ratios ───────────────────────────────────────────────────────────────
def tax_rate(f: Fundamentals) -> float:
    reported = f.m("tax_rate")
    return float(np.clip(reported, 0.10, 0.32)) if ok(reported) else 0.23


def stock_pay_excluded(f: Fundamentals) -> float:
    """After-tax stock compensation per share that analysts' EPS leaves out.

    Many US analysts quote earnings *before* stock compensation.  It is a real
    cost to shareholders, so when the analysts' trailing EPS visibly exceeds
    the accounting EPS by about that amount, it is put back.
    """
    actual = [x["actual"] for x in f.surprises[-4:] if ok(x["actual"])]
    sbc = div(f.m("sbc") * (1 - tax_rate(f)), f.shares)
    reported = div(f.m("net_income_norm"), f.shares)
    if len(actual) < 4 or not ok(sbc, reported) or sbc <= 0:
        return 0.0
    gap = sum(actual) - reported
    return float(min(sbc, gap)) if gap > 0.5 * sbc else 0.0


def settle_eps(quoted: float, reported: float, forecast: float) -> float:
    """Trailing earnings per share from two sources that sometimes disagree.

    Share classes and one-off items can spoil either one.  When they are far
    apart, the one closer to next year's forecast is the more believable.
    """
    if not ok(quoted, reported) or abs(quoted - reported) <= 0.15 * abs(reported):
        return first(quoted, reported)
    if not ok(forecast):
        return quoted
    return min((quoted, reported), key=lambda x: abs(x - forecast))


def compute_ratios(f: Fundamentals, quote: dict, detail: dict) -> dict[str, float]:
    r: dict[str, float] = {}
    t, mcap, shares = f.m, f.market_cap, f.shares
    financial = f.kind in BALANCE_SHEET_KINDS
    net_debt = first(t("net_debt"), 0.0)
    if f.sector == "Financial Services":       # clients' cash is not the shareholders'
        net_debt = max(net_debt, 0.0)
    claims = net_debt + first(t("minority"), 0.0) + first(t("preferred"), 0.0)
    r["ev"] = mcap + claims if ok(mcap) and not financial else NAN

    # per share
    for key in ("revenue", "net_income", "net_income_norm", "fcf", "equity", "ebitda", "sbc",
                "dividends", "tangible_book"):
        r[f"{key}_ps"] = div(t(key), shares)
    r["eps"] = settle_eps(f.e("eps_ttm_quoted"), r["net_income_ps"], f.e("eps_fwd"))
    r["eps_norm"] = first(r["net_income_norm_ps"], r["eps"])
    r["eps_fwd"] = f.e("eps_fwd")
    r["sbc_excluded_ps"] = stock_pay_excluded(f)
    r["eps_fwd_adj"] = r["eps_fwd"] - r["sbc_excluded_ps"]
    r["ffo_ps"] = NAN
    if f.kind == "reit" and ok(t("net_income")):
        gains = max(first(t("gain_ppe"), 0.0), 0.0)
        r["ffo_ps"] = div(t("net_income") + first(t("da"), 0.0) - gains, shares)

    # valuation multiples (undefined — not zero or negative — without a profit)
    def multiple(per: float) -> float:
        return f.price / per if ok(f.price, per) and per > 0 else NAN

    r["pe"], r["pe_norm"] = multiple(r["eps"]), multiple(r["eps_norm"])
    r["pe_fwd"], r["pe_fwd_adj"] = multiple(r["eps_fwd"]), multiple(r["eps_fwd_adj"])
    r["pb"], r["p_tbv"] = multiple(r["equity_ps"]), multiple(r["tangible_book_ps"])
    r["ps"], r["p_fcf"], r["p_ffo"] = (multiple(r["revenue_ps"]), multiple(r["fcf_ps"]),
                                       multiple(r["ffo_ps"]))
    for label, base in (("ev_ebitda", "ebitda"), ("ev_ebit", "operating_income"),
                        ("ev_sales", "revenue")):
        value = div(r["ev"], t(base))
        r[label] = value if ok(value) and value > 0 and t(base) > 0 else NAN
    r["earnings_yield"] = div(r["eps_norm"], f.price)
    r["fcf_yield"] = div(t("fcf"), mcap) if not financial else NAN
    r["fcf_yield_after_sbc"] = (div(t("fcf") - first(t("sbc"), 0.0), mcap)
                                if ok(t("fcf")) and not financial else NAN)
    growth = f.e("eps_next_growth")
    r["peg"] = r["pe_fwd"] / (growth * 100) if ok(r["pe_fwd"], growth) and growth > 0.02 else NAN

    # income for shareholders
    rate = first(num(quote.get("dividendRate")), num(detail.get("dividendRate")),
                 num(quote.get("trailingAnnualDividendRate")))
    if not ok(rate) and not t("dividends") > 0:
        rate = 0.0
    r["dps"] = first(rate, r["dividends_ps"])
    r["div_yield"] = div(r["dps"], f.price)
    r["payout"] = div(r["dps"], r["eps_norm"]) if r["eps_norm"] > 0 else NAN
    r["payout_fcf"] = div(t("dividends"), t("fcf")) if t("fcf") > 0 and not financial else NAN
    r["buyback_yield"] = div(first(t("buybacks"), 0.0) - first(t("sbc"), 0.0), mcap)

    # profitability
    rev = t("revenue")
    r["gross_margin"] = div(t("gross_profit"), rev) if not financial else NAN
    r["ebitda_margin"] = div(t("ebitda"), rev) if not financial else NAN
    r["fcf_margin"] = div(t("fcf"), rev) if not financial else NAN
    r["operating_margin"], r["net_margin"] = div(t("operating_income"), rev), div(t("net_income"), rev)
    last_equity = f.annual["equity"].dropna()
    pool = [x for x in (t("equity"), float(last_equity.iloc[-1]) if len(last_equity) else NAN) if ok(x)]
    base_equity = float(np.mean(pool)) if pool else NAN
    r["roe"] = div(t("net_income"), base_equity) if base_equity > 0 else NAN
    r["roa"] = div(t("net_income"), t("assets"))
    capital = (t("equity") + first(t("debt"), 0.0) + first(t("minority"), 0.0)
               - first(t("cash"), 0.0))
    if ok(capital, rev):       # asset-light companies can have ~zero or negative capital
        capital = max(capital, 0.10 * rev, 0.05 * first(t("assets"), 0.0))
    r["capital"] = capital
    r["nopat"] = t("operating_income") * (1 - tax_rate(f))
    r["roic"] = div(r["nopat"], capital) if not financial else NAN
    r["cash_conversion"] = (div(t("cfo"), t("net_income"))
                            if t("net_income") > 0 and not financial else NAN)
    r["sbc_to_revenue"], r["rnd_to_revenue"] = div(t("sbc"), rev), div(t("rnd"), rev)
    r["capex_to_revenue"] = div(-t("capex"), rev)

    # balance-sheet strength
    interest = abs(t("interest_expense")) if ok(t("interest_expense")) else NAN
    r["net_debt_ebitda"] = (div(t("net_debt"), t("ebitda"))
                            if t("ebitda") > 0 and not financial else NAN)
    r["debt_equity"] = div(t("debt"), t("equity")) if t("equity") > 0 and not financial else NAN
    r["interest_cover"] = (div(t("operating_income"), interest)
                           if interest > 0 and not financial else NAN)
    r["current_ratio"] = (div(t("current_assets"), t("current_liabilities"))
                          if not financial else NAN)
    r["equity_assets"] = div(t("equity"), t("assets"))
    r["altman_z"] = (_altman(f) if f.kind not in BALANCE_SHEET_KINDS | {"reit", "utility"} else NAN)

    r.update(_growth_ratios(f))
    r["piotroski"], r["piotroski_max"] = _piotroski(f)
    return r


def _growth_ratios(f: Fundamentals) -> dict[str, float]:
    r: dict[str, float] = {}
    a, q = f.annual, f.quarterly
    for key in ("revenue", "net_income", "operating_income", "fcf", "dividends", "equity"):
        col = a[key].dropna()
        r[f"{key}_cagr"] = r[f"{key}_yoy"] = NAN
        if len(col) >= 3:
            years = (col.index[-1] - col.index[0]).days / 365.25
            r[f"{key}_cagr"] = cagr(col.iloc[0], col.iloc[-1], years)
        if len(col) >= 2:
            r[f"{key}_yoy"] = div(col.iloc[-1] - col.iloc[-2], abs(col.iloc[-2]))
    r["revenue_q_yoy"] = NAN
    quarters = q["revenue"].dropna()
    if len(quarters):
        year_ago = quarters[(quarters.index - quarters.index[-1]).days + 365 <= 12]
        year_ago = year_ago[(year_ago.index - quarters.index[-1]).days + 365 >= -12]
        if len(year_ago):
            r["revenue_q_yoy"] = div(quarters.iloc[-1], year_ago.iloc[-1]) - 1
    last_year = a["revenue"].dropna()
    r["revenue_ttm_growth"] = (div(f.m("revenue"), last_year.iloc[-1]) - 1
                               if len(last_year) and f.basis != "last annual report" else NAN)
    shares = a["shares"].dropna()
    r["share_change"] = (cagr(shares.iloc[0], shares.iloc[-1],
                              (shares.index[-1] - shares.index[0]).days / 365.25)
                         if len(shares) >= 2 else NAN)
    paid = (a["dividends"] / a["shares"]).dropna()
    r["dps_growth"] = (cagr(paid.iloc[0], paid.iloc[-1], (paid.index[-1] - paid.index[0]).days / 365.25)
                       if len(paid) >= 3 else NAN)
    # Profit per share against about three years ago, to set beside the share's own three years.
    r["eps_growth_3y"] = NAN
    earned = (a["net_income_norm"] / a["shares"]).dropna()
    now = div(f.m("net_income_norm"), f.m("shares"))
    if len(earned) and ok(now) and f.as_of and not f.capital_mismatch:
        age = (pd.Timestamp(f.as_of) - earned.index).days / 365.25
        near = int(np.argmin(np.abs(age - 3)))
        if 2.4 <= age[near] <= 4.1:
            r["eps_growth_3y"] = cagr(float(earned.iloc[near]), now, float(age[near]))
    r["margin_volatility"] = r["margin_change"] = NAN
    for key, label in (("operating_income", "operating_margin_avg"), ("net_income", "net_margin_avg"),
                       ("fcf", "fcf_margin_avg")):
        pair = a[[key, "revenue"]].dropna()
        margin = (pair[key] / pair["revenue"])[pair["revenue"] > 0]
        r[label] = float(margin.mean()) if len(margin) >= 2 else NAN
        if key == "operating_income" and len(margin) >= 3:
            r["margin_volatility"] = float(margin.std())
            r["margin_change"] = float(margin.iloc[-1] - margin.iloc[0])
    return r


def _altman(f: Fundamentals) -> float:
    """Altman Z-score (original public-company form): <1.8 distress, >3 safe."""
    t = f.m
    assets, liabilities = t("assets"), t("liabilities")
    if not ok(assets, liabilities, t("operating_income"), t("revenue"), f.market_cap) \
            or assets <= 0 or liabilities <= 0:
        return NAN
    working = first(t("current_assets") - t("current_liabilities"), 0.0)
    return (1.2 * working / assets + 1.4 * first(t("retained"), 0.0) / assets
            + 3.3 * t("operating_income") / assets + 0.6 * f.market_cap / liabilities
            + t("revenue") / assets)


def _piotroski(f: Fundamentals) -> tuple[float, float]:
    """Piotroski F-score on the last two annual reports: (passed, tests run)."""
    a = f.annual
    if len(a) < 2:
        return NAN, NAN
    now, old = a.iloc[-1], a.iloc[-2]
    checks: list[bool] = []

    def test(a_value: float, b_value: float, passed) -> None:
        if ok(a_value, b_value):
            checks.append(bool(passed(a_value, b_value)))

    def both(num_key: str, den_key: str) -> tuple[float, float]:
        return div(now[num_key], now[den_key]), div(old[num_key], old[den_key])

    higher = lambda x, y: x > y                                                   # noqa: E731
    roa = both("net_income", "assets")
    test(roa[0], 0.0, higher)
    test(now["cfo"], 0.0, higher)
    test(*roa, higher)
    test(now["cfo"], now["net_income"], higher)
    test(*both("debt", "assets"), lambda x, y: x <= y)
    test(*both("current_assets", "current_liabilities"), higher)
    test(now["shares"], old["shares"], lambda x, y: x <= y * 1.005)
    test(*both("gross_profit", "revenue"), higher)
    test(*both("revenue", "assets"), higher)
    return (float(sum(checks)), float(len(checks))) if len(checks) >= 5 else (NAN, NAN)


# ── sanity checks ────────────────────────────────────────────────────────
def _check_quality(f: Fundamentals) -> None:
    """Detect accounts that do not describe today's share base."""
    quoted, own = f.e("eps_ttm_quoted"), div(f.m("net_income"), f.shares)
    ratio = div(f.shares, f.m("shares"))
    consistent = ok(quoted, own) and abs(own) > 1e-9 and 0.8 <= quoted / own <= 1.25
    if ok(ratio) and not 0.8 <= ratio <= 1.25 and not consistent:
        f.capital_mismatch = True
        f.flags.append("Share count differs sharply from the last accounts (merger or multi-class "
                       "structure), so company-level valuation methods are switched off")
    elif ok(quoted, own) and abs(quoted) > 0.05 and abs(own) > 0.05 \
            and not 0.6 <= quoted / own <= 1.67:
        f.flags.append("Quoted EPS and reported profit per share disagree; treat P/E with care")
    if f.as_of:
        age = (datetime.now().date() - datetime.fromisoformat(f.as_of).date()).days
        if age > 400:
            f.flags.append(f"Latest accounts are {age // 30} months old")
    if len(f.annual) < 3:
        f.flags.append("Fewer than three annual reports available")
    if not ok(f.e("eps_fwd")):
        f.flags.append("No analyst earnings forecast")
