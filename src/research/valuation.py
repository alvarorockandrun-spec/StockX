"""What is the business worth?  Several independent methods, then one range.

No single valuation method is reliable on its own, so each company is valued
with every method that suits its type and the results are blended:

============================  =================================================
Profit DCF                    Operating profit after tax, grown and discounted;
                              growth must be paid for at the company's return on
                              capital (value-driver formula).
Cash-flow DCF                 Reported free cash flow after stock pay.
Excess returns                Banks/insurers: book value plus the profit earned
                              above the cost of equity.
Dividend discount             Utilities, REITs and high-payout companies.
Warranted multiples           What the market pays *today* for companies with the
                              same growth, returns, size and sector.
Own history                   The multiple investors usually paid for this stock.
============================  =================================================

Wide disagreement between methods is information: it widens the fair-value
range and lowers the stated confidence rather than being averaged away.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

import numpy as np
import pandas as pd

from .fundamentals import (BALANCE_SHEET_KINDS, NAN, Fundamentals, div, first, ok, tax_rate)
from .rates import MarketRates

METHOD_LABELS = {
    "dcf": "Future profit (DCF)", "fcf": "Future cash flow (DCF)", "excess": "Book value and returns",
    "ddm": "Future dividends", "pe": "Peers' P/E", "ev_ebitda": "Peers' EV/EBITDA",
    "ev_sales": "Peers' EV/sales", "pb": "Peers' price to book", "p_ffo": "Peers' P/FFO",
    "history": "Its own usual multiple",
}
METHOD_FAMILY = {"dcf": "Intrinsic", "fcf": "Intrinsic", "excess": "Intrinsic", "ddm": "Intrinsic",
                 "pe": "Relative", "ev_ebitda": "Relative", "ev_sales": "Relative", "pb": "Relative",
                 "p_ffo": "Relative", "history": "History"}


# ══════════════════════════════════════════════════════════════════════════
#  Cost of capital and growth
# ══════════════════════════════════════════════════════════════════════════
@dataclass
class CostOfCapital:
    risk_free: float
    premium: float
    beta: float
    equity: float
    debt: float
    wacc: float
    equity_weight: float


# Extra return investors demand where shareholder rights or capital flows are weaker.
COUNTRY_PREMIUM = {"China": 0.030, "Hong Kong": 0.020, "Argentina": 0.050, "Uruguay": 0.020,
                   "Brazil": 0.025, "Mexico": 0.015, "India": 0.015, "Peru": 0.010}


def cost_of_capital(f: Fundamentals, rates: MarketRates, vc) -> CostOfCapital:
    rf = rates.risk_free.get(f.currency, rates.risk_free["USD"])
    erp = rates.equity_premium.get(f.currency, rates.equity_premium["USD"])
    raw = f.beta if ok(f.beta) else 1.0
    beta = float(np.clip(0.67 * raw + 0.33, vc.beta_min, vc.beta_max))   # Blume adjustment
    equity = rf + beta * erp + COUNTRY_PREMIUM.get(f.country, 0.0)
    tax = tax_rate(f)
    debt = first(f.m("debt"), 0.0)
    cost_debt = div(abs(first(f.m("interest_expense"), NAN)), debt) if debt > 0 else NAN
    cost_debt = float(np.clip(first(cost_debt, rf + 0.015), rf + 0.005, rf + 0.05))
    mcap = first(f.market_cap, 0.0)
    owed = max(first(f.m("net_debt"), debt), 0.0)            # borrowings covered by cash do not make capital cheaper
    weight = mcap / (mcap + owed) if mcap + owed > 0 else 1.0
    wacc = weight * equity + (1 - weight) * cost_debt * (1 - tax)
    floor = max(float(vc.wacc_min), rf + 0.025)
    return CostOfCapital(rf, erp, beta, equity, cost_debt,
                         float(np.clip(wacc, floor, vc.wacc_max)), weight)


def market_beta(weekly: pd.DataFrame, ticker: str, index: str, weeks: int = 156) -> float:
    """Beta of weekly returns against the company's home index."""
    if ticker not in weekly or index not in weekly:
        return NAN
    pair = weekly[[ticker, index]].dropna().iloc[-weeks:].to_numpy()
    if len(pair) < 52:
        return NAN
    pair = np.clip(pair, *np.quantile(pair, [0.01, 0.99], axis=0))
    cov = np.cov(pair.T)
    return float(cov[0, 1] / cov[1, 1]) if cov[1, 1] > 0 else NAN


GROWTH_YEARS = 5      # the starting rate is held this long: past growth told as much about year 5 as about year 1


