"""Risk-free rates and exchange rates used by the valuation models.

Every rate has a live source and a configured fallback, and the object records
which one was used so the UI can say so.
"""

from __future__ import annotations

import csv
import io
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime

from .http import SourceError, web_get
from .store import RawStore

log = logging.getLogger("ibex.research.rates")

FX_SYMBOLS = ["EURUSD=X", "EURGBP=X", "EURCHF=X", "EURCNY=X", "EURJPY=X"]


@dataclass
class MarketRates:
    risk_free: dict[str, float]                     # currency → 10y yield (fraction)
    equity_premium: dict[str, float]
    terminal_growth: dict[str, float]
    fx_to_eur: dict[str, float] = field(default_factory=lambda: {"EUR": 1.0})
    notes: dict[str, str] = field(default_factory=dict)

    def fx(self, source: str, target: str) -> float:
        """Units of *target* per one unit of *source* (NaN if unknown)."""
        if source == target:
            return 1.0
        a, b = self.fx_to_eur.get(source), self.fx_to_eur.get(target)
        return a / b if a and b else float("nan")


def _last_csv_value(text: str, column: str | None = None) -> tuple[str, float]:
    rows = [r for r in csv.reader(io.StringIO(text)) if r]
    head, body = rows[0], rows[1:]
    t, v = (head.index("TIME_PERIOD"), head.index(column)) if column else (0, 1)
    for row in reversed(body):
        try:
            return row[t], float(row[v])
        except (ValueError, IndexError):
            continue
    raise SourceError("no numeric observation")


def _dated(source: str) -> str:
    """ECB, 2026-11 → ECB, Nov 2026"""
    name, _, month = source.rpartition(", ")
    try:
        return f"{name}, {datetime.strptime(month[:7], '%Y-%m'):%b %Y}"
    except ValueError:
        return source


def _spain_10y() -> tuple[float, str]:
    """Spanish 10-year government yield: ECB first, then FRED's OECD copy."""
    try:
        text = web_get("https://data-api.ecb.europa.eu/service/data/IRS/M.ES.L.L40.CI.0000.EUR.N.Z",
                       params={"lastNObservations": 3, "format": "csvdata"},
                       timeout=12, attempts=1).text
        when, value = _last_csv_value(text, "OBS_VALUE")
        return value / 100.0, f"ECB, {when}"
    except (SourceError, ValueError, IndexError):
        text = web_get("https://fred.stlouisfed.org/graph/fredgraph.csv",
                       params={"id": "IRLTLT01ESM156N"}, timeout=12, attempts=1).text
        when, value = _last_csv_value(text)
        return value / 100.0, f"FRED/OECD, {when[:7]}"


def load_rates(cfg, quotes: dict[str, dict], store: RawStore | None = None) -> MarketRates:
    rc = cfg.research.rates
    rates = MarketRates(
        risk_free={k: float(v) for k, v in rc.risk_free_fallback.items()},
        equity_premium={k: float(v) for k, v in rc.equity_risk_premium.items()},
        terminal_growth={k: float(v) for k, v in rc.terminal_growth.items()},
        notes={k: "configured fallback" for k in rc.risk_free_fallback.keys()},
    )
    tnx = (quotes.get("^TNX") or {}).get("regularMarketPrice")
    if tnx and 0.2 < float(tnx) < 15:
        rates.risk_free["USD"] = float(tnx) / 100.0
        rates.notes["USD"] = "US 10-year Treasury, live"

    cached = store.get("rate:EUR") if store else None
    source = str(cached[0].get("source") or cached[0].get("note", "")).removeprefix("Spain 10-year, ") if cached else ""
    if cached and time.time() - cached[1] < 7 * 86400:
        rates.risk_free["EUR"], rates.notes["EUR"] = cached[0]["value"], f"Spain 10-year, {_dated(source)}"
    else:
        try:
            value, note = _spain_10y()
            if not 0.0 < value < 0.12:
                raise SourceError("implausible yield")
            rates.risk_free["EUR"] = value
            rates.notes["EUR"] = f"Spain 10-year, {_dated(note)}"
            if store:
                store.put("rate:EUR", {"value": value, "source": note})
        except (SourceError, ValueError) as exc:
            log.info("Using fallback EUR risk-free rate: %s", exc)
            if cached:
                rates.risk_free["EUR"], rates.notes["EUR"] = cached[0]["value"], f"Spain 10-year, {_dated(source)}"

    for symbol, q in quotes.items():
        if symbol.startswith("EUR") and symbol.endswith("=X") and q.get("regularMarketPrice"):
            rates.fx_to_eur[symbol[3:6]] = 1.0 / float(q["regularMarketPrice"])
    if "USD" not in rates.fx_to_eur:
        rates.fx_to_eur["USD"] = 1.0 / float(rc.eurusd_fallback)
        rates.notes["FX"] = "configured EUR/USD fallback"
    return rates
