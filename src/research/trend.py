"""Price-trend and business-trend classification, with the evidence kept."""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .fmt import big, pct
from .fundamentals import NAN, Fundamentals, div, ok

YEAR = 252


@dataclass
class PriceTrend:
    label: str = "Not enough history"
    score: float = NAN                 # −100 (strong downtrend) … +100 (strong uptrend)
    sma50: float = NAN
    sma200: float = NAN
    vs_sma200: float = NAN
    slope200: float = NAN              # 200-day average, change over 3 months
    returns: dict[str, float] = field(default_factory=dict)
    momentum: float = NAN              # 12 months excluding the last one
    relative: dict[str, float] = field(default_factory=dict)   # vs home index
    high_52w: float = NAN
    low_52w: float = NAN
    range_position: float = NAN        # 0 = 52-week low, 1 = high
    drawdown: float = NAN              # from the highest close on record here
    volatility: float = NAN            # annualised, last year
    long_volatility: float = NAN
    channel_slope: float = NAN         # annualised log-trend over one year
    channel_fit: float = NAN           # R² of that trend line
    channel_position: float = NAN      # standard deviations from the line
    cross: str = ""                    # "golden" / "death"
    cross_date: str = ""


def annual_volatility(close: pd.Series, days: int) -> float:
    r = np.log(close).diff().dropna().iloc[-days:]
    if len(r) < 40:
        return NAN
    r = r.clip(r.quantile(0.005), r.quantile(0.995))
    return float(r.std(ddof=1) * math.sqrt(YEAR))


def trend_channel(close: pd.Series, days: int = YEAR) -> pd.DataFrame | None:
    """Log-linear trend line with a ±2 standard-deviation channel."""
    window = close.dropna().iloc[-days:]
    if len(window) < 60:
        return None
    x, y = np.arange(len(window)), np.log(window.to_numpy())
    slope, start = np.polyfit(x, y, 1)
    line = start + slope * x
    sd = float(np.std(y - line))
    out = pd.DataFrame({"mid": np.exp(line), "upper": np.exp(line + 2 * sd),
                        "lower": np.exp(line - 2 * sd)}, index=window.index)
    total = float(((y - y.mean()) ** 2).sum())
    out.attrs.update(slope=float(math.exp(slope * YEAR) - 1),
                     fit=1 - float(((y - line) ** 2).sum()) / total if total > 0 else 0.0,
                     position=(y[-1] - line[-1]) / sd if sd > 0 else 0.0)
    return out


def calendar_returns(close: pd.Series) -> dict[str, float]:
    """Change since the same day a week, a month... five years ago.

    Counting sessions instead would lose the five-year figure of US shares, which
    trade a few days less each year than the Spanish ones.
    """
    out: dict[str, float] = {}
    today, last = close.index[-1], float(close.iloc[-1])
    for label, back in (("1w", {"days": 7}), ("1m", {"months": 1}), ("3m", {"months": 3}), ("6m", {"months": 6}),
                        ("1y", {"years": 1}), ("3y", {"years": 3}), ("5y", {"years": 5})):
        day = today - pd.DateOffset(**back)
        if close.index[0] > day + pd.Timedelta(days=7):
            break
        before = close.loc[:day]
        out[label] = last / float(before.iloc[-1] if len(before) else close.iloc[0]) - 1
    return out


def price_trend(close: pd.Series, index: pd.Series | None = None) -> PriceTrend:
    t = PriceTrend()
    close = close.dropna()
    if len(close) < 60:
        return t
    last = float(close.iloc[-1])
    t.returns = calendar_returns(close)
    if len(close) > 252:
        t.momentum = float(close.iloc[-22]) / float(close.iloc[-253]) - 1
    year = close.iloc[-YEAR:]
    t.high_52w, t.low_52w = float(year.max()), float(year.min())
    t.range_position = div(last - t.low_52w, t.high_52w - t.low_52w)
    t.drawdown = last / float(close.max()) - 1
    t.volatility, t.long_volatility = annual_volatility(close, YEAR), annual_volatility(close, 5 * YEAR)
    if index is not None and len(index):
        both = pd.concat([close, index], axis=1, join="inner").dropna()
        for label, days in (("3m", 63), ("6m", 126), ("1y", 252)):
            if len(both) > days:
                a, b = (both.iloc[-1] / both.iloc[-1 - days] - 1).tolist()
                t.relative[label] = a - b
    channel = trend_channel(close)
    if channel is not None:
        t.channel_slope, t.channel_fit = channel.attrs["slope"], channel.attrs["fit"]
        t.channel_position = channel.attrs["position"]

    t.sma50 = float(close.iloc[-50:].mean())
    if len(close) < 220:
        return t
    s50, s200 = close.rolling(50).mean(), close.rolling(200).mean()
    t.sma200 = float(s200.iloc[-1])
    t.vs_sma200 = last / t.sma200 - 1
    back = s200.dropna()
    t.slope200 = float(back.iloc[-1] / back.iloc[-64] - 1) if len(back) > 64 else NAN
    above = (s50 > s200)[s200.notna()]
    flips = above.index[above.ne(above.shift()) & above.shift().notna()]
    if len(flips):
        t.cross_date = flips[-1].date().isoformat()
        t.cross = "golden" if above.loc[flips[-1]] else "death"

    unit = max(t.volatility if ok(t.volatility) else 0.25, 0.10)
    squash = lambda v, scale: math.tanh(v / scale) if ok(v) else 0.0                  # noqa: E731
    t.score = float(100 * np.clip(
        0.24 * squash(t.vs_sma200, 0.30 * unit)
        + 0.20 * squash(t.sma50 / t.sma200 - 1, 0.20 * unit)
        + 0.20 * squash(t.slope200, 0.18 * unit)
        + 0.22 * squash(t.returns.get("6m", NAN), 0.55 * unit)
        + 0.14 * (2 * t.range_position - 1 if ok(t.range_position) else 0.0), -1, 1))
    t.label = ("Strong uptrend" if t.score >= 55 else "Uptrend" if t.score >= 20 else
               "Strong downtrend" if t.score <= -55 else "Downtrend" if t.score <= -20 else "Sideways")
    # A trend the price itself has already broken is no longer that trend.
    if (t.score >= 20 and t.vs_sma200 < -0.01) or (t.score <= -20 and t.vs_sma200 > 0.01):
        t.label = "Sideways"
    return t


