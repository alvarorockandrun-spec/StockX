"""Every market of the world: live quotes, price history, members of each index, rankings and search.

Nothing here is tied to the companies the app values.  Pages say which symbols they are
showing (:meth:`Markets.watch`) and a background thread keeps those, and only those, current.
"""

from __future__ import annotations

import json
import logging
import math
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

from ..config import ROOT_DIR
from ..i18n import T
from . import futures, yahoo
from . import market_list as ml
from .fundamentals import Fundamentals, parse_company
from .http import SourceError, web_get, yahoo_json
from .market_list import Item
from .realtime import PROXIES, TESTED_PATH, Hub, extended, late_by, outside, twin

log = logging.getLogger("ibex.research.markets")

MEMBERS_PATH = ROOT_DIR / "data" / "world_members.json"
_CHART = "https://query1.finance.yahoo.com/v8/finance/chart/{}"
_SPARK = "https://query1.finance.yahoo.com/v8/finance/spark"
_CNBC = "https://quote.cnbc.com/quote-html-webservice/restQuote/symbolType/symbol"
_CNBC_BARS = "https://ts-api.cnbc.com/harmony/app/charts/{}.json"
POLL = 8                       # seconds between two looks at what is on screen
PARTS_POLL = 24                # … and at the companies behind an index that is only one line of a table
FORGET = 75                    # seconds after which a symbol nobody looks at is dropped

# Length of a bar → (Yahoo's word, days of history it serves, seconds a copy stays good)
INTERVALS = {"1m": ("1m", 7, 25), "5m": ("5m", 59, 45), "15m": ("15m", 59, 90), "30m": ("30m", 59, 120), "1h": ("1h", 728, 180), "4h": ("1h", 728, 180),
             "1d": ("1d", 0, 600), "1w": ("1wk", 0, 1800), "1mo": ("1mo", 0, 3600)}
# CNBC's "10Y" gives weekly bars of the last 15 years, "ALL" one bar a quarter since the asset began.
_CNBC_SPAN = {"1m": "1D", "5m": "5D", "15m": "5D", "30m": "5D", "1h": "5D", "4h": "5D", "1d": "6M", "1w": "10Y", "1mo": "10Y"}
_RULE = {"15m": "15min", "30m": "30min", "1h": "1h", "4h": "4h", "1w": "W-MON", "1mo": "MS"}
_SMALLEST = {"es": 5e7, "pt": 5e7, "us": 2e9, "jp": 1e11, "cn": 3e10, "hk": 1e10, "in": 2e11, "kr": 1e12, "br": 3e9, "mx": 1e10, "ar": 2e11, "se": 5e9}


def from_cnbc(symbol: str) -> bool:
    """Yields, spot metals and the dollar index come from CNBC, which has them to the second."""
    return symbol in _BONDS or symbol.startswith("@") or symbol in ("XAU=", "XAG=", "XPT=", "XPD=", ".DXY", ".VIX")


_BONDS = {b.symbol for b in ml.BONDS}


def _number(text) -> float | None:
    try:
        return float(str(text).replace(",", "").replace("%", "").replace("+", ""))
    except ValueError:
        return None


def _cnbc_quote(q: dict) -> dict | None:
    """A CNBC quote under Yahoo's names."""
    now, before = _number(q.get("last")), _number(q.get("previous_day_closing"))
    if now is None:
        return None
    symbol = q["symbol"]
    try:
        clock = datetime.fromisoformat(q["last_time"])
        at, ahead = clock.timestamp(), int(clock.utcoffset().total_seconds()) if clock.tzinfo else 0
    except (KeyError, ValueError, TypeError):
        at, ahead = time.time(), 0
    out = {"symbol": symbol, "regularMarketPrice": now, "regularMarketTime": int(at), "gmtOffSetMilliseconds": ahead * 1000, "quoteType": "BOND" if symbol in _BONDS else "SPOT", "shortName": q.get("name") or symbol,
           "marketState": "REGULAR" if time.time() - at < 900 else "CLOSED", "currency": "" if symbol in _BONDS else "USD"}
    if symbol.startswith("@"):
        known = q.get("realTime") == "true"
        if datetime.fromtimestamp(at + ahead, timezone.utc).strftime("%H:%M:%S") == "00:00:00":         # between two sessions it only repeats the official close, as if nothing had moved
            before = None
        out |= {"quoteType": "FUTURE", "currency": q.get("currencyCode") or "", "fullExchangeName": futures.ALL[symbol].venue if symbol in futures.ALL else "", "expiry": q.get("expiration_date") or "",
                "quoteSourceName": "Real Time" if known else "Delayed Quote", "exchangeDataDelayedBy": 0 if known else 10}
        out |= {ours: v for ours, theirs in (("regularMarketVolume", "volume"), ("openInterest", "open_interest")) if (v := _number(q.get(theirs)))}
    if symbol in _BONDS and (change := _number(q.get("change"))) is not None and abs(change) < 2:
        before = now - change                                         # once a market shuts, “previous” is already today's close
    if before:
        out |= _against(now, before)
    for ours, theirs in (("regularMarketOpen", "open"), ("regularMarketDayHigh", "high"), ("regularMarketDayLow", "low"), ("fiftyTwoWeekHigh", "yrhiprice"),
                         ("fiftyTwoWeekLow", "yrloprice")):
        value = _number(q.get(theirs))
        if value and 0.2 < value / now < 5:                       # some arrive as 0.00
            out[ours] = value
    return out


def _against(now: float, before: float) -> dict:
    return {"regularMarketPreviousClose": before, "regularMarketChange": now - before, "regularMarketChangePercent": (now / before - 1) * 100}


