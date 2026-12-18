"""Live prices: Yahoo's price stream, with polling for whatever it leaves out.

US shares arrive within a second or two of trading.  Madrid gives its own prices 15
minutes late to everyone who does not pay for them, so Spanish shares follow their
trades on Cboe Europe, which arrive at once, and the IBEX 35 is worked out from its
companies (see ``realtime.py``).  If the stream drops, polling takes over until it is back.
"""

from __future__ import annotations

import base64
import json
import logging
import threading
import time

from . import yahoo
from .http import SourceError
from .markets import fetch_cnbc, from_cnbc

log = logging.getLogger("ibex.research.live")

STREAM = "wss://streamer.finance.yahoo.com/?version=2"
PER_CONNECTION = 100            # the server answers for roughly this many symbols on one connection
REGULAR, EXTENDED = 1, (0, 2)   # market_hours values: normal session; before the open and after the close


def decode(message: str) -> dict:
    """One message of the stream as a plain dictionary."""
    from yfinance.pricing_pb2 import PricingData
    p = PricingData()
    p.ParseFromString(base64.b64decode(json.loads(message).get("message", "")))
    return {"id": p.id, "price": p.price, "time": p.time / 1000, "hours": p.market_hours, "change": p.change, "percent": p.change_percent,
            "volume": p.day_volume}


def apply_tick(quote: dict, tick: dict) -> dict | None:
    """The quote after one trade, or None if the trade adds nothing."""
    now = tick["price"]
    if not now > 0:
        return None
    if tick["hours"] in EXTENDED:
        side = "pre" if tick["hours"] == 0 else "post"
        return {**quote, f"{side}MarketPrice": now, f"{side}MarketChangePercent": tick["percent"], f"{side}MarketTime": int(tick["time"])}
    old, at = quote.get("regularMarketPrice"), quote.get("regularMarketTime") or 0
    if tick["hours"] != REGULAR or tick["time"] < at or (old and not 0.5 < now / old < 2):      # late, or a bad print
        return None
    out = {**quote, "regularMarketPrice": now, "regularMarketChangePercent": tick["percent"], "regularMarketChange": tick["change"],
           "regularMarketTime": int(tick["time"])}
    if tick["volume"]:
        out["regularMarketVolume"] = int(tick["volume"])
    if old and quote.get("marketCap"):
        out["marketCap"] = quote["marketCap"] * now / old                                          # the share count did not change
    for name, pick in (("regularMarketDayHigh", max), ("regularMarketDayLow", min)):
        if quote.get(name):
            out[name] = pick(quote[name], now)
    return out


def newer(old: dict, fresh: dict) -> dict:
    """A poll can arrive after the stream already moved on; keep the later price."""
    if fresh.get("partial"):                                       # a quote with few fields completes the one already known
        known = ("quoteType", "quoteSourceName", "marketState") if old else ()
        fresh = {**old, **{k: v for k, v in fresh.items() if k != "partial" and (k not in known or k not in old or k == "marketState")}}
    if (old.get("regularMarketTime") or 0) <= (fresh.get("regularMarketTime") or 0) or not old.get("regularMarketPrice"):
        return fresh
    kept = ("regularMarketPrice", "regularMarketChangePercent", "regularMarketChange", "regularMarketTime", "regularMarketVolume", "marketCap")
    return {**fresh, **{k: old[k] for k in kept if k in old}}


