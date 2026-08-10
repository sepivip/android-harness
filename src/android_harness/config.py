"""Load the local device profile. Never contains committed secrets."""

from __future__ import annotations

import pathlib
import tomllib
from dataclasses import dataclass

from .errors import HarnessError

PLACEHOLDER_SERIAL = "REPLACE_WITH_YOUR_SERIAL"
DEFAULT_CONFIG = pathlib.Path("config/device-profile.toml")


@dataclass(frozen=True)
class Config:
    adb_exe: pathlib.Path
    serial: str
    device_name: str
    transport: str
    long_edge: int
    server_port: int | None


def load_config(path: pathlib.Path | None = None) -> Config:
    path = pathlib.Path(path) if path else DEFAULT_CONFIG
    if not path.exists():
        raise HarnessError(
            f"No device profile at {path}. "
            "Copy config/device-profile.example.toml to config/device-profile.toml "
            "and fill in your serial and adb path."
        )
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
    )