@dataclass
class GrowthView:
    start: float                       # growth used for the first five years
    terminal: float
    sources: dict[str, float] = field(default_factory=dict)

    def path(self, years: int = 10, hold: int = GROWTH_YEARS) -> np.ndarray:
        """Hold the starting rate, then fade linearly to the terminal rate."""
        fade = np.linspace(self.start, self.terminal, years - hold + 1)[1:]
        return np.concatenate([np.full(hold, self.start), fade])

    @property
    def average(self) -> float:
        return float(np.prod(1 + self.path()) ** (1 / 10) - 1)


def _weighted(parts: list[tuple[float, float]]) -> float:
    valid = [(v, w) for v, w in parts if ok(v) and w > 0]
    total = sum(w for _, w in valid)
    return sum(v * w for v, w in valid) / total if total else NAN


def growth_view(f: Fundamentals, rates: MarketRates, vc) -> GrowthView:
    """Growth per year for the next five years.

    Calibrated on what sales really did after 8,000 past annual reports
    (2011-2025, see ``inputs`` in data/model_validation.json).  Fast growers slowed
    sharply and shrinking companies mostly recovered: only about a quarter of
    past growth carried on, and falling sales said nothing about later years.
    Forecasts speak for the next year or two, so they count for a third.
    """
    clip = lambda v, lo, hi: float(np.clip(v, lo, hi)) if ok(v) else NAN          # noqa: E731
    gc = vc.growth
    next_rev, cur_rev = clip(f.e("rev_next_growth"), -0.15, 0.60), clip(f.e("rev_cur_growth"), -0.15, 0.60)
    history, issued = f.r("revenue_cagr"), f.r("share_change")
    if ok(history, issued) and issued > 0:      # growth paid for with new shares is not growth for today's owners
        history = (1 + history) / (1 + min(issued, 0.15)) - 1
    history = clip(history, -0.10, 0.40)
    normal = float(gc.normal.get(f.currency, gc.normal.USD))
    lasting = normal + float(gc.carry) * max(first(history, 0.04), 0.0)
    sales = _weighted([(next_rev, 0.70), (cur_rev, 0.30)])
    # An EPS rebound from a tiny base says little about lasting growth.
    meaningful = ok(f.e("eps_cur"), f.price) and f.e("eps_cur") > 0.012 * f.price
    eps = clip(f.e("eps_next_growth"), -0.20, 0.45) if meaningful else NAN
    profit = _weighted([(sales, 0.65), (eps, 0.35)])
    blended = _weighted([(profit, float(gc.forecast_weight)), (lasting, 1 - float(gc.forecast_weight))])
    rf = rates.risk_free.get(f.currency, 0.04)
    terminal = min(rates.terminal_growth.get(f.currency, 0.025), max(rf - 0.005, 0.01))
    return GrowthView(float(np.clip(blended, gc.min, gc.max)), terminal,
                      {"Analysts: next-year sales": next_rev, "Analysts: this-year sales": cur_rev,
                       "Analysts: next-year EPS": eps, "Sales record (per year)": history,
                       "What usually lasts": lasting})


# ══════════════════════════════════════════════════════════════════════════
#  Intrinsic models
# ══════════════════════════════════════════════════════════════════════════
@dataclass(frozen=True)
class DcfInputs:
    profit: float                      # year-1 after-tax operating profit (or FCF)
    growth: float
    terminal_growth: float
    discount: float
    roic: float                        # return earned on new investment
    claims: float                      # net debt + minorities + preferred
    shares: float
    years: int = 10
    hold: int = GROWTH_YEARS
    pays_for_growth: bool = True       # False when the input is already free cash flow


@dataclass
class DcfResult:
    per_share: float
    enterprise: float
    terminal_share: float              # share of value that sits beyond year 10
    flows: np.ndarray
    present: np.ndarray
    profits: np.ndarray


def run_dcf(x: DcfInputs) -> DcfResult:
    growth = GrowthView(x.growth, x.terminal_growth).path(x.years, x.hold)
    # Growth in year t applies between year t and t+1; profit is the year-1 figure.
    profits = x.profit * np.concatenate([[1.0], np.cumprod(1 + growth[1:])])
    late_return = max(x.discount + 0.3 * max(x.roic - x.discount, 0.0), x.terminal_growth + 0.02)
    returns = np.linspace(max(x.roic, x.discount * 0.8), late_return, x.years)
    reinvest = (np.clip(growth / returns, -0.5, 0.85) if x.pays_for_growth else np.zeros(x.years))
    flows = profits * (1 - reinvest)
    factors = (1 + x.discount) ** -(np.arange(1, x.years + 1) - 0.5)
    present = flows * factors
    last = profits[-1] * (1 + x.terminal_growth)
    keep = 1 - (x.terminal_growth / late_return if x.pays_for_growth else 0.0)
    spread = max(x.discount - x.terminal_growth, 0.015)
    terminal = last * keep / spread * factors[-1]
    enterprise = float(present.sum() + terminal)
    return DcfResult((enterprise - x.claims) / x.shares if x.shares > 0 else NAN, enterprise,
                     terminal / enterprise if enterprise > 0 else NAN, flows, present, profits)


