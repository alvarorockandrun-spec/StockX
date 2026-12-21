"""Prices of this very second for markets whose own exchange delivers them 15 minutes late.

Three ways, in this order:

* **The same share on another exchange.**  Most large European shares also trade on
  Cboe Europe, whose last price arrives at once.  Santander in Madrid is late;
  Santander on Cboe is not, and both prices differ by a cent at most.
* **An index from its companies.**  The official level is late, but so are the home
  prices of its companies, by the same 15 minutes.  Multiplying the late level by how
  much the companies have moved since then gives the level of now.
* **A future from its closest fund or spot price.**  Oil moves with the fund that
  holds it, the S&P 500 future with the S&P 500 fund, gold with spot gold.

The last two are calculations and are always labelled as such on screen.  How far off
they are is measured by ``scripts/validate_realtime.py``.
"""

from __future__ import annotations

import threading
import time
from bisect import bisect_right
from collections import deque

from ..config import ROOT_DIR
from . import futures

TESTED_PATH = ROOT_DIR / "data" / "realtime_tested.json"

# Ending of the ticker at home → letter Cboe adds, and which of its two order books.
_CBOE = {"MC": ("E", "XD"), "DE": ("D", "XD"), "PA": ("P", "XD"), "AS": ("A", "XD"), "MI": ("M", "XD"), "BR": ("B", "XD"), "LS": ("U", "XD"), "VI": ("V", "XD"),
         "IR": ("I", "XD"), "OL": ("O", "XD"), "L": ("L", "XC"), "SW": ("Z", "XC")}
# Minute of the day, on its own clock, at which each exchange stops trading and starts its closing auction.
_BELL = {"L": 16 * 60 + 30, "LS": 16 * 60 + 30, "IR": 16 * 60 + 28, "SW": 17 * 60 + 20, "OL": 16 * 60 + 20}
OTHER_TWINS = {"DX-Y.NYB": ".DXY", "^VIX": ".VIX"}

# Future → what moves with it and is not late.
PROXIES = {"CL=F": "USO", "BZ=F": "BNO", "NG=F": "UNG", "HG=F": "CPER", "ZC=F": "CORN", "ZW=F": "WEAT", "SB=F": "CANE", "NKD=F": "EWJ",
           "GC=F": "XAU=", "SI=F": "XAG=", "PL=F": "XPT=", "PA=F": "XPD=", "ES=F": "SPY", "NQ=F": "QQQ", "YM=F": "DIA", "RTY=F": "IWM",
           "EMD=F": "MDY", "SOX=F": "SOXX", "BME:FIE": "^IBEX", "BME:FIEM": "^IBEX",
           "ZT=F": "SHY", "ZF=F": "IEI", "ZN=F": "IEF", "ZB=F": "TLT", "6E=F": "EURUSD=X", "6B=F": "GBPUSD=X", "BTC=F": "BTC-USD", "ETH=F": "ETH-USD", "^RUT": "IWM"}
PROXIES |= {c.symbol: c.of for c in futures.ALL.values() if c.group == futures.SHARES_US}          # the future of a share moves with the share
_ENOUGH = 0.75                 # share of an index, by weight, that must have a price of now
_TAPE = 45 * 60                # seconds of prices kept for each proxy


def twin(symbol: str) -> str:
    """The same share or fund on Cboe Europe, or ''."""
    if symbol in OTHER_TWINS:
        return OTHER_TWINS[symbol]
    name, _, place = symbol.rpartition(".")
    letter, book = _CBOE.get(place, ("", ""))
    return f"{name.replace('-', '')}{letter}.{book}" if name and letter else ""


def late_by(q: dict) -> int:
    """Minutes between a trade and its arrival here."""
    source, kind = q.get("quoteSourceName") or "", q.get("quoteType") or ""
    if "Real" in source or kind in ("CURRENCY", "CRYPTOCURRENCY", "SPOT", "BOND") or str(q.get("fullExchangeName") or "").startswith(("Cboe E", "Cboe UK", "Cboe A")):
        return 0
    if kind == "MUTUALFUND":
        return 24 * 60
    return int(q.get("exchangeDataDelayedBy") or 0) or 15          # Amsterdam and Stoxx declare none and still arrive late


