"""One command that verifies the entire chain.

Ported in spirit from phone-harness's --doctor: the single most valuable
ergonomic in a harness like this. Each check maps to a real, observed failure.
"""

from __future__ import annotations

from dataclasses import dataclass

from .adb import Adb
from .config import Config
from .errors import HarnessError

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
PROBE_PATH = "/sdcard/android-harness-probe"


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    detail: str


def check_path_rewrite(adb: Adb) -> Check:
    """Canary for Git Bash / MSYS rewriting POSIX paths in adb argv."""
    echoed = adb.shell(f"echo {PROBE_PATH}").strip()
    if echoed == PROBE_PATH:
        return Check("device paths not rewritten", True, echoed)
    return Check(
        "device paths not rewritten",
        False,
        f"expected {PROBE_PATH!r}, got {echoed!r} — a Git Bash/MSYS layer is "
        "rewriting POSIX paths in adb arguments. The harness must call adb via "
        "subprocess with shell=False.",
    )


def check_adb_pinned(cfg: Config, adb: Adb) -> Check:
    try:
        version = adb.text("version").splitlines()[0]
    except HarnessError as exc:
        return Check("adb runs", False, str(exc))
    return Check(
        f"adb ({cfg.source})", True, f"{cfg.adb_exe} — {version} — device {cfg.serial}"
    )


def check_device_ready(adb: Adb) -> Check:
    try:
        adb.require_ready()
    except HarnessError as exc:
        return Check("device authorized", False, str(exc))
    return Check("device authorized", True, "state=device")


def check_screencap(adb: Adb) -> Check:
    try:
        data = adb.exec_out("screencap", "-p")
    except HarnessError as exc:
        return Check("screencap PNG clean", False, str(exc))
    if data[:8] == PNG_SIGNATURE:
        return Check("screencap PNG clean", True, f"{len(data)} bytes")
    return Check(
        "screencap PNG clean",
        False,
        f"signature was {data[:8]!r}; expected {PNG_SIGNATURE!r}. If bytes 5-6 "
        "are 0d 0d, a pty inserted CR — use exec-out, never shell.",
    )


def check_ocr() -> Check:
    try:
        from .ocr import available_languages

        langs = available_languages()
    except Exception as exc:  # noqa: BLE001 - report, never crash doctor
        return Check("Windows OCR", False, f"unavailable: {exc}")
    if not langs:
        return Check(
            "Windows OCR",
            False,
            "no recognizer languages installed (rung 4 disabled; the tree still works)",
        )
    return Check("Windows OCR", True, ", ".join(langs))


def run_checks(cfg: Config, adb: Adb) -> list[Check]:
    checks = [check_adb_pinned(cfg, adb), check_device_ready(adb)]
    if checks[-1].ok:
        checks.append(check_path_rewrite(adb))
        checks.append(check_screencap(adb))
    checks.append(check_ocr())
    return checks


def format_report(checks: list[Check]) -> str:
    lines = [f"[{'PASS' if c.ok else 'FAIL'}] {c.name}: {c.detail}" for c in checks]
    failed = [c for c in checks if not c.ok]
    lines.append("")
    lines.append(
        "doctor: all checks passed"
        if not failed
        else f"doctor: {len(failed)} check(s) failed"
    )
    return "\n".join(lines)