def support_resistance(df: pd.DataFrame, lookback: int = YEAR, count: int = 3) -> tuple[list, list]:
    """Price zones where the share repeatedly turned: ``[(price, touches)]``."""
    data = df.iloc[-lookback:]
    if len(data) < 60:
        return [], []
    high, low, last = data["high"], data["low"], float(data["close"].iloc[-1])
    k = 5
    peaks = high[(high == high.rolling(2 * k + 1, center=True).max())]
    troughs = low[(low == low.rolling(2 * k + 1, center=True).min())]
    points = np.sort(np.concatenate([peaks.to_numpy(), troughs.to_numpy()]))
    if not len(points):
        return [], []
    tol = max(float((high - low).iloc[-60:].mean()) * 1.1, 0.008 * last)
    groups: list[list[float]] = [[float(points[0])]]
    for p in points[1:]:
        if p - np.mean(groups[-1]) <= tol:
            groups[-1].append(float(p))
        else:
            groups.append([float(p)])
    zones = [(float(np.mean(g)), len(g)) for g in groups if len(g) >= 2]
    below = sorted((z for z in zones if z[0] < last * 0.997), key=lambda z: last - z[0])[:count]
    above = sorted((z for z in zones if z[0] > last * 1.003), key=lambda z: z[0] - last)[:count]
    return below, above


# ── business trends ──────────────────────────────────────────────────────
@dataclass
class BusinessTrend:
    key: str
    label: str
    direction: str                     # Improving / Steady / Weakening / Volatile
    good: bool | None
    annual_growth: float = NAN
    last_change: float = NAN
    detail: str = ""


def _direction(growth: float, last: float, flat: float) -> str:
    if not ok(growth):
        return "Volatile"
    if abs(growth) <= flat and abs(last if ok(last) else 0) <= 2 * flat:
        return "Steady"
    if growth > 0 and ok(last) and last < -flat:
        return "Turning down"
    if growth < 0 and ok(last) and last > flat:
        return "Turning up"
    return "Rising" if growth > 0 else "Falling"


def business_trends(f: Fundamentals) -> list[BusinessTrend]:
    out: list[BusinessTrend] = []
    a = f.annual
    spec = [("revenue", "Sales", 0.02, True), ("net_income_norm", "Profit", 0.03, True),
            ("fcf", "Free cash flow", 0.04, True), ("dividends", "Dividends paid", 0.02, True),
            ("debt", "Debt", 0.04, False), ("shares", "Share count", 0.006, False)]
    for key, label, flat, up_is_good in spec:
        if key == "fcf" and f.kind in ("bank", "insurer", "financial"):
            continue
        col = a[key].dropna() if key in a else pd.Series(dtype=float)
        if len(col) < 3 or not (col.abs() > 0).any():
            continue
        years = (col.index[-1] - col.index[0]).days / 365.25
        growth = ((col.iloc[-1] / col.iloc[0]) ** (1 / years) - 1
                  if col.iloc[0] > 0 and col.iloc[-1] > 0 else NAN)
        last = div(col.iloc[-1] - col.iloc[-2], abs(col.iloc[-2]))
        direction = _direction(growth, last, flat)
        if not ok(growth):
            direction = ("Turned negative" if col.iloc[-1] <= 0 < col.iloc[0] else
                         "Turned positive" if col.iloc[0] <= 0 < col.iloc[-1] else "Negative")
        rising = direction in ("Rising", "Turning up", "Turned positive")
        falling = direction in ("Falling", "Turning down", "Turned negative", "Negative")
        good = None if direction == "Steady" else (rising if up_is_good else falling) if rising or falling else None
        text = (f"{pct(growth, 1, True)} a year over {years:.0f} years, {pct(last, 1, True)} in the latest year"
                if ok(growth, last) else f"{big(col.iloc[0], f.currency)} in {col.index[0].year}, "
                                         f"{big(col.iloc[-1], f.currency)} in {col.index[-1].year}")
        out.append(BusinessTrend(key, label, direction, good, growth, last, text))
    change = f.r("margin_change")
    if ok(change):
        direction = "Steady" if abs(change) < 0.01 else "Rising" if change > 0 else "Falling"
        out.insert(2, BusinessTrend("margin", "Operating margin", direction,
                                    None if direction == "Steady" else change > 0, NAN, change,
                                    f"{'−' if change < 0 else '+'}{abs(change) * 100:.1f} points since "
                                    f"{a.index[0].year}, now {pct(f.r('operating_margin'))}"))
    return out