def fetch_cnbc(symbols: list[str]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for i in range(0, len(symbols), 40):
        reply = web_get(_CNBC, params={"symbols": "|".join(symbols[i:i + 40]), "requestMethod": "itv", "noform": 1, "partnerId": 2, "fund": 1, "exthrs": 1, "output": "json"}).json()
        for q in (reply.get("FormattedQuoteResult") or {}).get("FormattedQuote") or []:
            if quote := _cnbc_quote(q):
                out[quote["symbol"]] = quote
    return out


# ══════════════════════════════════════════════════════════════════════════
#  Price history
# ══════════════════════════════════════════════════════════════════════════
def _frame(stamps, rows: dict, offset: int = 0) -> pd.DataFrame:
    """Bars indexed by the second they start, with the exchange's distance to UTC in ``attrs``."""
    df = pd.DataFrame(rows, index=pd.Index([int(t) for t in stamps], name="t"), dtype="float64")
    df = df[df["close"].notna() & (df["close"] > 0)]
    for c in ("open", "high", "low"):
        df[c] = df[c].where(df[c] > 0, df["close"])
    df["high"], df["low"] = df[["open", "high", "close"]].max(axis=1), df[["open", "low", "close"]].min(axis=1)
    df = df[~df.index.duplicated(keep="last")].sort_index()
    df.attrs["offset"] = offset
    return df


def fetch_bars(symbol: str, interval: str, days: int | None = None, *, around: bool = False) -> pd.DataFrame:
    """Open, high, low, close and volume from Yahoo.  Adjusted for splits, not for dividends, as on every price chart.

    *around*: also the trading before the open and after the close.
    """
    word, most, _ = INTERVALS[interval]
    now = int(time.time())
    span = min(days or most or 10**6, most) if most else days
    start = now - span * 86400 if span else 0
    reply = yahoo_json(_CHART.format(symbol), {"interval": word, "period1": start, "period2": now + 86400, "includePrePost": str(around).lower()})
    found = ((reply.get("chart") or {}).get("result") or [None])[0]
    if not found or not found.get("timestamp"):
        raise SourceError(f"{symbol}: no price history")
    q = found["indicators"]["quote"][0]
    n = len(found["timestamp"])
    df = _frame(found["timestamp"], {k: q.get(k) or [None] * n for k in ("open", "high", "low", "close", "volume")}, int(found["meta"].get("gmtoffset") or 0))
    df["volume"] = df["volume"].fillna(0.0)
    if interval in ("1d", "1w", "1mo"):
        df = _by_day(df, interval, found["meta"].get("exchangeTimezoneName") or "UTC")
        if interval == "1d" and symbol.endswith("=X"):                  # Yahoo repeats the opening price as the close of a currency; the market never stops, so the next opening is the close
            after = df["open"].shift(-1).fillna(df["close"])
            df["close"], df["high"], df["low"] = after, df["high"].where(df["high"] > after, after), df["low"].where(df["low"] < after, after)
        return df
    return together(df, "4h") if interval == "4h" else df


def _by_day(df: pd.DataFrame, interval: str, zone: str) -> pd.DataFrame:
    """Days, weeks and months start at midnight of their first day, summer and winter.  The one under way arrives in two rows; they become one."""
    offset = df.attrs.get("offset", 0)
    try:
        day = pd.to_datetime(df.index, unit="s", utc=True).tz_convert(zone).tz_localize(None).normalize()
    except (KeyError, ValueError):
        day = pd.to_datetime(df.index + offset, unit="s").normalize()
    if interval == "1w":
        day = day - pd.to_timedelta(day.weekday, unit="D")
    elif interval == "1mo":
        day = day - pd.to_timedelta(day.day - 1, unit="D")
    out = df.groupby(pd.Index(day.astype("datetime64[s]").astype("int64") - offset, name="t")).agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "max"})
    out.attrs["offset"] = offset
    return out


def _cnbc_rows(symbol: str, span: str) -> pd.DataFrame:
    reply = web_get(_CNBC_BARS.format(span), params={"symbol": symbol}).json()
    rows = (reply.get("barData") or {}).get("priceBars") or []
    if not rows:
        raise SourceError(f"{symbol}: no price history")
    df = _frame([int(r["tradeTimeinMills"]) / 1000 for r in rows], {k: [_number(r.get(k)) for r in rows] for k in ("open", "high", "low", "close")})
    df["volume"] = 0.0                                           # _frame already mends the zeros some old bars carry
    return df


def _cnbc_bars(symbol: str, interval: str) -> pd.DataFrame:
    df = _cnbc_rows(symbol, _CNBC_SPAN[interval])
    if interval == "1mo":                                             # the quarters before the weekly bars, back to the start
        try:
            old = _cnbc_rows(symbol, "ALL")
            df = pd.concat([old[old.index < df.index[0] - 31 * 86400], df])
        except SourceError:
            pass
    if interval in ("1d", "1w", "1mo"):                               # these days start at midnight in New York
        df.index = pd.Index([t - t % 86400 for t in df.index], name="t")
        df = df[~df.index.duplicated(keep="last")]
    return together(df, interval) if interval in ("15m", "30m", "1h", "4h", "1mo") else df


def together(df: pd.DataFrame, interval: str) -> pd.DataFrame:
    """Join bars into longer ones, on the clock of the exchange."""
    offset = df.attrs.get("offset", 0)
    clock = pd.to_datetime(df.index + offset, unit="s")
    joined = df.set_axis(clock).resample(_RULE[interval], label="left", closed="left").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}).dropna(subset=["close"])
    joined.index = pd.Index(joined.index.astype("datetime64[s]").astype("int64") - offset, name="t")
    joined.attrs["offset"] = offset
    return joined


