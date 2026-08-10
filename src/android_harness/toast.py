"""Human-in-the-loop consent via a Windows toast.

The toast is the attention-getter -- it reaches the user's Action Center even
when the terminal is buried -- but the terminal is the authoritative answer.
That split keeps the gate dependency-free and testable, and means a missing or
broken notification stack can never silently approve anything.

Fails closed: if nobody can be asked, the answer is no.
"""

from __future__ import annotations

import subprocess
import sys

_PS_TOAST = r"""
$ErrorActionPreference = 'Stop'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType=WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom, ContentType=WindowsRuntime] | Out-Null
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$xml.LoadXml(@"
<toast><visual><binding template="ToastGeneric">
<text>{title}</text><text>{body}</text>
</binding></visual></toast>
"@)
$toast = New-Object Windows.UI.Notifications.ToastNotification $xml
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('android-harness').Show($toast)
"""


def _escape_xml(value: str) -> str:
    return (
        value.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def notify(title: str, body: str) -> bool:
    """Best-effort toast. Returns False if the notification could not be shown."""
    try:
        proc = subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                _PS_TOAST.format(title=_escape_xml(title), body=_escape_xml(body)),
            ],
            capture_output=True,
            shell=False,
            timeout=15,
            check=False,
        )
        return proc.returncode == 0
    except Exception:  # noqa: BLE001 - notification is best-effort by design
        return False


def approve(title: str, body: str) -> bool:
    """Ask the human. Returns True only on an explicit yes."""
    notify(title, body)
    if not sys.stdin or not sys.stdin.isatty():
        # Unattended: nobody can answer, so the irreversible action is refused.
        return False
    try:
        reply = input(f"\n[android-harness] {title}\n  {body}\n  Approve? [y/N] ")
    except (EOFError, KeyboardInterrupt):
        return False
    return reply.strip().lower() in {"y", "yes"}
