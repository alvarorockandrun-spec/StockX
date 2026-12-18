"""The user's own research data: watchlist, price alerts, notes, extra tickers."""

from __future__ import annotations

import json
import logging
import shutil
import threading
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from pathlib import Path

from ..config import user_file
from ..utils.persistence import atomic_write_json

log = logging.getLogger("ibex.research.userdata")


@dataclass
class Watch:
    ticker: str
    added: str = field(default_factory=lambda: date.today().isoformat())
    price_added: float | None = None
    alert_below: float | None = None
    alert_above: float | None = None
    note: str = ""
    kind: str = ""                         # "" for a company; "index", "fx", "crypto" … for anything else, which has a price but no accounts


class UserData:
    def __init__(self, path: Path | None = None, favorites: Path | None = None):
        self.path = path or user_file("data/watchlist.json")
        self._favorites = favorites or user_file("data/favorites.json")
        self._lock = threading.RLock()
        self.watches: dict[str, Watch] = {}
        self.extras: list[str] = []
        self.language = ""                     # "en", "es", or "" for whatever the browser uses
        self._load()

    def _load(self) -> None:
        if self.path.exists():
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                self.watches = {w["ticker"]: Watch(**w) for w in raw.get("watches", [])}
                self.extras = list(raw.get("extras", []))
                self.language = str(raw.get("language", ""))
                return
            except Exception as exc:  # noqa: BLE001 - keep the damaged file for recovery
                log.warning("Watchlist unreadable: %s", exc)
                stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
                shutil.copy2(self.path, self.path.with_suffix(f".corrupt-{stamp}.json"))
        # First run of this version: bring over the old starred favourites.
        try:
            for ticker in json.loads(self._favorites.read_text(encoding="utf-8")):
                self.watches[ticker] = Watch(ticker)
        except (OSError, ValueError):
            pass

    def save(self) -> None:
        with self._lock:
            atomic_write_json(self.path, {"watches": [asdict(w) for w in self.watches.values()],
                                          "extras": self.extras, "language": self.language})

    def set_language(self, language: str) -> None:
        self.language = language
        self.save()

    def toggle(self, ticker: str, price: float | None = None, kind: str = "") -> bool:
        """Add or remove a ticker; returns True if it is now watched."""
        with self._lock:
            if ticker in self.watches:
                del self.watches[ticker]
                added = False
            else:
                self.watches[ticker] = Watch(ticker, price_added=price, kind=kind)
                added = True
            self.save()
            return added

    def arrange(self, order: list[str]) -> None:
        """Puts the list in this order.  What *order* leaves out stays at the end."""
        with self._lock:
            first = [t for t in dict.fromkeys(order) if t in self.watches]
            self.watches = {t: self.watches[t] for t in [*first, *(t for t in self.watches if t not in first)]}
            self.save()

    def update(self, ticker: str, **changes) -> None:
        with self._lock:
            watch = self.watches.setdefault(ticker, Watch(ticker))
            for key, value in changes.items():
                setattr(watch, key, value)
            self.save()

    def add_extra(self, ticker: str) -> None:
        with self._lock:
            if ticker not in self.extras:
                self.extras.append(ticker)
                self.save()

    def remove_extra(self, ticker: str) -> None:
        with self._lock:
            if ticker in self.extras:
                self.extras.remove(ticker)
                self.save()
