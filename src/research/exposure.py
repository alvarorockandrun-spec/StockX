"""How much each share has moved with world factors, measured from prices.

For every share:   weekly return = a + b × home index + g × factor

so *g* is what the factor added **beyond** the general market.  A link is only
reported when it stands clearly above chance (|t| ≥ 2.5), and even then it is a
description of the last three years and not a law.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

WEEKS = 156
MIN_WEEKS = 100
CLEAR = 2.5


@dataclass(frozen=True)
class Factor:
    key: str
    symbol: str                        # price series; "" for a basket of shares
    title: str
    shock: float                       # size of the move used in every example
    rise: str                          # the move in words, "oil 10% dearer"
    fall: str
    difference: bool = False           # yields: change in points and not in percent
    flip: bool = False                 # EUR/USD quoted the other way round


FACTORS = {f.key: f for f in (
    Factor("rates", "^TNX", "Interest rates", 0.25, "long-term interest rates up a quarter point", "long-term interest rates down a quarter point", difference=True),
    Factor("oil", "BZ=F", "Oil", 0.10, "oil 10% dearer", "oil 10% cheaper"),
    Factor("dollar", "EURUSD=X", "The dollar", 0.03, "the dollar 3% stronger against the euro", "the dollar 3% weaker against the euro", flip=True),
    Factor("chips", "", "Chip shares", 0.10, "chip makers 10% ahead of the market", "chip makers 10% behind the market"),
    Factor("china", "FXI", "Chinese shares", 0.10, "Chinese shares up 10%", "Chinese shares down 10%"),
)}
CHIP_INDUSTRIES = ("Semiconductors", "Semiconductor Equipment & Materials")


def weekly(closes: pd.DataFrame) -> pd.DataFrame:
    return closes.ffill(limit=5).resample("W-FRI").last().iloc[-WEEKS - 1:]


def factor_returns(closes: pd.DataFrame, table: pd.DataFrame) -> pd.DataFrame:
    """One column per factor, in shock units' currency (fractions, or points for yields)."""
    w, out = weekly(closes), {}
    for f in FACTORS.values():
        if f.symbol and f.symbol in w:
            s = w[f.symbol]
            out[f.key] = s.diff() if f.difference else (1 / s if f.flip else s).pct_change(fill_method=None)
        elif f.key == "chips" and "^GSPC" in w:
            names = [t for t in table.index[table["industry"].isin(CHIP_INDUSTRIES)] if t in w]
            if len(names) >= 5:
                out[f.key] = w[names].pct_change(fill_method=None).mean(axis=1) - w["^GSPC"].pct_change(fill_method=None)
    return pd.DataFrame(out).iloc[1:]


def _fit(y: np.ndarray, market: np.ndarray, factor: np.ndarray) -> tuple[float, float]:
    """Factor coefficient and its t-statistic."""
    keep = np.isfinite(y) & np.isfinite(market) & np.isfinite(factor)
    n = int(keep.sum())
    if n < MIN_WEEKS:
        return np.nan, np.nan
    x = np.column_stack([np.ones(n), market[keep], factor[keep]])
    y = y[keep]
    try:
        inverse = np.linalg.inv(x.T @ x)
    except np.linalg.LinAlgError:
        return np.nan, np.nan
    b = inverse @ x.T @ y
    left = y - x @ b
    spread = np.sqrt(left @ left / (n - 3) * inverse[2, 2])
    return float(b[2]), float(b[2] / spread) if spread > 0 else np.nan


def measure(closes: pd.DataFrame, table: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Effects for shares and for sectors.

    Both frames have, per factor, the extra move for the example shock
    (``rates``) and its t-statistic (``rates_t``).
    """
    factors = factor_returns(closes, table)
    returns = weekly(closes).pct_change(fill_method=None).iloc[1:].clip(-0.5, 0.5)
    home = {"EUR": "^IBEX"}
    rows, sectors = {}, {}
    for ticker in table.index.intersection(returns.columns):
        index = home.get(table.at[ticker, "currency"], "^GSPC")
        if index in returns:
            rows[ticker] = _effects(returns[ticker], returns[index], factors)
    for name, group in table.groupby("sector"):
        names = [t for t in group.index if t in returns]
        if len(names) >= 5 and "^GSPC" in returns:
            sectors[name] = _effects(returns[names].mean(axis=1), returns["^GSPC"], factors)
    banks = [t for t in table.index[table["industry"].str.startswith("Banks")] if t in returns]
    if len(banks) >= 5 and "^GSPC" in returns:
        sectors["Banks"] = _effects(returns[banks].mean(axis=1), returns["^GSPC"], factors)
    return pd.DataFrame(rows).T, pd.DataFrame(sectors).T


def _effects(y: pd.Series, market: pd.Series, factors: pd.DataFrame) -> dict[str, float]:
    out = {}
    for key in factors:
        slope, t = _fit(y.to_numpy(float), market.to_numpy(float), factors[key].to_numpy(float))
        out[key], out[f"{key}_t"] = slope * FACTORS[key].shock, t
    return out


def clear(effects: pd.DataFrame, key: str, level: float = CLEAR) -> pd.Series:
    """Only the effects that stand out from chance, most negative first."""
    if key not in effects:
        return pd.Series(dtype=float)
    return effects.loc[effects[f"{key}_t"].abs() >= level, key].sort_values()


def portfolio_effect(weights: pd.Series, effects: pd.DataFrame, key: str) -> float:
    """Extra move of a basket: unclear links count as zero."""
    known = clear(effects, key)
    return float((weights * known.reindex(weights.index).fillna(0.0)).sum())


def factor_state(closes: pd.DataFrame, key: str) -> dict[str, float] | None:
    """Level now and the change over a week, a month, three months and a year."""
    f = FACTORS[key]
    if not f.symbol or f.symbol not in closes:
        return None
    s = closes[f.symbol].dropna()
    if len(s) < 260:
        return None
    now = float(s.iloc[-1])
    out = {"now": now}
    for label, n in (("1w", 5), ("1m", 21), ("3m", 63), ("1y", 252)):
        then = float(s.iloc[-1 - n])
        out[label] = now - then if f.difference else now / then - 1
    return out