def cycle_factor(f: Fundamentals) -> float:
    """Scale today's profit part-way to a normal year for cyclical companies.

    A low multiple on peak profits is the classic trap in semiconductors,
    commodities and airlines; a high multiple on trough profits is its mirror.
    """
    margin, usual = f.r("operating_margin"), f.r("operating_margin_avg")
    if f.kind != "cyclical" or not ok(margin, usual) or margin <= 0.01 or usual <= 0:
        return 1.0
    return float(np.clip(0.4 + 0.6 * usual / margin, 0.45, 1.30))


def equity_claims(f: Fundamentals) -> float:
    """What must be paid before shareholders: net debt, minorities, preferred."""
    net_debt = first(f.m("net_debt"), 0.0)
    if f.sector == "Financial Services":       # that cash belongs to clients, not shareholders
        net_debt = max(net_debt, 0.0)
    return (net_debt + max(first(f.m("minority"), 0.0), 0.0)
            + max(first(f.m("preferred"), 0.0), 0.0))


MARGIN_CARRY = {"cyclical": 0.40, "utility": 0.50}     # share of today's margin that lasts; the rest is the usual one


def normal_operating_profit(f: Fundamentals) -> float:
    """After-tax operating profit one year out, on margins part-way to the company's usual ones."""
    tax = tax_rate(f)
    revenue, income = f.m("revenue"), f.m("operating_income") + first(f.m("amort_acquired"), 0.0)
    margin, usual = div(income, revenue), f.r("operating_margin_avg")
    if ok(margin, usual):
        today = MARGIN_CARRY.get(f.kind, 0.65)
        margin = today * margin + (1 - today) * usual
    trailing = margin * revenue * (1 - tax) if ok(margin, revenue) else NAN
    forecast = NAN
    if ok(f.r("eps_fwd_adj"), f.shares) and first(f.e("eps_next_n"), f.analyst.get("n", 0.0), 0.0) >= 2:
        interest = abs(first(f.m("interest_expense"), 0.0)) * (1 - tax)
        forecast = f.r("eps_fwd_adj") * cycle_factor(f) * f.shares + interest
    if ok(trailing) and trailing > 0:
        if ok(forecast):
            return 0.5 * trailing * 1.04 + 0.5 * float(np.clip(forecast, 0.4 * trailing, 2.5 * trailing))
        return trailing * 1.04
    return 0.75 * forecast if ok(forecast) and forecast > 0 else NAN


def dcf_inputs(f: Fundamentals, cc: CostOfCapital, g: GrowthView) -> DcfInputs | None:
    profit = normal_operating_profit(f)
    if not ok(profit, f.shares) or profit <= 0 or f.shares <= 0:
        return None
    roic = float(np.clip(first(div(profit, f.r("capital")), 0.12), cc.wacc * 0.8, 0.45))
    return DcfInputs(profit, g.start, g.terminal, cc.wacc, roic, equity_claims(f), f.shares)


def fcf_inputs(f: Fundamentals, cc: CostOfCapital, g: GrowthView) -> DcfInputs | None:
    margin, usual, revenue = f.r("fcf_margin"), f.r("fcf_margin_avg"), f.m("revenue")
    typical = _weighted([(margin, 0.5), (usual, 0.5)])
    if not ok(typical, revenue, f.shares) or f.shares <= 0:
        return None
    interest = abs(first(f.m("interest_expense"), 0.0)) * (1 - tax_rate(f))
    flow = typical * revenue - first(f.m("sbc"), 0.0) + interest
    if flow <= 0.01 * revenue:
        return None
    return DcfInputs(flow * (1 + 0.5 * g.start), g.start, g.terminal, cc.wacc, 0.2, equity_claims(f),
                     f.shares, pays_for_growth=False)


NORMAL_ROE = 0.10                                        # what returns on equity drifted back to
ROE_CARRY = {"bank": 0.30, "insurer": 0.50}              # share of the difference still there five years later


