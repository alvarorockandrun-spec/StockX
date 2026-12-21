"""Run the CPU-heavy analysis in its own process.

Valuing 550 companies keeps one core busy for about half a minute.  Done
inside the web server that would make every page sluggish, so the service
starts ``python -m src.research.build`` and then loads the saved result.
"""

from __future__ import annotations

import json
import logging
import subprocess
import sys
from typing import Callable

from ..config import ROOT_DIR, load_config

log = logging.getLogger("ibex.research.build")


def run_in_subprocess(extras: list[str], on_progress: Callable[[int, int], None],
                      timeout: float = 900) -> bool:
    """Build and save a snapshot in a child process; True on success."""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        child = subprocess.Popen([sys.executable, "-m", "src.research.build", json.dumps(extras)],
                                 cwd=ROOT_DIR, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL, text=True, encoding="utf-8", creationflags=flags)
        for line in child.stdout:
            parts = line.split()
            if len(parts) == 3 and parts[0] == "progress":
                on_progress(int(parts[1]), int(parts[2]))
        return child.wait(timeout=timeout) == 0
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        log.warning("Separate analysis process failed: %s", exc)
        return False


def main() -> int:
    from .service import ResearchService

    service = ResearchService(load_config(), extra_tickers=json.loads(sys.argv[1]), load_snapshot=False)
    service.prices.load()
    saved = service.raw.get("quotes:last")
    if not saved:
        return 2
    service.quotes = saved[0]
    snapshot = service.analyse(lambda done, total: print("progress", done, total, flush=True))
    if snapshot is None:
        return 3
    return 0 if service.save_snapshot(snapshot) else 4


if __name__ == "__main__":
    sys.exit(main())
