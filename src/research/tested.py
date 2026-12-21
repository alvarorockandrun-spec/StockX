"""Figures from the stored tests of the model, so no sentence in the app quotes a stale one.

``scripts/validate_model.py`` writes both files; everything here only reads them.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

from ..config import ROOT_DIR

RESULTS = ROOT_DIR / "data" / "model_validation.json"
HISTORY = ROOT_DIR / "data" / "fair_value_history.json"
COLUMNS = ["day", "price", "fair", "low", "high", "verdict", "after_1y", "after_3y", "met"]


@lru_cache(maxsize=4)
def _read(path: Path, stamp: float) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _load(path: Path) -> dict | None:
    try:
        return _read(path, path.stat().st_mtime)
    except OSError:
        return None


def results() -> dict | None:
    return _load(RESULTS)


def closed_per_year() -> float:
    """Share of the gap between price and fair value that closed in a year."""
    v = results()
    return max(float(v["convergence"]["1y"]["per_year"]), 0.0) if v else 0.02


def range_held() -> float:
    """Share of prices that landed inside the 12-month range."""
    v = results()
    return float(v["range"]["inside"]) if v else 0.80


def average_return() -> pd.Series:
    """Day of each test → what the average company returned in the next 12 months."""
    v = results()
    if not v or "market" not in v:
        return pd.Series(dtype=float)
    return pd.Series(v["market"]["year"], index=pd.to_datetime(v["market"]["days"]), dtype=float)


def value_history(ticker: str) -> pd.DataFrame:
    """What the model would have said about a company on each past date.

    ``verdict`` runs from 2 (undervalued) to -2 (overvalued). ``met`` is the number
    of months the price took to reach the fair value, NaN if it did not within
    three years and -1 if three years have not passed yet.
    """
    rows = (_load(HISTORY) or {}).get(ticker) or []
    d = pd.DataFrame(rows, columns=COLUMNS)
    d["day"] = pd.to_datetime(d["day"])
    return d.astype({k: float for k in COLUMNS if k != "day"})


def on_todays_shares(d: pd.DataFrame, closes: pd.Series) -> pd.DataFrame:
    """Undo a share split that happened after the test was run."""
    past = closes.dropna().loc[: d["day"].iloc[-1]] if len(d) and len(closes) else []
    if not len(past):
        return d
    factor = float(past.iloc[-1]) / float(d["price"].iloc[-1])
    if 0.7 < factor < 1.4 or not np.isfinite(factor):
        return d
    return d.assign(**{k: d[k] * factor for k in ("price", "fair", "low", "high")})
