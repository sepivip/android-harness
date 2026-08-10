"""The only module that runs adb.

Windows rules enforced here, not by callers:
  * shell=False with an argv list  -- Git Bash/MSYS would rewrite /sdcard/x
    into C:/Program Files/Git/sdcard/x if a shell ever saw these arguments.
  * exec-out for binary            -- `adb shell` is a pty and inserts 0x0d
    before every 0x0a, corrupting PNG bytes.
"""

from __future__ import annotations

import subprocess

from .config import Config
from .errors import AdbError, NoDeviceError, UnauthorizedError


class Adb:
    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg

    def _argv(self, *args: str) -> list[str]:
        return [
            str(self.cfg.adb_exe),
            "-s",
            self.cfg.serial,
            "--exit-on-write-error",
            *args,
        ]

    def run(self, *args: str, timeout: float = 15.0) -> bytes:
        try:
            proc = subprocess.run(
                self._argv(*args),
                capture_output=True,
                shell=False,
                timeout=timeout,
                check=False,
                # capture_output does NOT redirect stdin -- the child inherits
                # it and adb will happily consume it. In the CLI that silently
                # ate the agent's script before sys.stdin.read() saw it: the
                # program ran as "" with exit 0 and no output. Never inherit.
                stdin=subprocess.DEVNULL,
            )
        except subprocess.TimeoutExpired as exc:
            raise AdbError(f"adb {' '.join(args)} timed out after {timeout}s") from exc
        if proc.returncode != 0:
            detail = proc.stderr.decode("utf-8", errors="replace").strip()
            raise AdbError(f"adb {' '.join(args)} failed: {detail}")
        return proc.stdout

    def text(self, *args: str, timeout: float = 15.0) -> str:
        return self.run(*args, timeout=timeout).decode("utf-8", errors="replace").strip()

    def shell(self, *args: str, timeout: float = 15.0) -> str:
        return self.text("shell", *args, timeout=timeout)

    def exec_out(self, *args: str, timeout: float = 30.0) -> bytes:
        return self.run("exec-out", *args, timeout=timeout)

    def state(self) -> str:
        try:
            value = self.text("get-state")
        except AdbError as exc:
            msg = str(exc).lower()
            if "unauthorized" in msg:
                return "unauthorized"
            if "not found" in msg or "no devices" in msg or "offline" in msg:
                return "absent"
            raise
        return value if value in {"device", "unauthorized", "offline"} else "absent"

    def require_ready(self) -> None:
        state = self.state()
        if state == "device":
            return
        if state == "unauthorized":
            raise UnauthorizedError(
                f"Device {self.cfg.serial} is attached but not authorized. "
                "On the phone, tap 'Allow' on the USB debugging prompt and tick "
                "'Always allow from this computer'. This needs a human; it is "
                "never retried automatically."
            )
        raise NoDeviceError(
            f"Device {self.cfg.serial} is {state}. Check the cable (data-capable, "
            "not charge-only), the USB port, and that the phone is unlocked."
        )
