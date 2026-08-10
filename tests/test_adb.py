import pytest

from android_harness.adb import Adb
from android_harness.config import Config
from android_harness.errors import NoDeviceError, UnauthorizedError


def _cfg(tmp_path) -> Config:
    exe = tmp_path / "adb.exe"
    exe.write_bytes(b"")
    return Config(
        adb_exe=exe,
        serial="S1",
        device_name="t",
        transport="usb",
        long_edge=1092,
        server_port=None,
    )


def test_run_builds_serial_qualified_argv(tmp_path, monkeypatch):
    seen = {}

    class R:
        stdout, stderr, returncode = b"ok", b"", 0

    def fake_run(argv, **kw):
        seen["argv"] = argv
        seen["shell"] = kw.get("shell")
        return R()

    monkeypatch.setattr("android_harness.adb.subprocess.run", fake_run)
    out = Adb(_cfg(tmp_path)).run("get-state")

    assert out == b"ok"
    assert seen["argv"][1:4] == ["-s", "S1", "--exit-on-write-error"]
    assert seen["argv"][-1] == "get-state"
    assert seen["shell"] is False, "adb must never go through a shell"


def test_run_never_inherits_stdin(tmp_path, monkeypatch):
    """capture_output does NOT redirect stdin; an inheriting adb ate the
    agent's script out from under the CLI. Regression guard."""
    import subprocess

    seen = {}

    class R:
        stdout, stderr, returncode = b"", b"", 0

    monkeypatch.setattr(
        "android_harness.adb.subprocess.run",
        lambda argv, **kw: (seen.update(kw), R())[1],
    )
    Adb(_cfg(tmp_path)).run("get-state")
    assert seen["stdin"] is subprocess.DEVNULL


def test_state_maps_device_and_unauthorized(tmp_path, monkeypatch):
    for raw, expected in {"device": "device", "unauthorized": "unauthorized"}.items():
        monkeypatch.setattr(Adb, "text", lambda self, *a, _r=raw, **k: _r)
        assert Adb(_cfg(tmp_path)).state() == expected


def test_state_maps_unknown_output_to_absent(tmp_path, monkeypatch):
    monkeypatch.setattr(Adb, "text", lambda self, *a, **k: "something else")
    assert Adb(_cfg(tmp_path)).state() == "absent"


def test_require_ready_raises_actionable_unauthorized(tmp_path, monkeypatch):
    monkeypatch.setattr(Adb, "state", lambda self: "unauthorized")
    with pytest.raises(UnauthorizedError, match="Always allow from this computer"):
        Adb(_cfg(tmp_path)).require_ready()


def test_require_ready_raises_no_device(tmp_path, monkeypatch):
    monkeypatch.setattr(Adb, "state", lambda self: "absent")
    with pytest.raises(NoDeviceError):
        Adb(_cfg(tmp_path)).require_ready()


def test_require_ready_passes_when_device_present(tmp_path, monkeypatch):
    monkeypatch.setattr(Adb, "state", lambda self: "device")
    Adb(_cfg(tmp_path)).require_ready()