def settled(q: dict, now: float | None = None) -> bool:
    """The closing auction of this share has already arrived.  From then on nothing traded elsewhere counts."""
    if q.get("marketState") == "REGULAR" or not q.get("regularMarketTime"):
        return False
    at, ahead = q["regularMarketTime"], (q.get("gmtOffSetMilliseconds") or 0) / 1000
    minute = (at + ahead) % 86400 / 60
    return minute >= _BELL.get(str(q.get("symbol") or "").rpartition(".")[2], 17 * 60 + 30) + 2 or (now or time.time()) - at > 20 * 60


def _day(q: dict, at: float) -> int:
    """Number of the day on the clock of the exchange."""
    return int((at + (q.get("gmtOffSetMilliseconds") or 0) / 1000) // 86400)


def _moved(q: dict, now: float, at: float, how: str, other: dict | None = None) -> dict:
    """Quote *q* as it stands at a later price."""
    old, then = q["regularMarketPrice"], q.get("regularMarketTime") or 0
    same = _day(q, at) == _day(q, then)
    before = q.get("regularMarketPreviousClose") if same else old                     # a new session is measured against the last close
    out = {**q, "regularMarketPrice": now, "regularMarketTime": int(at), "how": how, "latePrice": old, "lateTime": then}
    if before:
        out |= {"regularMarketPreviousClose": before, "regularMarketChange": now - before, "regularMarketChangePercent": (now / before - 1) * 100}
    other = other or {}
    if same:
        for name, pick in (("regularMarketDayHigh", max), ("regularMarketDayLow", min)):
            if q.get(name):
                out[name] = pick(q[name], now)
    else:
        out |= {"regularMarketDayHigh": other.get("regularMarketDayHigh") or now, "regularMarketDayLow": other.get("regularMarketDayLow") or now,
                "regularMarketOpen": other.get("regularMarketOpen") or now, "regularMarketVolume": other.get("regularMarketVolume") or 0, "marketState": "REGULAR"}
    if q.get("marketCap") and old:
        out["marketCap"] = q["marketCap"] * now / old
    return out


def blend(home: dict, other: dict | None) -> dict:
    """The home listing at the price its shares have just traded at elsewhere."""
    now, old = (other or {}).get("regularMarketPrice"), home.get("regularMarketPrice")
    at = (other or {}).get("regularMarketTime") or 0
    if not now or not old or at <= (home.get("regularMarketTime") or 0) or not 0.5 < now / old < 2 or settled(home) and _day(home, at) == _day(home, home["regularMarketTime"]):
        return home
    return _moved(home, now, at, "twin", other)


def from_parts(index: dict, weights: dict[str, float], homes: dict[str, dict], live: dict[str, dict]) -> dict:
    """An index moved by what its companies have done since its official level was taken."""
    total = known = moved = latest = 0.0
    for t, w in weights.items():
        home, now = homes.get(t) or {}, live.get(t) or {}
        total += w
        if not home.get("regularMarketPrice") or not now.get("regularMarketPrice"):
            continue
        if now.get("how") == "twin" or late_by(home) == 0:
            known += w
            latest = max(latest, now.get("regularMarketTime") or 0)
        moved += w * (now["regularMarketPrice"] / home["regularMarketPrice"] - 1)
    if not total or known / total < _ENOUGH or latest <= (index.get("regularMarketTime") or 0) or not index.get("regularMarketPrice"):
        return index
    return _moved(index, index["regularMarketPrice"] * (1 + moved / total), latest, "parts")


_MOVERS = set(PROXIES.values())


class Tape:
    """The last minutes of a few prices, to know what a proxy was worth when the late price was taken."""

    def __init__(self) -> None:
        self.rows: dict[str, deque] = {}

    def add(self, symbol: str, at: float, price: float) -> None:
        row = self.rows.setdefault(symbol, deque())
        if price and (not row or at > row[-1][0]):
            row.append((at, price))
            while row and row[0][0] < at - _TAPE:
                row.popleft()

    def fill(self, symbol: str, points: list[tuple[float, float]]) -> None:
        """Earlier prices, downloaded once."""
        known = list(self.rows.get(symbol) or ())
        first = known[0][0] if known else float("inf")
        self.rows[symbol] = deque([p for p in points if p[1] and p[0] < first] + known)

    def at(self, symbol: str, when: float) -> float | None:
        row = list(self.rows.get(symbol) or ())
        i = bisect_right(row, (when, float("inf"))) - 1
        return row[i][1] if i >= 0 and when - row[i][0] < 240 else None


def by_proxy(future: dict, proxy: str, now: float | None, at: float, tape: Tape) -> dict:
    """A future moved by what its proxy, worth *now*, has done since the future's price was taken."""
    then = tape.at(proxy, future.get("regularMarketTime") or 0)
    if not now or not then or not future.get("regularMarketPrice") or at <= (future.get("regularMarketTime") or 0) + 60 or time.time() - at > 300:
        return future
    return _moved(future, future["regularMarketPrice"] * now / then, at, "proxy")


def extended(q: dict) -> tuple[float | None, float]:
    """Latest price of a US fund, also before the open and after the close."""
    best = (q.get("regularMarketTime") or 0, q.get("regularMarketPrice") or 0)
    for side in ("pre", "post"):
        best = max(best, (q.get(f"{side}MarketTime") or 0, q.get(f"{side}MarketPrice") or 0))
    return best[1] or None, best[0]


def outside(q: dict) -> dict:
    """Trading before the open or after the close: {"side", "price", "change", "percent", "time"}, or nothing.  The price of the session is never touched."""
    close, at = q.get("regularMarketPrice"), q.get("regularMarketTime") or 0
    if not close or q.get("marketState") == "REGULAR" or q.get("how") in ("twin", "parts", "proxy"):
        return {}
    when, side = max((q.get(f"{s}MarketTime") or 0, s) for s in ("pre", "post"))
    now = q.get(f"{side}MarketPrice")
    if not now or when <= at or time.time() - when > 4 * 86400 or not 0.4 < now / close < 2.5:
        return {}
    return {"side": side, "price": now, "change": now - close, "percent": (now / close - 1) * 100, "time": int(when)}


class Hub:
    """Every quote that arrives, and the best price of now that can be made from them."""

    def __init__(self) -> None:
        self.raw: dict[str, dict] = {}                         # as delivered
        self.weights: dict[str, dict[str, float]] = {}         # index → its companies, by market value that trades
        self.poor: set[str] = set()                            # calculations that turned out no better than the late price
        self.tape = Tape()
        self._home_of: dict[str, str] = {}                     # Cboe symbol → home symbol
        self._wrong: set[str] = set()                          # Cboe symbols that turned out to be something else
        self._lock = threading.RLock()

    # ── what must be asked for ───────────────────────────────────────────
    def needs(self, symbols, whole: set[str] | None = None) -> list[str]:
        """The symbols plus everything that makes their price current.  *whole*: only these indices with all their companies."""
        out = dict.fromkeys(symbols)
        for s in list(out):
            for other in (PROXIES.get(s), futures.ALL[s].of if s in futures.ALL else ""):
                if other:
                    out.setdefault(other)
        for s in list(out):
            for part in self.weights.get(s, ()) if whole is None or s in whole else ():
                out.setdefault(part)
        for s in list(out):
            other = twin(s)
            if other and other not in self._wrong:
                out.setdefault(other)
                self._home_of[other] = s
        return list(out)

    def twin_of(self, symbol: str) -> str:
        """The verified Cboe symbol of a share, or ''."""
        other = twin(symbol)
        return other if other in self.raw and other not in self._wrong else ""

    # ── what arrives ─────────────────────────────────────────────────────
    def merge(self, fresh: dict[str, dict]) -> None:
        from .live import newer
        with self._lock:
            for s, q in fresh.items():
                self.raw[s] = newer(self.raw.get(s) or {}, q)
            for s in _MOVERS & (fresh.keys() | {"^IBEX"}):
                price, at = self._mover(s)
                self.tape.add(s, at, price or 0)
            for other, home in self._home_of.items():
                a, b = self.raw.get(other), self.raw.get(home)
                if a and b and (a.get("regularMarketPrice") and b.get("regularMarketPrice")):
                    # Another company can own the same letters: the two must cost the same.
                    ratio = a["regularMarketPrice"] / b["regularMarketPrice"]
                    if not 0.85 < ratio < 1.18 and other not in OTHER_TWINS.values():
                        self._wrong.add(other)
                    else:
                        self._wrong.discard(other)

    def tick(self, tick: dict) -> str:
        """One trade from the stream.  Returns the symbol whose price it changes, or ''."""
        from .live import apply_tick
        with self._lock:
            quote = self.raw.get(tick["id"])
            after = apply_tick(quote, tick) if quote else None
            if after is None:
                return ""
            self.raw[tick["id"]] = after
            if tick["id"] in _MOVERS:
                self.tape.add(tick["id"], tick["time"], tick["price"])
            return self._home_of.get(tick["id"], tick["id"])

    # ── the answer ───────────────────────────────────────────────────────
    def get(self, symbol: str) -> dict:
        """The best quote for now.  ``how`` says where it comes from and ``late`` how many minutes old it may be."""
        q = self.raw.get(symbol)
        if not q or not q.get("regularMarketPrice"):
            return {}
        late = late_by(q)
        if late and late < 600:
            other = self.twin_of(symbol)
            best = blend(q, self.raw.get(other)) if other else q
            if best is q and symbol in self.weights and symbol not in self.poor:
                parts = self.weights[symbol]
                best = from_parts(q, parts, self.raw, {t: self._plain(t) for t in parts})
            if best is q and symbol in PROXIES and symbol not in self.poor:
                best = by_proxy(q, PROXIES[symbol], *self._mover(PROXIES[symbol]), self.tape)
            if best is q and symbol in futures.ALL and futures.ALL[symbol].of and futures.ALL[symbol].of not in futures.OWN_WAY:
                best = futures.from_basis(q, self._spot(futures.ALL[symbol].of))
            if best is not q:
                return {**best, "late": 0}
        return {**q, "late": late, "how": q.get("how") or ""}

    def _mover(self, symbol: str) -> tuple[float | None, float]:
        """Latest price and time of what moves a future."""
        return extended(self.get(symbol) if symbol.startswith("^") else self.raw.get(symbol) or {})

    def _spot(self, symbol: str) -> dict:
        """What a future follows, with its trades outside hours."""
        q = self.get(symbol)
        if not q:
            return {}
        now, at = extended(q)
        return {**q, "regularMarketPrice": now, "regularMarketTime": at}

    def _plain(self, symbol: str) -> dict:
        q, other = self.raw.get(symbol) or {}, self.twin_of(symbol)
        return blend(q, self.raw.get(other)) if q and other else q

    def recipe(self, symbols) -> dict:
        """What the browser needs to work the same prices out by itself between two visits to the server."""
        out: dict[str, dict] = {"twins": {}, "parts": {}, "proxies": {}}
        for s in symbols:
            q = self.raw.get(s) or {}
            if not q.get("regularMarketPrice") or late_by(q) == 0:
                continue
            base = [q["regularMarketPrice"], q.get("regularMarketTime") or 0]
            if self.twin_of(s):
                if settled(q):
                    continue
                out["twins"][s] = self.twin_of(s)
            elif s in self.weights and self.get(s).get("how") == "parts":
                rows = [[t, self.twin_of(t), round(w), self.raw[t]["regularMarketPrice"]] for t, w in self.weights[s].items() if (self.raw.get(t) or {}).get("regularMarketPrice")]
                out["parts"][s] = {"base": base, "rows": rows}
            elif s in PROXIES or s in futures.ALL:
                then = self.tape.at(PROXIES[s], base[1]) if s in PROXIES and s not in self.poor else None
                if then:
                    out["proxies"][s] = {"base": base, "of": PROXIES[s], "then": then}
                elif (best := self.get(s)).get("how") == "basis" and (now := self._spot(futures.ALL[s].of).get("regularMarketPrice")):
                    out["proxies"][s] = {"base": [best["regularMarketPrice"], best["regularMarketTime"]], "of": futures.ALL[s].of, "then": now}
        return out
