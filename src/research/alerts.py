"""The price levels the user is waiting for, and the Windows message when one is reached."""

from __future__ import annotations

from datetime import date

from ..i18n import T
from ..utils.notifications import notify
from .fmt import price
from .fundamentals import ok


def levels(service) -> list[dict]:
    """Every level of the watchlist with a known price, and whether the price is beyond it."""
    out = []
    for ticker, w in list(service.user.watches.items()):
        now, _ = service.live(ticker)
        if not ok(now):
            continue
        for level, word in ((w.alert_below, "below"), (w.alert_above, "above")):
            if level:
                out.append({"ticker": ticker, "price": now, "level": level, "word": word, "crossed": now <= level if word == "below" else now >= level})
    return out


def wording(service, a: dict) -> tuple[str, str]:
    """A title with the price, and a sentence."""
    c = service.company(a["ticker"])
    name, currency = (c.f.name, c.f.currency) if c else (a["ticker"], "")
    return f"{name}: {price(a['price'], currency)}", f"{name} is {a['word']} your level of {price(a['level'], currency)}"


class Announcer:
    """One message a day for each level, the moment the price goes past it.

    A level that was already behind the price when it was first seen stays quiet: the menu shows it.
    """

    def __init__(self, service, on: bool = True):
        self.service, self.on = service, on
        self._beyond: dict[tuple, bool] = {}
        self._told: dict[tuple, date] = {}

    def look(self) -> None:
        for a in levels(self.service) if self.on else []:
            key = (a["ticker"], a["word"], a["level"])
            if a["crossed"] and self._beyond.get(key) is False and self._told.get(key) != date.today():
                self._told[key] = date.today()
                notify(*(t.es if isinstance(t, T) and self.service.user.language == "es" else str(t) for t in wording(self.service, a)))
            self._beyond[key] = a["crossed"]
