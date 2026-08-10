"""Device configuration: auto-detected by default, pinned by profile when needed.

A profile is an override, not a prerequisite. With one phone plugged in there is
nothing to configure -- `adb devices` already knows the serial, and adb itself
is findable. Writing a config file to state facts the machine can observe is
friction that buys nothing.

The profile earns its keep when the machine is ambiguous: several devices
attached, or several adb binaries where the wrong one would own the server.
"""

from __future__ import annotations

import glob
import os
import pathlib
import re
import shutil
import subprocess
import tomllib
from dataclasses import dataclass

from .errors import HarnessError, NoDeviceError

PLACEHOLDER_SERIAL = "REPLACE_WITH_YOUR_SERIAL"
DEFAULT_CONFIG = pathlib.Path("config/device-profile.toml")

ADB_ENV = "ANDROID_HARNESS_ADB"
SERIAL_ENV = "ANDROID_HARNESS_SERIAL"

#: Searched in order. PATH is last on purpose: Android Studio, scrcpy,
#: BlueStacks and Play Games each ship an adb, and whichever starts the server
#: first owns it -- so a deliberate location beats whatever PATH happens to
#: resolve. `doctor` always reports which binary was chosen.
_ADB_CANDIDATES = (
    "{LOCALAPPDATA}/Android/Sdk/platform-tools/adb.exe",
    "{ANDROID_HOME}/platform-tools/adb.exe",
    "{ANDROID_SDK_ROOT}/platform-tools/adb.exe",
    "{ANDROID_HOME}/platform-tools/adb",
    "{ANDROID_SDK_ROOT}/platform-tools/adb",
    "{LOCALAPPDATA}/Microsoft/WinGet/Packages/Genymobile.scrcpy*/*/adb.exe",
    "{HOME}/Library/Android/sdk/platform-tools/adb",
    "{HOME}/Android/Sdk/platform-tools/adb",
)


@dataclass(frozen=True)
class Config:
    adb_exe: pathlib.Path
    serial: str
    device_name: str
    transport: str
    long_edge: int
    server_port: int | None
    #: "profile" or "auto-detected" — surfaced by `doctor` so it is never a
    #: mystery which adb and which device the harness settled on.
    source: str = "profile"
    #: Directory the profile was loaded from. All harness state (session
    #: ledger, policy, links) is anchored here rather than to the process CWD,
    #: so a crash recovery started from a different directory still finds the
    #: previous session's ledger and hands the phone back as it was found.
    config_dir: pathlib.Path = pathlib.Path("config")

    @property
    def ledger_path(self) -> pathlib.Path:
        return self.config_dir / "session-ledger.json"

    @property
    def policy_path(self) -> pathlib.Path:
        return self.config_dir / "policy.toml"


def discover_adb() -> pathlib.Path | None:
    """Find an adb binary without a config file. None if nothing plausible."""
    override = os.environ.get(ADB_ENV)
    if override and pathlib.Path(override).exists():
        return pathlib.Path(override)

    env = {
        "LOCALAPPDATA": os.environ.get("LOCALAPPDATA", ""),
        "ANDROID_HOME": os.environ.get("ANDROID_HOME", ""),
        "ANDROID_SDK_ROOT": os.environ.get("ANDROID_SDK_ROOT", ""),
        "HOME": os.path.expanduser("~"),
    }
    for template in _ADB_CANDIDATES:
        try:
            pattern = template.format(**env)
        except KeyError:  # pragma: no cover - template typo guard
            continue
        if "{" in pattern or pattern.startswith(("/", "\\")) and not env["HOME"]:
            continue
        for match in sorted(glob.glob(pattern), reverse=True):  # newest version
            candidate = pathlib.Path(match)
            if candidate.is_file():
                return candidate

    found = shutil.which("adb")
    return pathlib.Path(found) if found else None


