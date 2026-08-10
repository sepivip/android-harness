"""Human-in-the-loop consent via a Windows toast.

The toast is the attention-getter -- it reaches the Action Center even when the
terminal is buried -- but the console is the authoritative answer. That split
keeps the gate dependency-free and testable, and means a missing or broken
notification stack can never silently approve anything.

Fails closed: if nobody can be asked, the answer is no.

SECURITY: the strings shown here are ATTACKER-CONTROLLED. They come from the
accessibility tree of arbitrary third-party apps, so an app can name a button
anything it likes. They are therefore never interpolated into PowerShell source
-- an expandable here-string would evaluate `$(...)`, backticks and `${...}`,
turning an app label into remote code execution on the host. They are passed
out-of-band through the environment and read back with $env:, inside a LITERAL
(single-quoted) here-string that PowerShell does not expand.
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading

#: How long to wait for a human to answer before denying. A console prompt that
#: blocks forever is worse than one that refuses: under an agent harness a
#: console usually EXISTS (so the prompt opens fine) but nobody is watching it,
#: and the whole run freezes until an outer timeout kills it -- leaving the
#: device half-configured. Bounded waiting turns that hang into a clean denial.
APPROVAL_TIMEOUT_S = float(os.environ.get("ANDROID_HARNESS_APPROVAL_TIMEOUT", "60"))

#: Set ANDROID_HARNESS_UNATTENDED=1 when no human can possibly answer (cron,
#: CI, an agent tool call). Gated actions are then denied immediately instead
#: of waiting out the timeout.
UNATTENDED = os.environ.get("ANDROID_HARNESS_UNATTENDED", "").strip().lower() in {
    "1",
    "true",
    "yes",
}

#: Once a console prompt goes unanswered we stop trying: a second prompt would
#: block another thread on the same console handle and pay the timeout again.
_console_unanswerable = False

# Single-quoted here-string: PowerShell performs NO expansion inside @'...'@.
# The untrusted values arrive via the environment, never via string formatting.
_PS_TOAST = r"""
$ErrorActionPreference = 'Stop'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType=WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom, ContentType=WindowsRuntime] | Out-Null
$title = [System.Security.SecurityElement]::Escape($env:AH_TOAST_TITLE)
$body  = [System.Security.SecurityElement]::Escape($env:AH_TOAST_BODY)
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$xml.LoadXml(@'
<toast><visual><binding template="ToastGeneric"><text>__TITLE__</text><text>__BODY__</text></binding></visual></toast>
'@.Replace('__TITLE__', $title).Replace('__BODY__', $body))
$toast = New-Object Windows.UI.Notifications.ToastNotification $xml
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('android-harness').Show($toast)
"""

MAX_FIELD = 400


def _sanitize(value: str) -> str:
    """Drop control characters and clamp length.

    XML 1.0 forbids most control characters, so an app label containing one
    would make LoadXml throw and suppress the toast entirely — letting a
    hostile label silence the very notification that warns about it.
    """
    cleaned = "".join(ch for ch in value if ch >= " " or ch in "\t")
    return cleaned[:MAX_FIELD]


def notify(title: str, body: str) -> bool:
    """Best-effort toast. Returns False if the notification could not be shown."""
    try:
        env = dict(os.environ)
        env["AH_TOAST_TITLE"] = _sanitize(title)
        env["AH_TOAST_BODY"] = _sanitize(body)
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", _PS_TOAST],
            capture_output=True,
            shell=False,
            timeout=15,
            check=False,
            stdin=subprocess.DEVNULL,
            env=env,
        )
        return proc.returncode == 0
    except Exception:  # noqa: BLE001 - notification is best-effort by design
        return False


def _read_with_timeout(reader, timeout: float) -> str | None:
    """Call `reader()` on a daemon thread, giving up after `timeout` seconds.

    A blocking console read cannot be cancelled, so on timeout the thread is
    abandoned (daemon, so it never delays exit) and the console is marked
    unanswerable for the rest of the process.
    """
    result: list[str] = []

    def run() -> None:
        try:
            result.append(reader())
        except BaseException:  # noqa: BLE001 - includes KeyboardInterrupt raised
            pass  # in this thread; "no answer" is the only outcome that matters

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(timeout)
    return result[0] if result else None


def _ask_console(title: str, body: str, timeout: float | None = None) -> bool | None:
    """Prompt on the console device, not stdin.

    The CLI consumes stdin to read the agent's program, so sys.stdin is never a
    tty there. Without this, `mode = "confirm"` degenerates into always-deny and
    the toast asks a question nobody can answer.

    Windows needs the SEPARATE console devices CONIN$/CONOUT$. Opening "CON"
    read-write raises io.UnsupportedOperation ("not seekable") — and because
    that subclasses BOTH OSError and ValueError, a broad except silently turns
    this whole function into a no-op. Returns None when no console exists.
    """
    global _console_unanswerable
    if _console_unanswerable:
        return None

    timeout = APPROVAL_TIMEOUT_S if timeout is None else timeout
    prompt = (
        f"\n[android-harness] {title}\n  {body}\n"
        f"  Approve? [y/N] (denies automatically in {timeout:.0f}s) "
    )
    for out_dev, in_dev in (("CONOUT$", "CONIN$"), ("/dev/tty", "/dev/tty")):
        try:
            with open(out_dev, "w", encoding="utf-8", errors="replace") as out:
                out.write(prompt)
                out.flush()
            src = open(in_dev, "r", encoding="utf-8", errors="replace")
        except (OSError, ValueError):
            continue

        reply = _read_with_timeout(src.readline, timeout)
        if reply is None:
            # Leave `src` to the abandoned thread; closing it here would not
            # unblock the read and could break the handle mid-use.
            _console_unanswerable = True
            print(
                f"[android-harness] no answer in {timeout:.0f}s — denying. "
                "Run interactively to approve, or set ANDROID_HARNESS_UNATTENDED=1 "
                "to fail fast.",
                file=sys.stderr,
            )
            return None
        src.close()
        return reply.strip().lower() in {"y", "yes"}
    return None


def approve(title: str, body: str) -> bool:
    """Ask the human. Returns True only on an explicit yes.

    Always terminates: unattended runs deny at once, an unanswered console
    prompt denies after APPROVAL_TIMEOUT_S, and every other path denies.
    """
    if UNATTENDED:
        print(
            f"[android-harness] unattended — denying: {title}. {body}",
            file=sys.stderr,
        )
        return False

    notify(title, body)

    answer = _ask_console(title, body)
    if answer is not None:
        return answer

    # No console. Fall back to stdin only if it is genuinely interactive, and
    # still bounded -- input() blocks just as hard as a console read.
    if sys.stdin and sys.stdin.isatty():
        reply = _read_with_timeout(
            lambda: input(f"\n[android-harness] {title}\n  {body}\n  Approve? [y/N] "),
            APPROVAL_TIMEOUT_S,
        )
        return bool(reply) and reply.strip().lower() in {"y", "yes"}

    # Nobody can answer: refuse the irreversible action.
    return False