def excess_return_value(book: float, roe: float, cost: float, payout: float, carry: float = 0.50,
                        years: int = 10, persistence: float = 0.90) -> float:
    """Book value per share plus the discounted profit above the cost of equity.

    Returns on equity drift back to normal within five years, as they did for
    US banks and insurers since 2011; today's return is not assumed to last.
    """
    if not ok(book, roe, cost) or book <= 0:
        return NAN
    long_run = NORMAL_ROE + carry * (roe - NORMAL_ROE)
    value, balance, factor = book, book, 1.0
    residual = 0.0
    for r in np.concatenate([np.linspace(roe, long_run, 5), np.full(years - 5, long_run)]):
        factor /= 1 + cost
        residual = (r - cost) * balance
        value += residual * factor
        balance *= 1 + float(np.clip(r * (1 - payout), 0.0, 0.10))
    return value + residual * persistence / (1 + cost - persistence) * factor


@dataclass
class DividendInputs:
    dps: float
    cost: float
    growth: float
    terminal: float

    def implied_growth(self, price: float, half_life: float = 4.0) -> float:
        """Starting dividend growth at which the dividend model equals the price."""
        needed = price * (self.cost - self.terminal) / self.dps
        return self.terminal + (needed - 1 - self.terminal) / half_life


def dividend_value(dps: float, cost: float, growth: float, terminal: float,
                   half_life: float = 4.0) -> float:
    """H-model: growth glides from *growth* to *terminal* over 2×half_life years."""
    if not ok(dps, cost) or dps <= 0 or cost <= terminal + 0.01:
        return NAN
    return dps * ((1 + terminal) + half_life * (growth - terminal)) / (cost - terminal)


# ══════════════════════════════════════════════════════════════════════════
#  Warranted multiples: what the market pays for similar economics
# ══════════════════════════════════════════════════════════════════════════
SECTORS = ("Technology", "Industrials", "Financial Services", "Healthcare", "Consumer Cyclical",
           "Utilities", "Real Estate", "Consumer Defensive", "Communication Services", "Energy",
           "Basic Materials")


def _features(f: Fundamentals, g: GrowthView, multiple: str) -> dict[str, float]:
    """Drivers per multiple: each one is what theory says should move it."""
    base = {"growth": g.start,
            "size": float(np.clip(math.log10(f.market_cap) - 10.5, -1.5, 2.5)) if ok(f.market_cap) and f.market_cap > 0 else 0.0,
            "beta": float(np.clip(first(f.beta, 1.0), 0.2, 2.2)) - 1.0,
            "spain": 1.0 if f.currency == "EUR" else 0.0}
    squash = lambda v, hi: float(np.clip(first(v, 0.0), -0.1, hi))                    # noqa: E731
    if multiple == "pe":
        base["returns"] = math.sqrt(max(squash(f.r("roic") if f.kind not in BALANCE_SHEET_KINDS
                                                else f.r("roe"), 0.5), 0.0))
        base["margin"] = squash(f.r("net_margin"), 0.4)
        base["leverage"] = float(np.clip(first(f.r("net_debt_ebitda"), 1.0), -2, 6))
    elif multiple == "ev_ebitda":
        base["returns"] = math.sqrt(max(squash(f.r("roic"), 0.5), 0.0))
        base["capex"] = float(np.clip(first(div(-f.m("capex"), f.m("ebitda")), 0.3), 0, 1.2))
        base["margin"] = squash(f.r("ebitda_margin"), 0.7)
    elif multiple == "ev_sales":
        base["margin"] = squash(f.r("operating_margin"), 0.5)
        base["gross"] = squash(f.r("gross_margin"), 0.9)
        base["cash"] = squash(f.r("fcf_margin"), 0.4)
    elif multiple == "pb":
        base["returns"] = float(np.clip(first(forward_roe(f), 0.10), 0.0, 0.4))
        base["bank"] = 1.0 if f.kind == "bank" else 0.0
    elif multiple == "p_ffo":
        base["leverage"] = float(np.clip(first(f.r("net_debt_ebitda"), 5.0), 0, 12))
    return base


def forward_roe(f: Fundamentals) -> float:
    return _weighted([(div(f.r("eps_fwd_adj"), f.r("equity_ps")), 0.5),
                      (div(f.r("eps_norm"), f.r("equity_ps")), 0.5)])


_MULTIPLE_SPEC = {           # metric → (ratio key, plausible range, kinds)
    "pe": ("pe_fwd_adj", (3, 120), None),
    "ev_ebitda": ("ev_ebitda", (2, 80), {"standard", "cyclical", "utility"}),
    "ev_sales": ("ev_sales", (0.1, 40), {"standard", "cyclical"}),
    "pb": ("pb", (0.2, 12), BALANCE_SHEET_KINDS),
    "p_ffo": ("p_ffo", (3, 60), {"reit"}),
}


_UNITS = {"pe": "forward earnings", "ev_ebitda": "EBITDA", "ev_sales": "sales", "pb": "book value",
          "p_ffo": "funds from operations"}