def _splice(home: pd.DataFrame, other: pd.DataFrame, seconds: int) -> pd.DataFrame:
    """Add to the late bars of the home exchange the minutes it still owes, from a price that is not late."""
    if home.empty or other.empty:
        return home
    last = home.index[-1]
    tail = other[other.index >= last - last % seconds]
    if tail.empty or not 0.8 < tail["close"].iloc[0] / home["close"].iloc[-1] < 1.25:
        return home
    offset = home.attrs.get("offset", 0)
    if tail.index[0] < last + seconds:                                  # the bar that was still filling
        row = home.loc[last].copy()
        row["high"], row["low"], row["close"] = max(row["high"], tail["high"].iloc[0]), min(row["low"], tail["low"].iloc[0]), tail["close"].iloc[0]
        home = home.copy()
        home.loc[last] = row
        tail = tail.iloc[1:]
    out = pd.concat([home, tail])
    out.attrs["offset"] = offset
    return out


# ══════════════════════════════════════════════════════════════════════════
#  The service
# ══════════════════════════════════════════════════════════════════════════
class Markets:
    def __init__(self, name_for=None, offline: bool = False):
        self.offline = offline
        self.name_for = name_for or (lambda symbol: "")             # ticker → the app's own clean company name
        self.hub = Hub()
        self.board = futures.Board(offline)                         # futures that only their own exchange publishes
        self.polled_at = 0.0
        self.error = ""
        self._seen: dict[str, float] = {}
        self._close: dict[str, float] = {}                          # the asset a page is about
        self._parts_at = 0.0
        self._bond_start: dict[tuple, float] = {}                   # (bond, day) → close of the day before
        self._cache: dict[tuple, tuple[float, object]] = {}
        self._locks: dict[tuple, threading.Lock] = {}
        self._guard = threading.Lock()
        self._wake, self._stop = threading.Event(), threading.Event()
        self._thread: threading.Thread | None = None
        self.members_data = self._load_members()
        self.hub.weights = {i: {m["s"]: m["w"] for m in x["rows"] if m.get("w")} for i, x in self.members_data.items() if x.get("basket")}
        self.tested = self._load_tested()
        self.hub.poor = {s for s, x in self.tested.items() if x["worst20"] > 0.85 * x["late_worst20"]}

    @staticmethod
    def _load_tested() -> dict[str, dict]:
        """How far the calculated prices were from the official ones in the last check, by symbol."""
        try:
            found = json.loads(TESTED_PATH.read_text(encoding="utf-8"))
            return {**found["indices"], **found["futures"]}
        except (OSError, ValueError, KeyError):
            return {}

    # ── a small cache, safe for several pages at once ────────────────────
    def _cached(self, key: tuple, seconds: float, make):
        with self._guard:
            lock = self._locks.setdefault(key, threading.Lock())
        with lock:
            old = self._cache.get(key)
            if old and time.time() - old[0] < seconds:
                return old[1]
            try:
                value = make()
            except SourceError:
                if old:                                             # an old answer beats none
                    return old[1]
                raise
            self._cache[key] = (time.time(), value)
            if len(self._cache) > 1500:
                for k in sorted(self._cache, key=lambda k: self._cache[k][0])[:500]:
                    self._cache.pop(k, None)
            return value

    # ══ quotes ════════════════════════════════════════════════════════════
    def watch(self, symbols, *, closely: bool = False) -> None:
        """Keep these current from now on, while somebody asks."""
        now, new = time.time(), False
        for s in symbols:
            new |= s not in self._seen
            self._seen[s] = now
            if closely:
                self._close[s] = now
        if self.offline:
            return
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._loop, name="markets", daemon=True)
            self._thread.start()
        elif new:
            self._wake.set()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def _loop(self) -> None:
        while not self._stop.is_set():
            now = time.time()
            self._seen, self._close = ({s: t for s, t in list(x.items()) if now - t < FORGET} for x in (self._seen, self._close))
            if self._seen:
                try:
                    self.refresh(list(self._seen))
                    self.error = ""
                except SourceError as exc:
                    self.error = str(exc)
                except Exception:  # noqa: BLE001 - the loop must survive anything
                    log.exception("Market quotes failed")
            self._wake.wait(POLL if self._seen else 5)
            self._wake.clear()

    def refresh(self, symbols: list[str], *, first: bool = False) -> None:
        """One download.  The companies of an index that is only a line in a table are looked at less often."""
        parts = first or time.time() - self._parts_at >= PARTS_POLL
        if parts and not first:
            self._parts_at = time.time()
        wanted = self.hub.needs(symbols, None if parts else set(self._close))
        theirs = [s for s in wanted if from_cnbc(s)]
        board = [s for s in wanted if futures.ours(s)]
        ours = [s for s in wanted if not from_cnbc(s) and not futures.ours(s)]
        if board:
            self.hub.merge(self.board.ask(board, wait=2.5 if first else 0))
        if theirs:
            fresh = fetch_cnbc(theirs)
            self._bond_moves(fresh)
            self.hub.merge(fresh)
        if ours:
            self.hub.merge(yahoo.fetch_quotes(ours))
        self._fill_tape([PROXIES[s] for s in symbols if s in PROXIES and (s in self._close or s not in futures.ALL or futures.ALL[s].group != futures.SHARES_US)])
        self.polled_at = time.time()

    def _bond_moves(self, quotes: dict[str, dict]) -> None:
        """Measures every bond against yesterday's close, also after its market shuts, when CNBC starts counting anew."""
        bonds = [s for s in quotes if s in _BONDS]

        def closes(s: str):
            try:
                return self._cached(("bond-days", s), 4 * 3600, lambda: _cnbc_bars(s, "1d")["close"].tail(6))
            except SourceError:
                return None
        with ThreadPoolExecutor(8) as pool:
            for s, close in zip(bonds, pool.map(closes, bonds)):
                q = quotes[s]
                today = datetime.fromtimestamp(q["regularMarketTime"] + q["gmtOffSetMilliseconds"] / 1000, timezone.utc).date()
                yesterday = today - timedelta(days=3 if today.weekday() == 0 else 1)
                found = [float(v) for t, v in close.items() if datetime.fromtimestamp(int(t), timezone.utc).date() == yesterday] if close is not None else []
                now, before = q["regularMarketPrice"], q.get("regularMarketPreviousClose") or 0
                start = found[-1] if found else self._bond_start.get((s, today))
                if start and abs(before - now) < abs(before - start) < 1:                     # nearer to today's price than to yesterday's: it has started anew
                    q |= _against(now, start)
                else:
                    self._bond_start[(s, today)] = before

    def _fill_tape(self, proxies: list[str]) -> None:
        """Today's minutes of each proxy, once, so that its price ten minutes ago is known from the start."""
        for p in dict.fromkeys(proxies):
            row = self.hub.tape.rows.get(p)
            if row and time.time() - row[0][0] > 20 * 60:
                continue
            try:
                df = self._cached(("tape", p), 600, lambda: _cnbc_bars(p, "1m") if from_cnbc(p) else self.bars(p, "1m") if p.startswith("^") else fetch_bars(p, "1m", 1, around=True))
                recent = df[df.index > time.time() - 3600]["close"]
                self.hub.tape.fill(p, [(float(t) + 59, float(v)) for t, v in recent.items()])
            except SourceError:
                continue

    def quotes(self, symbols: list[str], *, wait: bool = True) -> dict[str, dict]:
        """The best price of now for each symbol.  Downloads only what has never been seen."""
        symbols = list(dict.fromkeys(symbols))
        missing = [s for s in symbols if s not in self.hub.raw]
        if missing and wait and not self.offline:
            try:
                self.refresh(missing, first=True)
            except SourceError as exc:
                self.error = str(exc)
        self.watch(symbols)
        return {s: q for s in symbols if (q := self.hub.get(s))}

    def quote(self, symbol: str) -> dict:
        return self.quotes([symbol]).get(symbol, {})

    # ══ names ═════════════════════════════════════════════════════════════
    def item(self, symbol: str) -> Item:
        """What is known of a symbol, also when it is not in the catalogue."""
        known = ml.find(symbol)
        if known:
            return known
        q = self.hub.raw.get(symbol) or {}
        kind = {"ETF": "etf", "MUTUALFUND": "fund", "INDEX": "index", "CURRENCY": "fx", "CRYPTOCURRENCY": "crypto", "FUTURE": "future"}.get(q.get("quoteType") or "", "stock")
        return Item(symbol, self.name_of(symbol), kind, ml.flag_of(symbol) if kind in ("stock", "etf", "index") else "")

    def name_of(self, symbol: str) -> str:
        known = ml.find(symbol)
        if known:
            return known.name
        if ours := self.name_for(symbol):
            return ours
        listed = self._listed_names().get(symbol)
        q = self.hub.raw.get(symbol) or {}
        if q.get("quoteType") == "CRYPTOCURRENCY":                   # “Usdc USD” → USDC, “Gram (prev. Toncoin) USD” → Gram
            base, name = symbol.split("-")[0], re.sub(r"(?i) USD$", "", str(q.get("shortName") or symbol))
            return base if name.lower() == base.lower() else re.sub(r" \(prev\. .*\)$", "", name)
        return listed or tidy(q.get("longName") or q.get("shortName") or symbol)

    def _listed_names(self) -> dict[str, str]:
        if not hasattr(self, "_names_cache"):
            self._names_cache = {m["s"]: m["n"] for x in self.members_data.values() for m in x["rows"] if m.get("n")}
        return self._names_cache

    # ══ members of an index ═══════════════════════════════════════════════
    @staticmethod
    def _load_members() -> dict[str, dict]:
        try:
            return json.loads(MEMBERS_PATH.read_text(encoding="utf-8"))["indices"]
        except (OSError, ValueError, KeyError):
            return {}

    def members(self, index: str) -> list[str]:
        """Companies of an index, largest first."""
        found = self.members_data.get(index)
        return [m["s"] for m in found["rows"]] if found else []

    def members_note(self, index: str) -> dict:
        found = self.members_data.get(index) or {}
        return {"as_of": found.get("as_of", ""), "whole": found.get("whole", True), "count": len(found.get("rows", []))}

    def indices_of(self, symbol: str) -> list[str]:
        return [i for i, x in self.members_data.items() if x.get("whole", True) and any(m["s"] == symbol for m in x["rows"])]

    # ══ what a fund holds ═════════════════════════════════════════════════
    def holdings(self, symbol: str) -> dict:
        """{"rows": [{s, n, w}…], "sectors": {name: share}} of an ETF or fund."""
        def make() -> dict:
            reply = yahoo_json(f"https://query2.finance.yahoo.com/v10/finance/quoteSummary/{symbol}", {"modules": "topHoldings", "formatted": "false"})
            top = ((reply.get("quoteSummary") or {}).get("result") or [{}])[0].get("topHoldings") or {}
            rows = [{"s": h.get("symbol") or "", "n": tidy(h.get("holdingName") or h.get("symbol") or ""), "w": h.get("holdingPercent") or 0.0} for h in top.get("holdings") or []]
            return {"rows": [r for r in rows if r["w"] > 0], "sectors": {k: v for part in top.get("sectorWeightings") or [] for k, v in part.items() if isinstance(v, (int, float))}}
        return {} if self.offline else self._cached(("holdings", symbol), 86400, make)

    # ══ dividends and splits ══════════════════════════════════════════════
    def events(self, symbol: str) -> list[tuple[int, str]]:
        """(day, mark) of every dividend and split, for the chart."""
        def make() -> list[tuple[int, str]]:
            found = yahoo_json(_CHART.format(symbol), {"interval": "3mo", "range": "max", "events": "div,split"})["chart"]["result"][0]
            off, all_ = int(found["meta"].get("gmtoffset") or 0), found.get("events") or {}
            rows = [(int(x["date"]), "D") for x in (all_.get("dividends") or {}).values() if x.get("date")]
            rows += [(int(x["date"]), f"× {x['numerator'] / x['denominator']:g}") for x in (all_.get("splits") or {}).values() if x.get("date") and x.get("denominator")]
            return sorted(((t + off) // 86400 * 86400, word) for t, word in rows)
        if self.offline:
            return []
        try:
            return self._cached(("events", symbol), 86400, make)
        except (SourceError, KeyError, IndexError, TypeError):
            return []

    # ══ accounts ══════════════════════════════════════════════════════════
    def reported(self, symbol: str) -> dict[str, int]:
        """End of each of the last quarters → moment its results came out."""
        if self.offline:
            return {}
        try:
            return self._cached(("reported", symbol), 6 * 3600, lambda: yahoo.fetch_reported(symbol))
        except (SourceError, KeyError, TypeError):
            return {}

    def accounts(self, symbol: str) -> Fundamentals | None:
        """The accounts of any listed company, in the currency it publishes them in."""
        def make() -> Fundamentals:
            q = self.quote(symbol)
            return parse_company(symbol, yahoo.fetch_company(symbol), {**q, "currency": q.get("financialCurrency") or q.get("currency")}, name=self.name_of(symbol))
        if self.offline:
            return None
        try:
            return self._cached(("accounts", symbol), 6 * 3600, make)
        except (SourceError, KeyError, TypeError, ValueError, IndexError):
            return None

    # ══ history ═══════════════════════════════════════════════════════════
    def bars(self, symbol: str, interval: str = "1d") -> pd.DataFrame:
        """The whole history Yahoo has at this length of bar, with the late minutes filled in."""
        return self._cached(("bars", symbol, interval), INTERVALS[interval][2], lambda: self._bars(symbol, interval))

    def _bars(self, symbol: str, interval: str) -> pd.DataFrame:
        if self.offline:
            raise SourceError("offline")
        if futures.ours(symbol):
            raise SourceError("no history")
        if from_cnbc(symbol):
            return _cnbc_bars(symbol, interval)
        home = fetch_bars(symbol, interval)
        seconds = {"1m": 60, "5m": 300, "15m": 900, "30m": 1800, "1h": 3600}.get(interval)
        if not seconds or not late_by(self.hub.raw.get(symbol) or {}) or time.time() - home.index[-1] > 3 * 3600:
            return home
        try:
            other = self.hub.twin_of(symbol)
            if other:
                return _splice(home, fetch_bars(other, interval, 1), seconds)
            if symbol in self.hub.weights:
                return _splice(home, self._from_parts(symbol, home, seconds), seconds)
        except SourceError:
            pass
        return home

    def _from_parts(self, index: str, home: pd.DataFrame, seconds: int) -> pd.DataFrame:
        """The last minutes of an index, from the closes of its companies."""
        weights = self.hub.weights[index]
        pairs = {t: self.hub.twin_of(t) or t for t in weights}
        closes = self.spark(list(pairs.values()), "1d", "1m")
        wide = pd.DataFrame({t: closes[s] for t, s in pairs.items() if s in closes})
        if wide.empty:
            raise SourceError("no parts")
        wide = wide.groupby(wide.index - wide.index % seconds).last().sort_index().ffill()
        start = home.index[-1] - home.index[-1] % seconds
        if start not in wide.index:
            raise SourceError("no overlap")
        base = wide.loc[start]
        good = base.notna()
        w = pd.Series(weights).reindex(wide.columns)[good]
        level = home["close"].iloc[-1] * (wide.loc[start:, good] / base[good]).mul(w).sum(axis=1) / w.sum()
        return pd.DataFrame({"open": level.shift().fillna(level), "high": level, "low": level, "close": level, "volume": 0.0})

    def spark(self, symbols: list[str], span: str = "1y", interval: str = "1d") -> dict[str, pd.Series]:
        """Closing prices only, for many symbols at once."""
        if self.offline:
            return {}
        good = {"1d": 60, "5d": 300}.get(span, 1800)
        wanted = [s for s in dict.fromkeys(symbols) if not from_cnbc(s) and not futures.ours(s)]
        have = {s: c[1] for s in wanted if (c := self._cache.get(("spark", s, span, interval))) and time.time() - c[0] < good}
        missing = [s for s in wanted if s not in have]

        def one(batch: list[str]) -> dict[str, pd.Series]:
            try:
                reply = yahoo_json(_SPARK, {"symbols": ",".join(batch), "range": span, "interval": interval})
            except SourceError:
                return {}
            out = {}
            for s, row in reply.items():
                if isinstance(row, dict) and row.get("close") and row.get("timestamp"):
                    out[s] = pd.Series(row["close"], index=[int(t) for t in row["timestamp"]], dtype="float64").dropna()
                    if s.endswith("=X") and interval == "1d" and len(out[s]) > 2:              # see fetch_bars
                        out[s] = out[s].shift(-1).fillna(out[s].iloc[-1])
            return out

        if missing:
            with ThreadPoolExecutor(6) as pool:
                for part in pool.map(one, [missing[i:i + 20] for i in range(0, len(missing), 20)]):
                    for s, series in part.items():
                        self._cache[("spark", s, span, interval)] = (time.time(), series)
                        have[s] = series
        for s in symbols:
            if from_cnbc(s) and span in ("1d", "1y", "5y"):
                try:
                    close = self.bars(s, {"1d": "5m", "1y": "1d", "5y": "1w"}[span])["close"]
                    have[s] = close[close.index > time.time() - {"1d": 86400, "1y": 366 * 86400, "5y": 5 * 366 * 86400}[span]]
                except SourceError:
                    continue
        return have

    def _whole(self, closes: dict[str, pd.Series], now: float) -> dict[str, pd.Series]:
        """The quick lists of closes leave out a day now and then.  Where a return would start from the wrong day, the full history is read instead."""
        days = {s: set((c.index // 86400).tolist()) for s, c in closes.items() if len(c)}
        place = {s: s.rsplit(".", 1)[-1] if "." in s else "" for s in days}
        open_then = {p: set().union(*(days[s] for s in days if place[s] == p)) for p in set(place.values())}
        holes = []
        for s, own in days.items():
            if from_cnbc(s):
                continue
            alone = sum(p == place[s] for p in place.values()) < 3                   # nobody to compare with: any weekday should be there
            for back in (7, 30.4, 91, 182, 365):
                then = int((now - back * 86400) // 86400)
                usual = then - max(0, (then + 3) % 7 - 4) if alone else max((d for d in open_then[place[s]] if d <= then), default=None)
                if usual and usual not in own and min(own) < usual:
                    holes.append(s)
                    break

        def full(symbol: str) -> pd.Series | None:
            try:
                return self.bars(symbol, "1d")["close"].loc[lambda c: c.index > now - 372 * 86400]
            except (SourceError, KeyError, ValueError):
                return None

        with ThreadPoolExecutor(8) as pool:
            for s, better in zip(holes[:60], pool.map(full, holes[:60])):
                if better is not None and len(better) > 5:
                    closes = {**closes, s: better}
        return closes

    def returns(self, symbols: list[str]) -> dict[str, dict[str, float]]:
        """Price change over several periods, as a fraction, up to the price of now."""
        year, long = self.spark(symbols, "1y", "1d"), self.spark(symbols, "5y", "1wk")
        now, out = time.time(), {}
        year = self._whole(year, now)
        jan = datetime(datetime.now().year, 1, 1, tzinfo=timezone.utc).timestamp()
        for s in symbols:
            price = (self.hub.get(s) or {}).get("regularMarketPrice")
            closes, row = year.get(s), {}
            if price and closes is not None and len(closes) > 5:
                for name, then in (("w1", now - 7 * 86400), ("m1", now - 30.4 * 86400), ("m3", now - 91 * 86400), ("m6", now - 182 * 86400), ("ytd", jan), ("y1", now - 365 * 86400)):
                    before = closes[closes.index <= then]
                    base = before.iloc[-1] if len(before) else closes.iloc[0] if name == "y1" and closes.index[0] < now - 355 * 86400 else None
                    if base:
                        row[name] = price / base - 1
            weeks = long.get(s)
            if price and weeks is not None and len(weeks) > 52:
                for name, then in (("y3", now - 3 * 365.25 * 86400), ("y5", now - 5 * 365.25 * 86400)):
                    before = weeks[weeks.index <= then]
                    base = before.iloc[-1] if len(before) else weeks.iloc[0] if weeks.index[0] < then + 10 * 86400 else None
                    if base:
                        row[name] = price / base - 1
            out[s] = row
        return out

    # ══ rankings by country ═══════════════════════════════════════════════
    def ranking(self, place: str, order: str, count: int = 25) -> list[str]:
        """``order``: up, down, traded or size.  Companies of that country with a minimum size."""
        return self._cached(("ranking", place, order, count), 60, lambda: self._ranking(place, order, count))

    def _ranking(self, place: str, order: str, count: int) -> list[str]:
        if self.offline:
            return []
        import yfinance as yf
        Q = yf.EquityQuery
        exchanges = ml.PLACES[place][0]
        query = Q("and", [Q("is-in", ["exchange", *exchanges]), Q("gt", ["intradaymarketcap", _SMALLEST.get(place, 3e8)]), Q("gt", ["dayvolume", 1000])])
        field, up = {"up": ("percentchange", False), "down": ("percentchange", True), "traded": ("dayvolume", False), "size": ("intradaymarketcap", False)}[order]
        try:
            rows = yf.screen(query, sortField=field, sortAsc=up, size=250 if place in ("de", "it") else min(count * 4, 250)).get("quotes") or []
        except Exception as exc:  # noqa: BLE001 - the library raises many types
            raise SourceError(f"ranking: {exc}") from exc
        rows = [q for q in rows if _at_home(q, place)]
        if order == "traded":                                       # by money, not by number of shares
            rows.sort(key=lambda q: -(q.get("regularMarketVolume") or 0) * (q.get("regularMarketPrice") or 0))
        rows = rows[:count]
        self.hub.merge({q["symbol"]: q for q in rows})
        return [q["symbol"] for q in rows]

    def crypto(self, count: int = 60) -> list[str]:
        def make() -> list[str]:
            reply = yahoo_json("https://query1.finance.yahoo.com/v1/finance/screener/predefined/saved", {"scrIds": "all_cryptocurrencies_us", "count": count, "formatted": "false"})
            rows = [q for q in reply["finance"]["result"][0]["quotes"] if q.get("marketCap") and not _COPY.search(f"{q.get('shortName') or ''} {q['symbol']}")]
            rows.sort(key=lambda q: -q["marketCap"])
            self.hub.merge({q["symbol"]: q for q in rows})
            return [q["symbol"] for q in rows]
        if self.offline:
            return list(ml.CRYPTO_TOP)
        try:
            return self._cached(("crypto", count), 900, make)
        except (SourceError, KeyError, IndexError, TypeError):
            return list(ml.CRYPTO_TOP)

    def popular_etfs(self, count: int = 25) -> list[str]:
        def make() -> list[str]:
            reply = yahoo_json("https://query1.finance.yahoo.com/v1/finance/screener/predefined/saved", {"scrIds": "most_actives_etfs", "count": count, "formatted": "false"})
            rows = reply["finance"]["result"][0]["quotes"]
            self.hub.merge({q["symbol"]: q for q in rows})
            return [q["symbol"] for q in rows]
        try:
            return [] if self.offline else self._cached(("etfs", count), 900, make)
        except (SourceError, KeyError, IndexError, TypeError):
            return []

    # ══ search ════════════════════════════════════════════════════════════
    def search(self, text: str, count: int = 10) -> list[Item]:
        """Anything by name, ticker or ISIN: our own catalogue first, then every exchange Yahoo lists."""
        words = fold(text).split()
        if not words:
            return []
        bond = [w for w in words if w in _BOND_NAMES]
        if bond:                                                            # “bund” is how everybody calls the German bond
            words = [*(w for w in words if w not in bond), *(p for w in bond for p in _BOND_NAMES[w])]
        own = [i for i in ml.ALL.values() if (not bond or i.kind == "bond") and all(w in fold(f"{str.__str__(i.name)} {getattr(i.name, 'es', '')} {i.symbol} {i.about if i.kind == 'fund' else ''}") for w in words)]
        if not any(w.startswith("futur") for w in words):                  # who types a company wants the company
            own = [i for i in own if i.kind != "future"] + [i for i in own if i.kind == "future"][:2]
        own.sort(key=lambda i: (not i.top, i.kind == "future", i.kind == "bond", len(i.name)))
        found = own[:count // 2 + 1]
        if self.offline:
            return found
        try:
            reply = self._cached(("search", text.strip().lower()), 3600, lambda: yahoo_json(
                "https://query2.finance.yahoo.com/v1/finance/search", {"q": text, "quotesCount": 20, "newsCount": 0, "enableFuzzyQuery": "true"}))
        except SourceError:
            return found
        kinds = {"EQUITY": "stock", "ETF": "etf", "MUTUALFUND": "fund", "INDEX": "index", "CURRENCY": "fx", "CRYPTOCURRENCY": "crypto", "FUTURE": "future"}
        for q in reply.get("quotes") or []:
            s, kind = q.get("symbol"), kinds.get(q.get("quoteType") or "")
            if s and kind and s not in {i.symbol for i in found} and not s.endswith((".XC", ".XD")):
                name = ml.find(s).name if ml.find(s) else self.name_for(s) or tidy(q.get("longname") or q.get("shortname") or s)
                found.append(Item(s, name, kind, ml.flag_of(s), q.get("exchDisp") or ""))
        return found[:count]


_BOND_NAMES = {"bund": ("germany",), "bunds": ("germany",), "treasury": ("united", "states"), "treasuries": ("united", "states"), "gilt": ("kingdom",), "gilts": ("kingdom",), "btp": ("italy",), "oat": ("france",),
               "bono": (), "bonos": (), "deuda": (), "bond": (), "bonds": ()}
_COPY = re.compile(r"wrapped|staked|steth|weth|eeth|beth|reeth|aave (ethereum|polygon|arbitrum)|bep2|bridged|restaked|\bcbbtc|\bwbtc|\bbtcb", re.I)      # the same coin again, on another network


def _at_home(q: dict, place: str) -> bool:
    """Leaves out foreign companies that also trade there."""
    s, name = q.get("symbol") or "", f"{q.get('shortName') or ''} {q.get('longName') or ''}".upper()
    if place == "es":
        return not re.fullmatch(r"X[A-Z0-9]{3,5}\.MC", s)               # Latin American shares in euros
    if place in ("de", "it", "ch", "nl", "be", "fr"):
        home = {"ch": ("CHF", "USD")}.get(place, ("EUR", "USD") if place == "nl" else ("EUR",))
        return (q.get("financialCurrency") or home[0]) in home and not re.match(r"^[0-9]?[0-9][A-Z0-9]{1,3}\.(DE|MI)$", s)
    if place == "gb":
        return not s[:1].isdigit()
    if place == "ar":
        return "CEDEAR" not in name
    if place == "br":
        return not re.search(r"3[2-9]\.SA$", s)                         # receipts of foreign shares
    if place == "mx":
        return (q.get("financialCurrency") or "MXN") == "MXN"
    return True


def fold(text: str) -> str:
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", text) if unicodedata.category(c) != "Mn").lower()


_LEGAL = re.compile(r"[,.]?\s+(S\.?A\.?U?|S\.?p\.?A\.?|N\.?V\.?|A\.?G\.?|S\.?E\.?|PLC|plc|Plc|Inc\.?|Corp(oration)?\.?|Ltd\.?|Limited|Co\.?|& Co\.?|KGaA|ASA|AB \(publ\)|AB|Oyj|A/S|SGPS|Holdings?|"
                    r"Public|Company|Incorporated|Aktiengesellschaft|Société anonyme|Sociedad Anónima)(?=$|[\s,.])")


def tidy(name: str) -> str:
    """Iberdrola, S.A. → Iberdrola"""
    out = " ".join(name.split())
    out = re.sub(r"^The (?=\w+ \w+)", "", out)
    for _ in range(3):
        shorter = _LEGAL.sub("", out).strip(" ,.-&") if len(out) > 6 else out
        if len(shorter) < 3 or shorter == out:
            break
        out = shorter
    return out.title() if out.isupper() and len(out) > 5 else out


# ══════════════════════════════════════════════════════════════════════════
#  What each quote says about itself
# ══════════════════════════════════════════════════════════════════════════
def state_of(q: dict) -> tuple[str, int]:
    """(live, calc, late, bell, closed or daily; minutes late)."""
    if not q:
        return "closed", 0
    kind, age = q.get("quoteType") or "", time.time() - (q.get("regularMarketTime") or 0)
    if kind == "MUTUALFUND":
        return "daily", 0
    if kind not in ("CRYPTOCURRENCY", "BOND", "SPOT", "CURRENCY") and q.get("marketState") != "REGULAR" and q.get("how") not in ("proxy", "parts", "twin") or age > (2700 if kind == "BOND" else 6 * 3600):
        return "closed", 0
    if q.get("how") in ("twin", "parts") and q.get("marketState") != "REGULAR":
        return "bell", 0                                                # closed; the closing auction is still on its way
    if q.get("how") in ("parts", "proxy", "basis"):
        return "calc", 0
    late = int(q.get("late") or 0)
    return ("late", late) if late else ("live", 0)


def digits_for(q: dict, item: Item | None = None) -> int:
    """Decimals that make sense for a price."""
    if item and item.kind == "bond":
        return 3
    hint, price = q.get("priceHint"), abs(q.get("regularMarketPrice") or 0)
    if item and item.kind == "fx" and "/" in item.name:
        return 3 if price >= 20 else 4
    if price and price < 0.01:
        return min(8, 2 - math.floor(math.log10(price)))
    if item and item.kind == "stock":
        return 4 if price < 1 else 3                   # shares with three decimals, as Spanish quotes are given
    if item and item.kind == "etf":
        return 4 if price < 1 else 3 if price < 5 else 2
    return min(hint, 4) if isinstance(hint, int) and price < 10 else 3 if price < 5 else 2


def rows_for(markets: Markets, symbols: list[str]) -> list[dict]:
    """Everything the tables of the browser need about each symbol, under short names."""
    quotes, out = markets.quotes(symbols), []
    for s in symbols:
        q = quotes.get(s)
        if not q:
            continue
        item, (state, late) = markets.item(s), state_of(q)
        out.append(quote_row(q) | {"s": s, "n": item.name, "k": item.kind, "f": ml.flags_of(item) or ([ml.flag_of(s)] if item.kind in ("stock", "etf") and ml.flag_of(s) else []),
                                   "g": item.group, "d": digits_for(q, item), "st": state, "lt": late, "cur": "" if item.kind in ("index", "bond", "fx") or item.kind == "future" and item.group in ml.REGIONS else q.get("currency") or ""})
        if s in futures.ALL or s.endswith("=F"):
            out[-1] |= {"ex": futures.expiry_of(q), "of": futures.ALL[s].of if s in futures.ALL else "", "est": int(q.get("how") == "basis")}
    return out


_SHORT = {"p": "regularMarketPrice", "c": "regularMarketChange", "pc": "regularMarketChangePercent", "h": "regularMarketDayHigh", "l": "regularMarketDayLow",
          "o": "regularMarketOpen", "v": "regularMarketVolume", "t": "regularMarketTime", "b": "regularMarketPreviousClose", "yh": "fiftyTwoWeekHigh", "yl": "fiftyTwoWeekLow",
          "oi": "openInterest", "mc": "marketCap", "pe": "trailingPE", "pf": "forwardPE", "pb": "priceToBook", "dy": "trailingAnnualDividendYield", "av": "averageDailyVolume3Month"}


def quote_row(q: dict) -> dict:
    out = {short: round(v, 6) if isinstance(v := q.get(name), float) else v for short, name in _SHORT.items() if isinstance(q.get(name), (int, float)) and math.isfinite(q[name])}
    if out.get("p") and not out["p"] * 0.6 < (out.get("h") or out["p"]) < out["p"] * 1.8:            # the day of another asset
        out.pop("h", None), out.pop("l", None)
    if q.get("quoteType") == "FUTURE" and out.get("yh") == out.get("h") and out.get("yl") == out.get("l"):                # a young contract: that is only the range of the day
        out.pop("yh", None), out.pop("yl", None)
    if out.get("yh") and out.get("p"):                                  # the year's range includes this second
        out["yh"], out["yl"] = max(out["yh"], out["p"]), min(out.get("yl") or out["p"], out["p"])
    after = outside(q)                                                  # "x" travels also when empty, to clear what the browser had
    return out | ({"x": round(after["price"], 6), "xc": round(after["change"], 6), "xp": round(after["percent"], 4), "xt": after["time"], "xk": after["side"]} if after else {"x": None})


__all__ = ["Markets", "INTERVALS", "rows_for", "state_of", "digits_for", "fetch_bars", "together", "tidy", "extended", "twin", "np", "T"]
