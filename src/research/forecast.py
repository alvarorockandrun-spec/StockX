"""Price forecasts: a probability range, plus business scenarios.

The statistical range answers "where could the price be?".  Its centre is the
return investors should expect for the risk taken, adjusted for a *partial*
closing of the gap between price and fair value (gaps close slowly, and some
never do).  Its width comes from how much the share actually moves.

The scenarios answer "what would have to happen?": profit growth and the
multiple investors pay, for a bear, base and bull case three years out.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .fmt import price as price_text
from .fundamentals import NAN, Fundamentals, first, ok
from .trend import PriceTrend
from .valuation import Valuation

Z = {"p10": -1.2816, "p25": -0.6745, "p50": 0.0, "p75": 0.6745, "p90": 1.2816}
CONFIDENCE_PULL = {"High": 1.0, "Medium": 0.75, "Low": 0.45}


@dataclass
class Horizon:
    label: str
    years: float
    p10: float
    p25: float
    p50: float
    p75: float
    p90: float
    prob_up: float
    total_return: float                # expected annual return including dividends


@dataclass
class Scenario:
    name: str
    price: float
    annual_return: float               # including dividends
    growth: float
    eps: float
    multiple: float
    story: str


@dataclass
class Forecast:
    horizons: list[Horizon] = field(default_factory=list)
    scenarios: list[Scenario] = field(default_factory=list)
    drivers: dict[str, float] = field(default_factory=dict)   # 12-month return bridge
    volatility: float = NAN
    fan: pd.DataFrame = field(default_factory=pd.DataFrame)

    @property
    def available(self) -> bool:
        return bool(self.horizons)

    @property
    def year(self) -> Horizon | None:
        return next((h for h in self.horizons if h.years == 1), None)


def _normal_cdf(x: float) -> float:
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def forecast_volatility(t: PriceTrend, kind: str, scale: float = 1.0) -> float:
    """Blend recent and long-run volatility with a typical level for the type."""
    typical = {"utility": 0.21, "reit": 0.25, "bank": 0.28, "insurer": 0.24, "cyclical": 0.36}.get(kind, 0.29)
    parts = [(t.volatility, 0.40), (t.long_volatility, 0.35), (typical, 0.25)]
    usable = [(v, w) for v, w in parts if ok(v)]
    value = sum(v * w for v, w in usable) / sum(w for _, w in usable)
    return float(np.clip(value * scale, 0.12, 0.95))


def build_forecast(f: Fundamentals, v: Valuation, t: PriceTrend, fc) -> Forecast:
    out = Forecast()
    if not ok(f.price) or f.price <= 0 or v.cost is None:
        return out
    vol = out.volatility = forecast_volatility(t, f.kind, float(fc.volatility_scale))
    income = float(np.clip(first(f.r("div_yield"), 0.0), 0.0, 0.12))
    required = v.cost.equity
    gap = float(np.clip(math.log(v.fair_value / f.price), -0.8, 0.8)) if v.available else 0.0
    pull = float(fc.convergence) * CONFIDENCE_PULL.get(v.confidence, 0.5) if v.available else 0.0

    def centre(years: float) -> float:
        """Median log price change after *years* (dividends leave the price)."""
        closed = 1 - (1 - pull) ** years
        return years * (math.log(1 + required) - math.log(1 + income) - 0.5 * vol ** 2) + closed * gap

    for label, years in (("3 months", 0.25), ("6 months", 0.5), ("12 months", 1.0), ("3 years", 3.0),
                         ("5 years", 5.0)):
        mu, sd = centre(years), vol * math.sqrt(years)
        prices = {k: f.price * math.exp(mu + z * sd) for k, z in Z.items()}
        mean = math.exp(mu + 0.5 * sd ** 2)
        out.horizons.append(Horizon(label, years, **prices, prob_up=_normal_cdf(mu / sd),
                                    total_return=mean ** (1 / years) - 1 + income))
    out.drivers = {"Return investors require": math.exp(math.log(1 + required)) - 1,
                   "Fair-value gap closing": math.exp(pull * gap) - 1,
                   "Paid out as dividends": -income / (1 + income),
                   "Drag from volatility": math.exp(-0.5 * vol ** 2) - 1}
    months = np.arange(0, 37)
    rows = []
    for m in months:
        y = m / 12
        mu, sd = centre(y), vol * math.sqrt(y)
        rows.append({k: f.price * math.exp(mu + z * sd) for k, z in Z.items()})
    out.fan = pd.DataFrame(rows, index=months)
    out.scenarios = _scenarios(f, v, income, pull, gap)
    return out


def _scenarios(f: Fundamentals, v: Valuation, income: float, pull: float,
               gap: float) -> list[Scenario]:
    per = f.r("ffo_ps") if f.kind == "reit" else f.r("eps_fwd_adj")
    if not ok(per) or per <= 0 or v.growth is None:
        return []
    history = [m for _, m in v.history.per_year]
    swing = float(np.clip(np.std(np.log(history)) if len(history) >= 3 else 0.20, 0.14, 0.32))
    growth = v.growth.start
    step = max(0.04, 0.45 * abs(growth))
    base_multiple = f.price / per * math.exp((1 - (1 - pull) ** 3) * gap)
    unit = "FFO" if f.kind == "reit" else "earnings"
    out = []
    for name, g, stretch, story in (
            ("Bear", growth - step, -swing, "Growth disappoints and investors pay a lower multiple"),
            ("Base", growth, 0.0, "Forecasts are met and investors pay about the same multiple as today"),
            ("Bull", growth + step, swing, "Growth beats forecasts and investors pay up for it")):
        eps = per * (1 + g) ** 2
        multiple = base_multiple * math.exp(stretch)
        price = eps * multiple
        yearly = (price / f.price) ** (1 / 3) - 1 + income
        out.append(Scenario(name, price, yearly, g, eps, multiple,
                            f"{story}: {unit} of {price_text(eps, f.currency, 2)} per share at {multiple:.1f}×"))
    return out