@dataclass
class WarrantedModel:
    columns: list[str]
    means: np.ndarray
    scales: np.ndarray
    coef: np.ndarray
    intercept: float
    lo: float
    hi: float
    r2: float
    n: int
    effects: dict[str, float] = field(default_factory=dict)
    residuals: dict[str, tuple[str, float]] = field(default_factory=dict)  # ticker → (industry, gap)

    def industry_effect(self, industry: str, ticker: str) -> tuple[float, int]:
        """How its direct peers (never itself) trade against the general rule."""
        peers = [gap for t, (name, gap) in self.residuals.items() if name == industry and t != ticker]
        if len(peers) < 2:
            return 0.0, len(peers)
        return float(np.median(peers)) * len(peers) / (len(peers) + 3.0), len(peers)

    def predict(self, feats: dict[str, float], f: Fundamentals) -> float:
        row = np.array([feats.get(c, 1.0 if c == f"sector:{f.sector}" else 0.0) for c in self.columns])
        rule = self.intercept + float(((row - self.means) / self.scales) @ self.coef)
        value = math.exp(rule + self.industry_effect(f.industry, f.ticker)[0])
        return float(np.clip(value, self.lo, self.hi))


def fit_warranted(companies: dict[str, tuple[Fundamentals, GrowthView]],
                  ridge: float = 6.0) -> dict[str, WarrantedModel]:
    """Robust ridge regression of log multiples on their economic drivers."""
    models: dict[str, WarrantedModel] = {}
    for multiple, (key, (lo, hi), kinds) in _MULTIPLE_SPEC.items():
        rows, target, names = [], [], []
        for f, g in companies.values():
            value = f.r(key)
            if multiple in ("pe", "ev_ebitda") and ok(value):
                value /= cycle_factor(f)            # multiple of a normal year's profit
            if (kinds and f.kind not in kinds) or f.capital_mismatch or not ok(value) or not lo <= value <= hi:
                continue
            feats = _features(f, g, multiple)
            if kinds is None or len(kinds) > 1 and multiple != "pb":
                feats.update({f"sector:{s}": float(f.sector == s) for s in SECTORS})
            rows.append(feats)
            names.append((f.ticker, f.industry))
            target.append(math.log(value))
        if len(rows) < 15:
            continue
        X = pd.DataFrame(rows).fillna(0.0)
        X = X.loc[:, X.std() > 1e-9]
        y = np.array(target)
        means, scales = X.mean().to_numpy(), X.std().to_numpy()
        Z = (X.to_numpy() - means) / scales
        weights = np.ones(len(y))
        coef, intercept = np.zeros(Z.shape[1]), float(y.mean())
        for _ in range(12):                                   # Huber re-weighting
            W = weights[:, None]
            centre = np.average(Z, axis=0, weights=weights)
            intercept0 = np.average(y, weights=weights)
            A = ((Z - centre) * W).T @ (Z - centre) + ridge * np.eye(Z.shape[1])
            coef = np.linalg.solve(A, ((Z - centre) * W).T @ (y - intercept0))
            intercept = float(intercept0 - centre @ coef)
            resid = y - (intercept + Z @ coef)
            scale = 1.4826 * np.median(np.abs(resid - np.median(resid))) + 1e-9
            weights = np.minimum(1.0, 1.345 * scale / np.maximum(np.abs(resid), 1e-9))
        fitted = intercept + Z @ coef
        r2 = 1 - ((y - fitted) ** 2).sum() / ((y - y.mean()) ** 2).sum()
        models[multiple] = WarrantedModel(list(X.columns), means, scales, coef, intercept,
                                          float(np.exp(np.quantile(y, 0.02))),
                                          float(np.exp(np.quantile(y, 0.98))), float(r2), len(y),
                                          dict(zip(X.columns, coef)),
                                          {t: (i, float(gap)) for (t, i), gap in zip(names, y - fitted)})
    return models


# ══════════════════════════════════════════════════════════════════════════
#  Own history
# ══════════════════════════════════════════════════════════════════════════
@dataclass
class MultipleHistory:
    label: str = ""
    per_year: list[tuple[str, float]] = field(default_factory=list)
    typical: float = NAN
    current: float = NAN
    value: float = NAN


