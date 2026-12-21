"""Polite, retrying HTTP access for every external source.

Two rules keep the app reliable:

* every request has a timeout, a bounded number of retries and exponential
  backoff, and concurrent Yahoo traffic is capped;
* failures raise :class:`SourceError` so callers can fall back to cached or
  bundled data.  Nothing here ever returns half-parsed content silently.
"""

from __future__ import annotations

import logging
import random
import threading
import time
from typing import Any

import requests

log = logging.getLogger("ibex.research.http")

# Deliberately generic: identifies the kind of client, never the user.
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) equity-research-tool"

_YAHOO_SLOTS = threading.BoundedSemaphore(6)
_yahoo = _open_client = None
_yahoo_lock = threading.Lock()
_web = requests.Session()
_web.headers.update({"User-Agent": USER_AGENT, "Accept-Language": "en-US,en;q=0.8"})


class SourceError(RuntimeError):
    """An external source could not deliver usable data."""


class Quiet:
    """Yahoo sometimes asks to slow down.  Insisting makes the wait longer, so nothing is asked until it ends."""

    def __init__(self) -> None:
        self.until = 0.0
        self._pause = 0.0

    @property
    def on(self) -> bool:
        return time.time() < self.until

    def start(self) -> None:
        if not self.on:                                            # several requests can be told at the same time
            self._pause = min(self._pause * 2 or 60, 600)
            self.until = time.time() + self._pause
            log.warning("Yahoo asks to slow down; waiting %.0f s", self._pause)

    def end(self) -> None:
        self._pause = 0.0


QUIET = Quiet()                                                   # for the addresses that need a session: quotes and accounts
_OPEN = ("/v8/finance/", "/v1/finance/search")                     # these never ask to wait


def _yahoo_session():
    """yfinance's session object: it manages Yahoo's cookie + crumb for us."""
    global _yahoo
    if _yahoo is None:
        with _yahoo_lock:
            if _yahoo is None:
                from yfinance.data import YfData
                _yahoo = YfData()
    return _yahoo


def _open_session():
    """For the addresses that need no session with Yahoo.  The same client library that yfinance uses."""
    global _open_client
    if _open_client is None:
        with _yahoo_lock:
            if _open_client is None:
                from curl_cffi import requests as browser_like
                _open_client = browser_like.Session(impersonate="chrome")
    return _open_client


def _sleep(attempt: int, base: float = 1.5) -> None:
    time.sleep(base * (2 ** attempt) + random.uniform(0, 0.4))


def yahoo_json(url: str, params: dict[str, Any], *, attempts: int = 3,
               timeout: int = 25) -> dict:
    """GET a Yahoo Finance JSON endpoint with crumb, throttling and retries."""
    last = "unknown error"
    guarded = not any(part in url for part in _OPEN)
    for attempt in range(attempts):
        if guarded and QUIET.on:
            raise SourceError("Yahoo asks to slow down for a moment")
        try:
            with _YAHOO_SLOTS:
                resp = (_yahoo_session() if guarded else _open_session()).get(url, params=params, timeout=timeout)
            if resp.status_code == 200:
                if guarded:
                    QUIET.end()
                return resp.json()
            last = f"HTTP {resp.status_code}"
            if resp.status_code == 404:          # unknown symbol: retrying is pointless
                break
        except Exception as exc:  # noqa: BLE001 - network layer raises many types
            last = f"{type(exc).__name__}: {exc}"[:200]
        if guarded and ("RateLimit" in last or "429" in last):
            QUIET.start()
        if attempt < attempts - 1:
            _sleep(attempt)
    raise SourceError(f"Yahoo request failed ({last})")


def web_get(url: str, *, params: dict[str, Any] | None = None, attempts: int = 2,
            timeout: int = 20, accept: str = "*/*", agent: str = "") -> requests.Response:
    """GET a public web resource (Wikipedia, SEC, ECB, FRED, Nasdaq)."""
    last = "unknown error"
    for attempt in range(attempts):
        try:
            resp = _web.get(url, params=params, timeout=timeout, headers={"Accept": accept, **({"User-Agent": agent} if agent else {})})
            if resp.status_code == 200:
                return resp
            last = f"HTTP {resp.status_code}"
            if resp.status_code in (400, 404):
                break
        except requests.RequestException as exc:
            last = f"{type(exc).__name__}"
        if attempt < attempts - 1:
            _sleep(attempt, 1.0)
    raise SourceError(f"{url.split('/')[2]} request failed ({last})")