class LiveFeed:
    """Keeps ``service.quotes`` current while any market is open."""

    def __init__(self, service, always: list[str]):
        self.service, self.always = service, always       # *always*: indices, currencies and raw materials, which are polled
        self.changed_at = 0.0                              # last time any price moved
        self.last_tick = 0.0
        self._stop = threading.Event()
        self._sockets: list[threading.Thread] = []
        self._run_id = 0
        self._thread: threading.Thread | None = None

    @property
    def hub(self):
        return self.service.markets.hub

    def _helpers(self, symbols: list[str]) -> list[str]:
        """What else must be asked for to know the price of now of these symbols."""
        return [s for s in self.hub.needs(symbols) if s not in symbols and not from_cnbc(s)]

    # ── state shown on screen ────────────────────────────────────────────
    @property
    def streaming(self) -> bool:
        return time.time() - self.last_tick < 30

    def start(self) -> None:
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._loop, name="live-prices", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._run_id += 1

    # ── the loop ─────────────────────────────────────────────────────────
    def _loop(self) -> None:
        polled = everything = 0.0
        while not self._stop.is_set():
            try:
                now, open_now = time.time(), self.service.market_open
                active = open_now or self.service.extended_hours
                if active and not any(t.is_alive() for t in self._sockets):
                    self._connect()
                elif not active and self._sockets:
                    self._run_id += 1                      # tells every connection to close
                    self._sockets = []
                if now - polled >= (10 if open_now else 60):
                    polled = now
                    wanted = [*self.always, *(t for t in self.service.tickers if t.endswith(".MC") and self.service.is_open("EUR"))]
                    if open_now and not self.streaming and now - everything >= 30:
                        everything, wanted = now, [*self.always, *self.service.tickers]
                    self.merge(yahoo.fetch_quotes([*wanted, *(self._helpers(wanted) if open_now else ())]))
                    self.service.status.errors.pop("quotes", None)
                    if open_now:
                        self.hub.merge(fetch_cnbc([s for s in self.hub.needs(self.always) if from_cnbc(s)]))
                self._indices()
                self.service.prices.touch(self.service.quotes)
                self.service.alerts.look()
            except SourceError as exc:
                self.service.status.errors["quotes"] = str(exc)
            except Exception:  # noqa: BLE001 - the loop must survive anything
                log.exception("Live prices failed")
            self._stop.wait(5)

    def merge(self, fresh: dict[str, dict]) -> None:
        quotes, covered = self.service.quotes, {*self.always, *self.service.tickers}
        self.hub.merge(fresh)
        for symbol in fresh:
            if symbol not in covered:
                continue
            q, old = self.hub.get(symbol) or fresh[symbol], quotes.get(symbol) or {}
            if old.get("regularMarketPrice") != q.get("regularMarketPrice"):
                self.changed_at = time.time()
            quotes[symbol] = newer(old, q)
        if fresh:
            self.service.status.quotes_at = time.time()

    def _indices(self) -> None:
        """Indices and raw materials whose official price is late follow what they are made of."""
        for symbol in self.always:
            now, old = self.hub.get(symbol), self.service.quotes.get(symbol) or {}
            if now.get("how") and now["regularMarketTime"] > (old.get("regularMarketTime") or 0):
                if now["regularMarketPrice"] != old.get("regularMarketPrice"):
                    self.changed_at = time.time()
                self.service.quotes[symbol] = now

    def _connect(self) -> None:
        self._run_id += 1
        own = list(dict.fromkeys([*self.always, *self.service.tickers]))
        symbols = [*own, *self._helpers([t for t in own if t.endswith(".MC") or t in self.always])]
        self._sockets = [threading.Thread(target=self._listen, args=(symbols[i:i + PER_CONNECTION], self._run_id), name=f"live-{i}", daemon=True)
                         for i in range(0, len(symbols), PER_CONNECTION)]
        for t in self._sockets:
            t.start()

    def _listen(self, symbols: list[str], run_id: int) -> None:
        """One connection.  Subscribes again every 20 seconds, as the server expects."""
        from websockets.sync.client import connect
        pause = 3
        while run_id == self._run_id:
            try:
                with connect(STREAM, open_timeout=15, close_timeout=2) as ws:
                    asked = 0.0
                    while run_id == self._run_id:
                        if time.time() - asked > 20:
                            ws.send(json.dumps({"subscribe": symbols}))
                            asked = time.time()
                        try:
                            self.take(decode(ws.recv(timeout=5)))
                            pause = 3
                        except TimeoutError:
                            continue
            except Exception as exc:  # noqa: BLE001 - polling covers the gap
                log.info("Price stream dropped, trying again in %ss: %s", pause, exc)
                self._stop.wait(pause)
                pause = min(pause * 2, 120)

    def take(self, tick: dict) -> None:
        symbol = self.hub.tick(tick) or tick["id"]                 # a trade on Cboe Europe moves the share at home
        quote = self.service.quotes.get(symbol)
        after = apply_tick(quote, tick) if quote and symbol == tick["id"] else self.hub.get(symbol) if quote else None
        if not after:
            return
        self.service.quotes[symbol] = after
        self.last_tick = time.time()
        if after.get("regularMarketPrice") != quote.get("regularMarketPrice"):
            self.changed_at = self.service.status.quotes_at = self.last_tick