def multiple_history(f: Fundamentals, closes: pd.Series) -> MultipleHistory:
    """The multiple investors paid in the year after each annual report."""
    out = MultipleHistory()
    if f.annual.empty or closes is None or len(closes) < 250:
        return out
    reit = f.kind == "reit"
    per_unit = f.annual["net_income_norm"] + (f.annual["da"].fillna(0.0) if reit else 0.0)
    scale = div(f.shares, f.m("shares"))          # puts old share counts on today's basis
    earnings = per_unit / (f.annual["shares"] * scale) if ok(scale) else per_unit / f.shares
    now_eps, label = (f.r("ffo_ps"), "Price / FFO") if reit else (f.r("eps_norm"), "Price / earnings")
    out.label, out.current = label, div(f.price, now_eps) if ok(now_eps) and now_eps > 0 else NAN
    income_yield = float(np.clip(first(f.r("div_yield"), 0.0), 0.0, 0.10))
    today = closes.index[-1]
    for when, eps in earnings.dropna().items():
        window = closes[(closes.index >= when + pd.Timedelta(days=60))
                        & (closes.index < when + pd.Timedelta(days=425))]
        if len(window) < 60 or eps <= 0:
            continue
        # Stored closes are dividend-adjusted; undo that approximately.
        years_ago = (today - window.index.mean()).days / 365.25
        multiple = float(window.mean()) * math.exp(income_yield * years_ago) / eps
        if 2 < multiple < 90:
            out.per_year.append((when.strftime("%Y"), multiple))
    if len(out.per_year) >= 2 and ok(now_eps) and now_eps > 0:
        out.typical = float(np.median([m for _, m in out.per_year]))
        out.value = out.typical * now_eps
    return out


# ══════════════════════════════════════════════════════════════════════════
#  Putting it together
# ══════════════════════════════════════════════════════════════════════════
@dataclass
class Method:
    key: str
    value: float
    weight: float
    note: str

    @property
    def label(self) -> str:
        return METHOD_LABELS[self.key]

    @property
    def family(self) -> str:
        return METHOD_FAMILY[self.key]


@dataclass
class Valuation:
    fair_value: float = NAN
    low: float = NAN
    high: float = NAN
    upside: float = NAN                # fair value / price − 1
    spread: float = NAN                # log-uncertainty of the fair value
    verdict: str = "Not enough data"
    confidence: str = "Low"
    confidence_score: float = 0.0
    confidence_reasons: list[str] = field(default_factory=list)
    buy_below: float = NAN
    methods: list[Method] = field(default_factory=list)
    intrinsic: float = NAN
    relative: float = NAN
    cost: CostOfCapital | None = None
    growth: GrowthView | None = None
    inputs: DcfInputs | None = None
    dcf: DcfResult | None = None
    implied_growth: float = NAN        # average profit growth the price needs
    dividend: DividendInputs | None = None
    history: MultipleHistory = field(default_factory=MultipleHistory)
    warranted: dict[str, float] = field(default_factory=dict)

    @property
    def available(self) -> bool:
        return ok(self.fair_value)


VERDICTS = ("Undervalued", "Slightly undervalued", "Fairly valued", "Slightly overvalued", "Overvalued")


def verdict_for(upside: float, spread: float) -> str:
    """Grade the gap relative to how uncertain the fair value itself is."""
    if not ok(upside, spread):
        return "Not enough data"
    gap = math.log(max(1 + upside, 0.02))
    score = gap / max(spread, 0.12)
    if gap > 0.15 and score > 0.80:
        return VERDICTS[0]
    if gap > 0.08 and score > 0.35:
        return VERDICTS[1]
    if gap < -0.18 and score < -0.80:
        return VERDICTS[4]
    if gap < -0.09 and score < -0.35:
        return VERDICTS[3]
    return VERDICTS[2]


def _blend(methods: list[Method]) -> tuple[float, float]:
    """Weighted mean of logs; a method far from the others counts for less."""
    logs = np.array([math.log(m.value) for m in methods])
    weights = np.array([m.weight for m in methods], dtype=float)
    order = np.argsort(logs)
    cum = np.cumsum(weights[order]) / weights.sum()
    median = logs[order][np.searchsorted(cum, 0.5)]
    trust = weights * np.minimum(1.0, 0.35 / np.maximum(np.abs(logs - median), 1e-9))
    centre = float(np.average(logs, weights=trust))
    var = float(np.average((logs - centre) ** 2, weights=weights))
    for m, w in zip(methods, trust / trust.sum()):
        m.weight = float(w)
    return centre, math.sqrt(var)


def implied_growth(inputs: DcfInputs, price: float) -> float:
    """Average 10-year profit growth that would justify today's price."""
    target = lambda g: run_dcf(replace(inputs, growth=g)).per_share - price            # noqa: E731
    lo, hi = -0.25, 0.60
    if not ok(price) or target(lo) > 0 or target(hi) < 0:
        return NAN
    for _ in range(40):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if target(mid) < 0 else (lo, mid)
    return GrowthView((lo + hi) / 2, inputs.terminal_growth).average