def discover_serial(adb_exe: pathlib.Path) -> str:
    """The serial of the one attached device.

    Raises rather than guessing when the answer is ambiguous or the device
    needs a human — picking a device at random is how an agent taps the wrong
    phone.
    """
    override = os.environ.get(SERIAL_ENV)
    if override:
        return override

    try:
        proc = subprocess.run(
            [str(adb_exe), "devices"],
            capture_output=True,
            shell=False,
            stdin=subprocess.DEVNULL,
            timeout=20,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise HarnessError(f"Could not run {adb_exe}: {exc}") from exc

    ready, unauthorized, offline = [], [], []
    for line in proc.stdout.decode("utf-8", errors="replace").splitlines()[1:]:
        match = re.match(r"^(\S+)\s+(device|unauthorized|offline)\b", line.strip())
        if not match:
            continue
        {"device": ready, "unauthorized": unauthorized, "offline": offline}[
            match.group(2)
        ].append(match.group(1))

    if len(ready) == 1:
        return ready[0]
    if len(ready) > 1:
        raise HarnessError(
            f"{len(ready)} devices attached ({', '.join(ready)}). Pick one with "
            f"{SERIAL_ENV}=<serial>, or write a device profile "
            f"({DEFAULT_CONFIG}) — the harness will not guess which phone to drive."
        )
    if unauthorized:
        raise HarnessError(
            f"Device {unauthorized[0]} is attached but not authorized. On the "
            "phone, tap 'Allow' on the USB debugging prompt and tick 'Always "
            "allow from this computer'. This needs a human; it is never retried."
        )
    if offline:
        raise NoDeviceError(
            f"Device {offline[0]} is offline. Replug it, or try "
            f"`{adb_exe} reconnect device`."
        )
    raise NoDeviceError(
        "No Android device attached. Plug one in with a DATA-capable cable "
        "(not charge-only) and enable Settings > Developer options > USB "
        "debugging."
    )


def autodetect_config() -> Config:
    """Build a Config from what is actually attached, with no profile."""
    adb_exe = discover_adb()
    if adb_exe is None:
        raise HarnessError(
            "Could not find adb. Install Android platform-tools, or set "
            f"{ADB_ENV}=<absolute path to adb>, or write a device profile "
            f"({DEFAULT_CONFIG}) — see config/device-profile.example.toml."
        )
    serial = discover_serial(adb_exe)
    return Config(
        adb_exe=adb_exe,
        serial=serial,
        device_name=serial,
        transport="usb",
        long_edge=1092,
        server_port=None,
        source="auto-detected",
        config_dir=DEFAULT_CONFIG.parent.resolve(),
    )


def load_config(path: pathlib.Path | None = None) -> Config:
    """Load a device profile, or auto-detect when there isn't one."""
    explicit = path is not None
    path = pathlib.Path(path) if path else DEFAULT_CONFIG
    if not path.exists():
        if explicit:
            raise HarnessError(
                f"No device profile at {path}. Copy "
                "config/device-profile.example.toml and fill in your values."
            )
        return autodetect_config()
    data = tomllib.loads(path.read_text(encoding="utf-8"))

    adb_exe = pathlib.Path(data.get("adb", {}).get("exe", ""))
    if not adb_exe.exists():
        raise HarnessError(
            f"adb.exe not found at {adb_exe}. Set [adb].exe in {path} to an "
            "absolute path to platform-tools adb.exe (>= 36.0.0)."
        )

    serial = data.get("device", {}).get("serial", "")
    if serial == PLACEHOLDER_SERIAL or not serial:
        raise HarnessError(
            f"{path} still contains the placeholder serial. "
            "Run your pinned adb.exe devices and paste the real serial."
        )

    return Config(
        adb_exe=adb_exe,
        serial=serial,
        device_name=data.get("device", {}).get("name", serial),
        transport=data.get("transport", {}).get("mode", "usb"),
        long_edge=int(data.get("capture", {}).get("long_edge", 1092)),
        server_port=data.get("adb", {}).get("server_port"),
        config_dir=path.parent.resolve(),
    )
