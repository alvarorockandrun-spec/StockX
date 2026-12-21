"""Logging configuration.

Provides two things:

1. ``setup_logging()`` — configures the root logger with a console handler and
   a *daily* rotating file handler (one file per day in ``logs/``), as the spec
   requires.
2. Dedicated structured loggers for **signals**, **news** and **backtests**.
   These write line-delimited JSON to their own daily files so the records can
   be parsed later (e.g. to audit why a signal fired) without scraping the
   human-readable console log.
"""

from __future__ import annotations

import json
import logging
import threading
from datetime import datetime
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path
from typing import Any

from ..config import ROOT_DIR, load_config

_CONFIGURED = False
_JSONL_LOCK = threading.Lock()


def setup_logging() -> logging.Logger:
    """Configure root logging once and return the application logger."""
    global _CONFIGURED
    cfg = load_config()
    log_dir = ROOT_DIR / cfg.general.log_dir
    log_dir.mkdir(parents=True, exist_ok=True)

    level = getattr(logging, str(cfg.alerts.get("log_level", "INFO")).upper(), logging.INFO)
    root = logging.getLogger()
    root.setLevel(level)

    if not _CONFIGURED:
        fmt = logging.Formatter(
            "%(asctime)s | %(levelname)-7s | %(name)-22s | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )

        # Console handler (the dashboard suppresses this in live mode).
        console = logging.StreamHandler()
        console.setFormatter(fmt)
        console.setLevel(level)
        root.addHandler(console)

        # Daily human-readable file: logs/system.YYYY-MM-DD.log
        file_handler = TimedRotatingFileHandler(
            log_dir / "system.log", when="midnight", backupCount=90, encoding="utf-8"
        )
        file_handler.suffix = "%Y-%m-%d"
        file_handler.setFormatter(fmt)
        file_handler.setLevel(level)
        root.addHandler(file_handler)

        # Quieten noisy third-party libraries.
        for noisy in ("yfinance", "urllib3", "peewee", "requests"):
            logging.getLogger(noisy).setLevel(logging.WARNING)

        _CONFIGURED = True

    return logging.getLogger("ibex")


class _JsonLineLogger:
    """Append-only JSON-lines logger backed by a per-day file."""

    def __init__(self, name: str, enabled: bool = True):
        self.name = name
        self.enabled = enabled
        self._log_dir = ROOT_DIR / load_config().general.log_dir

    def _path(self) -> Path:
        day = datetime.now().strftime("%Y-%m-%d")
        return self._log_dir / f"{self.name}.{day}.jsonl"

    def write(self, record: dict[str, Any]) -> None:
        if not self.enabled:
            return
        record = {"ts": datetime.now().isoformat(timespec="seconds"), **record}
        try:
            line = json.dumps(record, ensure_ascii=False, default=str) + "\n"
            with _JSONL_LOCK:
                self._log_dir.mkdir(parents=True, exist_ok=True)
                with open(self._path(), "a", encoding="utf-8") as fh:
                    fh.write(line)
        except OSError:
            logging.getLogger("ibex").warning("Failed to write %s log record", self.name)


    def recent(self, days: int = 7) -> list[dict[str, Any]]:
        """Records of the last few daily files; unreadable lines are skipped."""
        out: list[dict[str, Any]] = []
        for path in sorted(self._log_dir.glob(f"{self.name}.*.jsonl"))[-days:]:
            try:
                if path.stat().st_size > 20_000_000:
                    continue
                with open(path, encoding="utf-8", errors="replace") as fh:
                    for line in fh:
                        try:
                            out.append(json.loads(line))
                        except ValueError:
                            continue
            except OSError:
                continue
        return out


def get_signal_logger() -> _JsonLineLogger:
    cfg = load_config()
    return _JsonLineLogger("signals", enabled=bool(cfg.alerts.get("log_signals", True)))


def get_news_logger() -> _JsonLineLogger:
    cfg = load_config()
    return _JsonLineLogger("news", enabled=bool(cfg.alerts.get("log_news", True)))


def get_backtest_logger() -> _JsonLineLogger:
    cfg = load_config()
    return _JsonLineLogger("backtest", enabled=bool(cfg.alerts.get("log_backtests", True)))