def value_company(f: Fundamentals, g: GrowthView, models: dict[str, WarrantedModel],
                  closes: pd.Series, rates: MarketRates, vc) -> Valuation:
    v = Valuation(growth=g)
    if not ok(f.price, f.shares, f.market_cap) or f.price <= 0:
        return v
    v.cost = cc = cost_of_capital(f, rates, vc)
    weights = {k: float(w) for k, w in (vc.weights.get(f.kind) or vc.weights.standard).items()}
    found: dict[str, tuple[float, str]] = {}
    per_share_only = f.capital_mismatch

    # ── intrinsic ────────────────────────────────────────────────────────
    if f.kind not in (*BALANCE_SHEET_KINDS, "reit") and not per_share_only:
        v.inputs = dcf_inputs(f, cc, g)
        if v.inputs:
            v.dcf = run_dcf(v.inputs)
            v.implied_growth = implied_growth(v.inputs, f.price)
            found["dcf"] = (v.dcf.per_share,
                            f"Growth {g.start:.1%} for five years, fading to {g.terminal:.1%}, discounted at {cc.wacc:.1%}")
        cash = fcf_inputs(f, cc, g)
        if cash:
            found["fcf"] = (run_dcf(cash).per_share,
                            "Typical free cash flow after stock pay, same growth and discount rate")
    if f.kind in BALANCE_SHEET_KINDS and not per_share_only:
        roe = float(np.clip(first(forward_roe(f), f.r("roe"), 0.08), -0.05, 0.35))
        payout = float(np.clip(first(f.r("payout"), 0.4), 0.0, 0.95))
        found["excess"] = (excess_return_value(f.r("equity_ps"), roe, cc.equity, payout, ROE_CARRY.get(f.kind, 0.50)),
                           f"Return on equity {roe:.1%} against a {cc.equity:.1%} cost of equity")
    payer = ok(f.r("dps")) and f.r("div_yield") > 0.015
    cover = div(f.r("dps"), f.r("ffo_ps")) if f.kind == "reit" else first(
        div(f.r("dps"), f.r("eps_fwd_adj")), f.r("payout"))
    if payer and ok(cover) and cover <= 1.1 and (f.kind in ("utility", "reit") or cover >= 0.45):
        grow = float(np.clip(min(g.start, 0.08), -0.02, 0.08))
        v.dividend = DividendInputs(f.r("dps"), cc.equity, grow, g.terminal)
        found["ddm"] = (dividend_value(f.r("dps"), cc.equity, grow, g.terminal),
                        f"Dividend {f.r('dps'):.2f}, growing {grow:.1%} then {g.terminal:.1%}")

    # ── relative ─────────────────────────────────────────────────────────
    claims, cycle = equity_claims(f), cycle_factor(f)
    per = {"pe": f.r("eps_fwd_adj") * cycle, "pb": f.r("equity_ps"), "p_ffo": f.r("ffo_ps")}
    totals = {"ev_ebitda": f.m("ebitda") * cycle, "ev_sales": f.m("revenue")}
    for key, model in models.items():
        kinds = _MULTIPLE_SPEC[key][2]
        if (kinds and f.kind not in kinds) or (per_share_only and key != "pe"):
            continue
        multiple = model.predict(_features(f, g, key), f)
        v.warranted[key] = multiple
        note = (f"The market pays about {multiple:.1f}× {_UNITS[key]} for companies with similar growth, "
                "profitability, size and industry")
        if key in per and ok(per[key]) and per[key] > 0:
            found[key] = (multiple * per[key], note)
        elif key in totals and ok(totals[key]) and totals[key] > 0:
            found[key] = ((multiple * totals[key] - claims) / f.shares, note)

    # ── own history ──────────────────────────────────────────────────────
    v.history = multiple_history(f, closes)
    if ok(v.history.value) and not per_share_only:
        found["history"] = (v.history.value * cycle, f"Investors usually paid {v.history.typical:.1f}× "
                                             f"{'FFO' if f.kind == 'reit' else 'earnings'}")

    methods = []
    for key, (value, note) in found.items():
        weight = weights.get(key, 0.0)
        if ok(value) and weight > 0 and value > 0.08 * f.price:
            methods.append(Method(key, float(min(value, 6 * f.price)), weight, note))
        elif ok(value) and weight > 0:
            v.confidence_reasons.append(f"{METHOD_LABELS[key]} gives almost no equity value "
                                        "(debt outweighs the business on this method)")
    if not methods:
        return v
    centre, dispersion = _blend(methods)
    v.methods = sorted(methods, key=lambda m: -m.weight)
    v.fair_value = math.exp(centre)
    floor = {"utility": 0.13, "reit": 0.15, "bank": 0.17, "insurer": 0.17}.get(f.kind, 0.18)
    if f.kind == "cyclical":
        floor = 0.24
    v.spread = math.sqrt(dispersion ** 2 + floor ** 2) * (1.25 if len(methods) < 3 else 1.0)
    v.low, v.high = v.fair_value * math.exp(-v.spread), v.fair_value * math.exp(v.spread)
    v.upside = v.fair_value / f.price - 1
    v.verdict = verdict_for(v.upside, v.spread)
    v.buy_below = v.fair_value * (1 - float(vc.margin_of_safety))
    for family, attr in (("Intrinsic", "intrinsic"), ("Relative", "relative")):
        group = [m for m in methods if m.family == family]
        if group:
            setattr(v, attr, float(np.exp(np.average([math.log(m.value) for m in group],
                                                     weights=[m.weight for m in group]))))
    _grade_confidence(f, v, dispersion)
    return v


