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
    """An EXPLICIT path that doesn't exist is a mistake worth reporting."""
    with pytest.raises(HarnessError, match="device-profile.example.toml"):
        load_config(tmp_path / "absent.toml")


def test_no_profile_falls_back_to_autodetection(monkeypatch, tmp_path):
    """A profile is an override, not a prerequisite: with one phone attached
    there is nothing for the user to configure."""
    monkeypatch.chdir(tmp_path)  # no config/device-profile.toml here
    fake_adb = tmp_path / "adb.exe"
    fake_adb.write_bytes(b"")
    monkeypatch.setattr("android_harness.config.discover_adb", lambda: fake_adb)
    monkeypatch.setattr("android_harness.config.discover_serial", lambda _e: "AUTO123")

    cfg = load_config()
    assert cfg.serial == "AUTO123"
    assert cfg.adb_exe == fake_adb
    assert cfg.source == "auto-detected"
    assert cfg.long_edge == 1092


def test_profile_wins_over_autodetection(tmp_path, monkeypatch):
    adb = tmp_path / "adb.exe"
    adb.write_bytes(b"")
    cfg_path = _write(
        tmp_path,
        f"""
[adb]
exe = {str(adb)!r}
[device]
serial = "PINNED"
""",
    )
    monkeypatch.setattr(
        "android_harness.config.discover_serial",
        lambda _e: pytest.fail("autodetection ran despite a profile"),
    )
    assert load_config(cfg_path).serial == "PINNED"
    assert load_config(cfg_path).source == "profile"


def test_multiple_devices_refuse_to_guess():
    """Picking a phone at random is how an agent taps the wrong one."""
    from android_harness.config import SERIAL_ENV, discover_serial

    class FakeCompleted:
        stdout = b"List of devices attached\nAAA\tdevice\nBBB\tdevice\n"

    import android_harness.config as cfg_mod

    original = cfg_mod.subprocess.run
    cfg_mod.subprocess.run = lambda *a, **k: FakeCompleted()
    try:
        with pytest.raises(HarnessError, match="2 devices attached"):
            discover_serial(pathlib.Path("adb"))
        with pytest.raises(HarnessError, match=SERIAL_ENV):
            discover_serial(pathlib.Path("adb"))
    finally:
        cfg_mod.subprocess.run = original


def test_unauthorized_device_is_reported_as_a_human_step():
    from android_harness.config import discover_serial

    class FakeCompleted:
        stdout = b"List of devices attached\nAAA\tunauthorized\n"

    import android_harness.config as cfg_mod

    original = cfg_mod.subprocess.run
    cfg_mod.subprocess.run = lambda *a, **k: FakeCompleted()
    try:
        with pytest.raises(HarnessError, match="tap 'Allow'"):
            discover_serial(pathlib.Path("adb"))
    finally:
        cfg_mod.subprocess.run = original


def test_no_device_says_what_to_check():
    from android_harness.config import discover_serial
    from android_harness.errors import NoDeviceError

    class FakeCompleted:
        stdout = b"List of devices attached\n\n"

    import android_harness.config as cfg_mod

    original = cfg_mod.subprocess.run
    cfg_mod.subprocess.run = lambda *a, **k: FakeCompleted()
    try:
        with pytest.raises(NoDeviceError, match="DATA-capable"):
            discover_serial(pathlib.Path("adb"))
    finally:
        cfg_mod.subprocess.run = original
