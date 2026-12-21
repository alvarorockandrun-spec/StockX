"""Small helpers for crash-safe local state persistence."""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any


def atomic_write_text(path: Path, text: str, *, encoding: str = "utf-8") -> None:
    """Write *text* beside ``path`` and atomically replace the destination.

    A process crash can otherwise leave portfolio/signal JSON half-written.  A
    per-thread temporary name also prevents concurrent background saves from
    sharing the same temporary file.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(
        f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp"
    )
    try:
        tmp.write_text(text, encoding=encoding)
        os.replace(tmp, path)
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def atomic_write_json(path: Path, data: Any, *, indent: int | None = 2) -> None:
    atomic_write_text(
        path,
        json.dumps(data, indent=indent, ensure_ascii=False, allow_nan=True),
    )