def _grade_confidence(f: Fundamentals, v: Valuation, dispersion: float) -> None:
    score, why = 100.0, v.confidence_reasons
    if len(v.methods) < 3:
        score -= 60 if len(v.methods) == 1 else 32
        why.append(f"Only {len(v.methods)} valuation method{'s' if len(v.methods) != 1 else ''} could be applied")
    score -= float(np.clip((dispersion - 0.12) * 130, 0, 45))
    if dispersion > 0.35:
        why.append("The methods disagree widely with each other")
    elif dispersion < 0.16 and len(v.methods) >= 4:
        why.append("Independent methods agree closely")
    if not f.r("eps_norm") > 0:
        score -= 25
        why.append("The company is not currently profitable")
    if f.kind not in (*BALANCE_SHEET_KINDS, "reit", "utility") and ok(f.market_cap):
        claims = equity_claims(f)
        if claims > 1.2 * f.market_cap:
            score -= 12
            why.append("Debt is larger than the value of the shares, so a small change in the business is a large change for shareholders")
    if f.kind == "cyclical":
        score -= 10
        why.append("Profits are cyclical, so any single year can mislead")
        cycle = cycle_factor(f)
        if cycle < 0.85:
            score -= 8
            why.append("Margins are well above their usual level, so profits were scaled down "
                       f"to {cycle:.0%} of today's")
        elif cycle > 1.15:
            why.append("Margins are below their usual level, so profits were scaled up "
                       f"to {cycle:.0%} of today's")
    if first(f.e("rev_next_growth"), 0.0) > 0.32:
        score -= 12
        why.append("Growth forecasts exceed what the model is willing to assume")
    if f.country in COUNTRY_PREMIUM:
        score -= 12
        why.append(f"Shares of companies based in {f.country} often trade at a lasting discount")
    if f.capital_mismatch:
        score -= 30
        why.append("A merger or unusual share structure distorts the accounts")
    if len(f.annual) < 3:
        score -= 15
        why.append("Short financial record")
    if max(first(f.e("eps_next_n"), 0.0), first(f.analyst.get("n"), 0.0)) < 4:
        score -= 10
        why.append("Few analysts publish forecasts")
    low, high = f.analyst.get("low", NAN), f.analyst.get("high", NAN)
    if ok(low, high) and first(f.analyst.get("n"), 0.0) >= 4 and (
            v.fair_value < 0.70 * low or v.fair_value > 1.45 * high):
        score -= 25
        why.append("The estimate falls far outside every analyst's target, so something important may not "
                   "show in the accounts (unconsolidated stakes, a new product, a legal risk)")
    elif ok(low, high) and first(f.analyst.get("n"), 0.0) >= 4 and not low <= v.fair_value <= high:
        score -= 14
        side = "below the lowest" if v.fair_value < low else "above the highest"
        why.append(f"The estimate is {side} analyst target, so it is a minority view")
    gap = abs(math.log(v.fair_value / f.price))
    if gap > 0.45:
        score -= min((gap - 0.45) * 70, 35)
        why.append("The gap is unusually large. That more often means the model misses something than that everyone else does")
    vol = f.r("margin_volatility")
    if ok(vol) and vol > 0.08:
        score -= 8
        why.append("Profit margins have been unstable")
    v.confidence_score = float(np.clip(score, 5, 100))
    v.confidence = "High" if score >= 70 else "Medium" if score >= 45 else "Low"
    if not why:
        why.append("Good data coverage and a normal spread between methods")


def sensitivity(inputs: DcfInputs, growths: list[float], discounts: list[float]) -> pd.DataFrame:
    """Fair value per share for a grid of growth and discount rates."""
    return pd.DataFrame({d: [run_dcf(replace(inputs, growth=g, discount=d)).per_share for g in growths]
                         for d in discounts}, index=growths)
