"""Windows desktop messages, best effort and without extra libraries.

Uses Windows' own notification service through PowerShell.  The message appears under the
name of the installed shortcut, or under PowerShell's when there is none.  Anything that
goes wrong is logged and ignored: a message is never worth a crash.
"""

from __future__ import annotations

import logging
import os
import platform
import subprocess
import threading
from html import escape

log = logging.getLogger("ibex.notify")

AVAILABLE = platform.system() == "Windows"
_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType=WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom, ContentType=WindowsRuntime] | Out-Null
$app = (Get-StartApps | Where-Object Name -eq 'IBEX35 Analyzer' | Select-Object -First 1).AppID
if (-not $app) { $app = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe' }
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$xml.LoadXml($env:ANALYZER_TOAST)
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($app).Show([Windows.UI.Notifications.ToastNotification]::new($xml))
"""


def toast_xml(title: str, message: str) -> str:
    """The text travels as data, so nothing in a company's name can be run as a command."""
    return (f'<toast><visual><binding template="ToastGeneric"><text>{escape(str(title))}</text>'
            f'<text>{escape(str(message))}</text></binding></visual></toast>')


def _send(title: str, message: str) -> None:
    try:
        done = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", _SCRIPT], capture_output=True, text=True, timeout=30,
                              env={**os.environ, "ANALYZER_TOAST": toast_xml(title, message)}, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if done.returncode:
            log.warning("Windows refused the message: %s", done.stderr.strip()[:300])
    except (OSError, subprocess.SubprocessError) as exc:
        log.warning("No desktop message: %s", exc)


def notify(title: str, message: str) -> None:
    """Show a desktop message without making the caller wait."""
    if AVAILABLE:
        threading.Thread(target=_send, args=(title, message), name="desktop-message", daemon=True).start()
