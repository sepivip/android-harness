import pathlib

import pytest

from android_harness.config import load_config
from android_harness.errors import HarnessError


def _write(tmp_path: pathlib.Path, body: str) -> pathlib.Path:
    p = tmp_path / "device-profile.toml"
    p.write_text(body, encoding="utf-8")
    return p


def test_load_config_reads_all_fields(tmp_path):
    adb = tmp_path / "adb.exe"
    adb.write_bytes(b"")
    cfg_path = _write(
        tmp_path,
        f"""
[adb]
exe = {str(adb)!r}
[device]
serial = "ABC123"
name = "test phone"
[transport]
mode = "usb"
[capture]
long_edge = 1092
""",
    )
    cfg = load_config(cfg_path)
    assert cfg.serial == "ABC123"
    assert cfg.device_name == "test phone"
    assert cfg.transport == "usb"
    assert cfg.long_edge == 1092
    assert cfg.adb_exe == adb
    assert cfg.server_port is None


def test_load_config_rejects_missing_adb_binary(tmp_path):
    cfg_path = _write(
        tmp_path,
        """
[adb]
exe = "C:\\\\nope\\\\adb.exe"
[device]
serial = "ABC123"
""",
    )
    with pytest.raises(HarnessError, match="adb.exe not found"):
        load_config(cfg_path)


def test_load_config_rejects_placeholder_serial(tmp_path):
    adb = tmp_path / "adb.exe"
    adb.write_bytes(b"")
    cfg_path = _write(
        tmp_path,
        f"""
[adb]
exe = {str(adb)!r}
[device]
serial = "REPLACE_WITH_YOUR_SERIAL"
""",
    )
    with pytest.raises(HarnessError, match="still contains the placeholder"):
        load_config(cfg_path)


def test_load_config_missing_file_names_the_example(tmp_path):
    with pytest.raises(HarnessError, match="device-profile.example.toml"):
        load_config(tmp_path / "absent.toml")
