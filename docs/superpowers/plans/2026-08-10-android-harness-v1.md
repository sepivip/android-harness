# android-harness v1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a Windows-hosted harness that lets an LLM agent drive a real Android phone over pure ADB — with nothing installed on the phone — exposing tap/type/navigate, a cost-reporting perception ladder, a safety gate, a reversible session, and HTML replay, through both a heredoc CLI and an MCP server.

**Architecture:** One Python core (`src/android_harness/`) of small single-responsibility modules sitting on a pinned `adb.exe` invoked via `subprocess(shell=False)`. Two thin wrappers expose it: a heredoc CLI that `exec`s an agent script with helpers pre-imported, and an MCP stdio server. Perception escalates through rungs and returns a cost receipt; every action passes a safety gate; every changed device setting is journaled for restore.

**Tech Stack:** Python 3.13 · `uv` (project + lockfile) · Pillow 12.3.0 (resize/crop/set-of-mark) · `winrt-Windows.Media.Ocr` 3.2.1 (rung 4) · `mcp` 2.0.0 (optional extra) · pytest 9.1.1 · pinned Android platform-tools ≥ 36.0.0.

**Spec:** `docs/superpowers/specs/2026-08-10-android-harness-design.md` — read it before starting.

---

## Global Constraints

Every task's requirements implicitly include this section.

- **Never route adb through a POSIX shell.** Git Bash/MSYS rewrites `/sdcard/x` → `C:/Program Files/Git/sdcard/x`. All adb calls use `subprocess.run([...], shell=False)` with an argument list. Never `shell=True`, never a shell string.
- **Never pass binary through PowerShell.** It injects a BOM, `U+FFFD`, and CRLF. Binary bytes come back only via Python `subprocess` `.stdout`.
- **Always `exec-out`, never `shell`, for binary.** `adb shell` (pty) inserts `0x0d` before every `0x0a`. Verified-good PNG signature is exactly `89 50 4E 47 0D 0A 1A 0A`.
- **adb is always resolved from the config file's absolute path**, never from `PATH`. Every invocation is serial-qualified with `-s <serial>`.
- **Nothing is installed on the phone.** v1 is Tier 0 only. The single exception is the ephemeral scrcpy-clipboard escalation for non-ASCII text (Task 12), which pushes a jar to `/data/local/tmp` and tears it down.
- **Never defeat a security boundary.** No FLAG_SECURE bypass, no Play Integrity spoofing, no hiding `adb_enabled`, no evading app debug checks. Detect and report only.
- **Repo hygiene:** no device serial, real package names, screenshots, trees, or run artifacts may ever be committed. They are gitignored; `.example` templates are committed.
- **Dependency policy:** do not add dependencies beyond those listed in Tech Stack without explicit approval. Prefer the standard library. `mcp` is an optional extra, not a core dependency.
- **Python version floor:** 3.13. Pin exact versions in `uv.lock`; commit the lockfile.
- **Every test that touches a real device must be marked `@pytest.mark.device` and skipped by default** so the suite runs green with no phone attached.

---

## File Structure

```
pyproject.toml                     uv project, deps, entry points, pytest markers
src/android_harness/
  config.py        Load device-profile.toml + policy.toml; resolve adb path
  adb.py           The ONLY place subprocess touches adb. Bytes in/out.
  errors.py        Typed exceptions (Unauthorized, NoDevice, CaptureProtected, GateDenied)
  device.py        Device facts: geometry, build props, focus, power, IME state
  session.py       Reversible-session ledger: read-before-write, journal, restore
  capture.py       screencap -> validated PNG -> downscaled frame + scale factor
  tree.py          uiautomator dump -> parse -> distill -> find/ancestor resolution
  settle.py        "screen stopped changing" gate (dhash + tree hash)
  ocr.py           Windows.Media.Ocr wrapper (rung 4), language probe
  perceive.py      The rung ladder + receipts + set-of-mark rendering
  verbs.py         The ~14 actions, built on adb/tree/capture
  safety.py        Action classification, gate, redaction
  toast.py         Windows toast with Approve/Deny
  replay.py        Step recorder -> one self-contained HTML file
  doctor.py        End-to-end chain diagnostics
  cli.py           heredoc entry point: exec agent script with helpers in scope
  mcp_server.py    MCP stdio server (optional extra)
  helpers.py       The namespace pre-imported into agent scripts
agent-workspace/
  agent_helpers.py Agent-editable helpers, auto-loaded into every script
tests/             Mirrors src/, one test module per source module
```

**Build order rationale:** Tasks 1–4 make the transport provable (`doctor` works before any verb exists). Tasks 5–9 build perception bottom-up. Tasks 10–13 build action + safety. Tasks 14–16 expose it to agents. Each task ends with a working, committed, independently testable deliverable.

---

## Task 1: Project skeleton, config loading, and typed errors

**Files:**
- Create: `pyproject.toml`, `src/android_harness/__init__.py`, `src/android_harness/errors.py`, `src/android_harness/config.py`
- Test: `tests/test_config.py`

**Interfaces:**
- Consumes: nothing (first task)
- Produces:
  - `errors.HarnessError`, `errors.NoDeviceError`, `errors.UnauthorizedError`, `errors.AdbError`, `errors.CaptureProtectedError`, `errors.GateDeniedError` — all subclass `HarnessError`
  - `config.Config` dataclass with fields: `adb_exe: pathlib.Path`, `serial: str`, `device_name: str`, `transport: str`, `long_edge: int`, `server_port: int | None`
  - `config.load_config(path: pathlib.Path | None = None) -> Config`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_config.py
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
    cfg_path = _write(tmp_path, f"""
[adb]
exe = {str(adb)!r}
[device]
serial = "ABC123"
name = "test phone"
[transport]
mode = "usb"
[capture]
long_edge = 1092
""")
    cfg = load_config(cfg_path)
    assert cfg.serial == "ABC123"
    assert cfg.device_name == "test phone"
    assert cfg.transport == "usb"
    assert cfg.long_edge == 1092
    assert cfg.adb_exe == adb
    assert cfg.server_port is None


def test_load_config_rejects_missing_adb_binary(tmp_path):
    cfg_path = _write(tmp_path, """
[adb]
exe = "C:\\\\nope\\\\adb.exe"
[device]
serial = "ABC123"
""")
    with pytest.raises(HarnessError, match="adb.exe not found"):
        load_config(cfg_path)


def test_load_config_rejects_placeholder_serial(tmp_path):
    adb = tmp_path / "adb.exe"
    adb.write_bytes(b"")
    cfg_path = _write(tmp_path, f"""
[adb]
exe = {str(adb)!r}
[device]
serial = "REPLACE_WITH_YOUR_SERIAL"
""")
    with pytest.raises(HarnessError, match="still contains the placeholder"):
        load_config(cfg_path)


def test_load_config_missing_file_names_the_example(tmp_path):
    with pytest.raises(HarnessError, match="device-profile.example.toml"):
        load_config(tmp_path / "absent.toml")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_config.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'android_harness'`

- [ ] **Step 3: Write `pyproject.toml`**

```toml
[project]
name = "android-harness"
version = "0.1.0"
description = "Let your agent drive your Android phone from Windows over ADB"
requires-python = ">=3.13"
dependencies = [
    "pillow==12.3.0",
    "winrt-Windows.Media.Ocr==3.2.1",
    "winrt-Windows.Graphics.Imaging==3.2.1",
    "winrt-Windows.Storage.Streams==3.2.1",
    "winrt-Windows.Globalization==3.2.1",
]

[project.optional-dependencies]
mcp = ["mcp==2.0.0"]

[project.scripts]
android-harness = "android_harness.cli:main"

[dependency-groups]
dev = ["pytest==9.1.1"]

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["src/android_harness"]

[tool.pytest.ini_options]
testpaths = ["tests"]
markers = [
    "device: requires a real Android device attached (deselected by default)",
]
addopts = "-m 'not device'"
```

- [ ] **Step 4: Write `src/android_harness/errors.py`**

```python
"""Typed errors. Every failure the agent can act on has its own class."""


class HarnessError(Exception):
    """Base for every android-harness failure."""


class AdbError(HarnessError):
    """An adb invocation failed or returned unusable output."""


class NoDeviceError(HarnessError):
    """No device is attached, or the configured serial is not present."""


class UnauthorizedError(HarnessError):
    """Device is attached but USB debugging is not authorized.

    This is a human-in-the-loop state, never a retryable error.
    """


class CaptureProtectedError(HarnessError):
    """The screen is capture-protected (FLAG_SECURE). We report, never bypass."""


class GateDeniedError(HarnessError):
    """The safety gate denied an irreversible action."""
```

- [ ] **Step 5: Write `src/android_harness/config.py`**

```python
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
```

- [ ] **Step 6: Create the empty package marker**

```python
# src/android_harness/__init__.py
"""android-harness: drive a real Android phone from Windows over ADB."""

__version__ = "0.1.0"
```

- [ ] **Step 7: Run tests to verify they pass**

Run: `uv run pytest tests/test_config.py -v`
Expected: PASS (4 passed)

- [ ] **Step 8: Commit**

```bash
git add pyproject.toml uv.lock src/android_harness/ tests/test_config.py
git commit -m "feat: project skeleton, typed errors, device profile loading"
```

---

## Task 2: The adb transport

The single place `subprocess` touches adb. Every Global Constraint about shells and binary lives here.

**Files:**
- Create: `src/android_harness/adb.py`
- Test: `tests/test_adb.py`

**Interfaces:**
- Consumes: `config.Config`, `errors.{AdbError, NoDeviceError, UnauthorizedError}`
- Produces:
  - `adb.Adb(cfg: Config)` with methods:
    - `run(*args: str, timeout: float = 15.0) -> bytes` — serial-qualified, returns raw stdout
    - `text(*args: str, timeout: float = 15.0) -> str` — UTF-8 decoded, `errors="replace"`, stripped
    - `shell(*args: str, timeout: float = 15.0) -> str` — `shell` subcommand, text
    - `exec_out(*args: str, timeout: float = 30.0) -> bytes` — `exec-out` subcommand, binary-safe
    - `state() -> str` — one of `"device"`, `"unauthorized"`, `"offline"`, `"absent"`
    - `require_ready() -> None` — raises `UnauthorizedError` / `NoDeviceError` with actionable text

- [ ] **Step 1: Write the failing test**

```python
# tests/test_adb.py
import pathlib
import pytest
from android_harness.adb import Adb
from android_harness.config import Config
from android_harness.errors import NoDeviceError, UnauthorizedError


def _cfg(tmp_path) -> Config:
    exe = tmp_path / "adb.exe"
    exe.write_bytes(b"")
    return Config(adb_exe=exe, serial="S1", device_name="t",
                  transport="usb", long_edge=1092, server_port=None)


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


def test_state_maps_device_and_unauthorized(tmp_path, monkeypatch):
    replies = {"device\n": "device", "unauthorized\n": "unauthorized"}
    for raw, expected in replies.items():
        monkeypatch.setattr(Adb, "text", lambda self, *a, **k: raw.strip())
        assert Adb(_cfg(tmp_path)).state() == expected


def test_require_ready_raises_actionable_unauthorized(tmp_path, monkeypatch):
    monkeypatch.setattr(Adb, "state", lambda self: "unauthorized")
    with pytest.raises(UnauthorizedError, match="Always allow from this computer"):
        Adb(_cfg(tmp_path)).require_ready()


def test_require_ready_raises_no_device(tmp_path, monkeypatch):
    monkeypatch.setattr(Adb, "state", lambda self: "absent")
    with pytest.raises(NoDeviceError):
        Adb(_cfg(tmp_path)).require_ready()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_adb.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'android_harness.adb'`

- [ ] **Step 3: Write the implementation**

```python
# src/android_harness/adb.py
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
        return [str(self.cfg.adb_exe), "-s", self.cfg.serial,
                "--exit-on-write-error", *args]

    def run(self, *args: str, timeout: float = 15.0) -> bytes:
        try:
            proc = subprocess.run(
                self._argv(*args),
                capture_output=True, shell=False, timeout=timeout, check=False,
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
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_adb.py -v`
Expected: PASS (5 passed)

- [ ] **Step 5: Commit**

```bash
git add src/android_harness/adb.py tests/test_adb.py
git commit -m "feat: adb transport with Windows shell and binary safety rules"
```

---

## Task 3: Device facts

**Files:**
- Create: `src/android_harness/device.py`
- Test: `tests/test_device.py`

**Interfaces:**
- Consumes: `adb.Adb`
- Produces:
  - `device.Geometry` dataclass: `width: int`, `height: int`, `density: int`
  - `device.DeviceFacts` dataclass: `manufacturer, model, release, sdk, fingerprint, security_patch: str`, `geometry: Geometry`
  - `device.facts(adb: Adb) -> DeviceFacts`
  - `device.geometry(adb: Adb) -> Geometry`
  - `device.state_probe(adb: Adb) -> dict[str, str]` — rung 0; keys `activity`, `focus`, `ime_shown`, `wakefulness`; **one** adb invocation

- [ ] **Step 1: Write the failing test**

```python
# tests/test_device.py
from android_harness.device import Geometry, geometry, state_probe, parse_state_probe


class FakeAdb:
    def __init__(self, replies): self.replies, self.calls = replies, []
    def shell(self, *args, **kw):
        self.calls.append(args)
        return self.replies.pop(0)


def test_geometry_parses_wm_output():
    adb = FakeAdb(["Physical size: 1080x2400\nPhysical density: 420"])
    assert geometry(adb) == Geometry(width=1080, height=2400, density=420)


def test_geometry_prefers_override_when_present():
    adb = FakeAdb([
        "Physical size: 1080x2400\nOverride size: 720x1600\n"
        "Physical density: 420\nOverride density: 320"
    ])
    assert geometry(adb) == Geometry(width=720, height=1600, density=320)


def test_state_probe_uses_exactly_one_adb_call():
    adb = FakeAdb(["topResumedActivity=A{com.x/.Main}\n"
                   "mCurrentFocus=Window{1 u0 com.x/.Main}\n"
                   "mInputShown=true\nmWakefulness=Awake"])
    result = state_probe(adb)
    assert len(adb.calls) == 1, "rung 0 must batch into one invocation"
    assert result["ime_shown"] == "true"
    assert result["wakefulness"] == "Awake"
    assert "com.x/.Main" in result["activity"]


def test_parse_state_probe_tolerates_missing_lines():
    parsed = parse_state_probe("mWakefulness=Asleep")
    assert parsed["wakefulness"] == "Asleep"
    assert parsed["activity"] == ""
    assert parsed["ime_shown"] == "false"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_device.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'android_harness.device'`

- [ ] **Step 3: Write the implementation**

```python
# src/android_harness/device.py
"""Device facts and the rung-0 state probe.

The state probe is deliberately ONE adb invocation: a bare adb round-trip costs
35-70 ms on this hardware, so four separate dumpsys calls would cost more than
the screenshot they are meant to contextualise.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .adb import Adb

_STATE_PROBE_CMD = (
    "dumpsys activity activities | grep -m1 -E 'topResumedActivity|mResumedActivity'; "
    "dumpsys window | grep -m1 mCurrentFocus; "
    "dumpsys input_method | grep -m1 mInputShown; "
    "dumpsys power | grep -m1 mWakefulness="
)


@dataclass(frozen=True)
class Geometry:
    width: int
    height: int
    density: int


@dataclass(frozen=True)
class DeviceFacts:
    manufacturer: str
    model: str
    release: str
    sdk: str
    fingerprint: str
    security_patch: str
    geometry: Geometry


def geometry(adb: Adb) -> Geometry:
    raw = adb.shell("wm", "size") + "\n" + adb.shell("wm", "density") \
        if False else adb.shell("wm size; wm density")
    size = re.search(r"Override size:\s*(\d+)x(\d+)", raw) or \
        re.search(r"Physical size:\s*(\d+)x(\d+)", raw)
    dens = re.search(r"Override density:\s*(\d+)", raw) or \
        re.search(r"Physical density:\s*(\d+)", raw)
    if not size or not dens:
        raise ValueError(f"could not parse geometry from: {raw!r}")
    return Geometry(int(size.group(1)), int(size.group(2)), int(dens.group(1)))


def facts(adb: Adb) -> DeviceFacts:
    props = adb.shell(
        "getprop ro.product.manufacturer; getprop ro.product.model; "
        "getprop ro.build.version.release; getprop ro.build.version.sdk; "
        "getprop ro.build.fingerprint; getprop ro.build.version.security_patch"
    ).splitlines()
    while len(props) < 6:
        props.append("")
    return DeviceFacts(*[p.strip() for p in props[:6]], geometry=geometry(adb))


def parse_state_probe(raw: str) -> dict[str, str]:
    activity = re.search(r"(?:topResumedActivity|mResumedActivity)=\S+\s+(\S+)", raw)
    focus = re.search(r"mCurrentFocus=\S+\s+\S+\s+(\S+)", raw)
    ime = re.search(r"mInputShown=(\w+)", raw)
    wake = re.search(r"mWakefulness=(\w+)", raw)
    return {
        "activity": activity.group(1) if activity else "",
        "focus": focus.group(1).rstrip("}") if focus else "",
        "ime_shown": ime.group(1) if ime else "false",
        "wakefulness": wake.group(1) if wake else "",
    }


def state_probe(adb: Adb) -> dict[str, str]:
    return parse_state_probe(adb.shell(_STATE_PROBE_CMD))
```

- [ ] **Step 4: Simplify `geometry` (remove the dead branch left by the sketch)**

Replace the first statement of `geometry` with exactly:

```python
    raw = adb.shell("wm size; wm density")
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `uv run pytest tests/test_device.py -v`
Expected: PASS (4 passed)

- [ ] **Step 6: Commit**

```bash
git add src/android_harness/device.py tests/test_device.py
git commit -m "feat: device facts and single-invocation rung-0 state probe"
```

---

## Task 4: `doctor` — prove the whole chain before building on it

**Files:**
- Create: `src/android_harness/doctor.py`
- Test: `tests/test_doctor.py`

**Interfaces:**
- Consumes: `config.Config`, `adb.Adb`, `device.facts`
- Produces:
  - `doctor.Check` dataclass: `name: str`, `ok: bool`, `detail: str`
  - `doctor.run_checks(cfg: Config, adb: Adb) -> list[Check]`
  - `doctor.format_report(checks: list[Check]) -> str`
  - `doctor.check_path_rewrite(adb: Adb) -> Check` — the Git Bash/MSYS canary

- [ ] **Step 1: Write the failing test**

```python
# tests/test_doctor.py
from android_harness.doctor import Check, check_path_rewrite, format_report


class FakeAdb:
    def __init__(self, reply): self.reply = reply
    def shell(self, *a, **k): return self.reply


def test_path_rewrite_check_passes_when_path_survives():
    check = check_path_rewrite(FakeAdb("/sdcard/android-harness-probe"))
    assert check.ok is True


def test_path_rewrite_check_fails_on_msys_mangling():
    check = check_path_rewrite(FakeAdb("C:/Program Files/Git/sdcard/android-harness-probe"))
    assert check.ok is False
    assert "MSYS" in check.detail or "Git Bash" in check.detail


def test_format_report_marks_failures_visibly():
    text = format_report([Check("adb pinned", True, "ok"),
                          Check("device authorized", False, "tap Allow")])
    assert "PASS" in text and "FAIL" in text
    assert "tap Allow" in text
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_doctor.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'android_harness.doctor'`

- [ ] **Step 3: Write the implementation**

```python
# src/android_harness/doctor.py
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
        "device paths not rewritten", False,
        f"expected {PROBE_PATH!r}, got {echoed!r} — a Git Bash/MSYS layer is "
        "rewriting POSIX paths in adb arguments. The harness must call adb via "
        "subprocess with shell=False.",
    )


def check_adb_pinned(cfg: Config, adb: Adb) -> Check:
    try:
        version = adb.text("version").splitlines()[0]
    except HarnessError as exc:
        return Check("adb runs", False, str(exc))
    return Check("adb pinned", True, f"{cfg.adb_exe} — {version}")


def check_device_ready(adb: Adb) -> Check:
    try:
        adb.require_ready()
    except HarnessError as exc:
        return Check("device authorized", False, str(exc))
    return Check("device authorized", True, "state=device")


def check_screencap(adb: Adb) -> Check:
    data = adb.exec_out("screencap", "-p")
    if data[:8] == PNG_SIGNATURE:
        return Check("screencap PNG clean", True, f"{len(data)} bytes")
    return Check(
        "screencap PNG clean", False,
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
        return Check("Windows OCR", False, "no recognizer languages installed")
    return Check("Windows OCR", True, ", ".join(langs))


def run_checks(cfg: Config, adb: Adb) -> list[Check]:
    checks = [check_adb_pinned(cfg, adb), check_device_ready(adb)]
    if checks[-1].ok:
        checks.append(check_path_rewrite(adb))
        checks.append(check_screencap(adb))
    checks.append(check_ocr())
    return checks


def format_report(checks: list[Check]) -> str:
    lines = []
    for c in checks:
        lines.append(f"[{'PASS' if c.ok else 'FAIL'}] {c.name}: {c.detail}")
    failed = [c for c in checks if not c.ok]
    lines.append("")
    lines.append("doctor: all checks passed" if not failed
                 else f"doctor: {len(failed)} check(s) failed")
    return "\n".join(lines)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_doctor.py -v`
Expected: PASS (3 passed)

- [ ] **Step 5: Add a real-device smoke test**

```python
# append to tests/test_doctor.py
import pytest
from android_harness.adb import Adb
from android_harness.config import load_config
from android_harness.doctor import run_checks, format_report


@pytest.mark.device
def test_doctor_passes_against_real_device():
    cfg = load_config()
    checks = run_checks(cfg, Adb(cfg))
    report = format_report(checks)
    assert all(c.ok for c in checks), report
```

- [ ] **Step 6: Run the device test against your phone**

Run: `uv run pytest tests/test_doctor.py -m device -v`
Expected: PASS. If `Windows OCR` reports only `en-US`, that is expected and correct (see spec §5).

- [ ] **Step 7: Commit**

```bash
git add src/android_harness/doctor.py tests/test_doctor.py
git commit -m "feat: doctor verifies adb, authorization, path rewriting, capture and OCR"
```

---

## Task 5: Capture — validated PNG to downscaled frame

**Files:**
- Create: `src/android_harness/capture.py`
- Test: `tests/test_capture.py`

**Interfaces:**
- Consumes: `adb.Adb`, `errors.AdbError`
- Produces:
  - `capture.Frame` dataclass: `png: bytes`, `width: int`, `height: int`, `device_width: int`, `device_height: int`, `scale: float`
  - `capture.Frame.to_device(x: float, y: float) -> tuple[int, int]` — image space → device pixels
  - `capture.grab(adb: Adb, long_edge: int = 1092) -> Frame`
  - `capture.validate_png(data: bytes) -> None` — raises `AdbError` naming the pty-CR cause
  - `capture.is_capture_protected(frame: Frame) -> bool`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_capture.py
import io
import pytest
from PIL import Image
from android_harness.capture import Frame, validate_png, is_capture_protected, downscale
from android_harness.errors import AdbError


def _png(w, h, color=(30, 90, 200)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), color).save(buf, format="PNG")
    return buf.getvalue()


def test_validate_png_accepts_clean_signature():
    validate_png(_png(4, 4))


def test_validate_png_names_the_pty_cause():
    corrupted = b"\x89PNG\r\r\n\x1a" + _png(4, 4)[8:]
    with pytest.raises(AdbError, match="exec-out"):
        validate_png(corrupted)


def test_downscale_preserves_aspect_and_reports_scale():
    frame = downscale(_png(1080, 2400), long_edge=1200)
    assert frame.height == 1200
    assert frame.width == 540
    assert frame.device_width == 1080 and frame.device_height == 2400
    assert frame.scale == pytest.approx(2.0)


def test_to_device_maps_image_space_back_to_pixels():
    frame = downscale(_png(1080, 2400), long_edge=1200)
    assert frame.to_device(270, 600) == (540, 1200)


def test_capture_protected_detects_uniform_black():
    assert is_capture_protected(downscale(_png(200, 400, (0, 0, 0)))) is True


def test_capture_protected_false_for_normal_screen():
    img = Image.new("RGB", (200, 400))
    for x in range(200):
        for y in range(400):
            img.putpixel((x, y), (x % 256, y % 256, (x * y) % 256))
    buf = io.BytesIO(); img.save(buf, format="PNG")
    assert is_capture_protected(downscale(buf.getvalue())) is False
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_capture.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'android_harness.capture'`

- [ ] **Step 3: Write the implementation**

```python
# src/android_harness/capture.py
"""Screen capture: adb bytes -> validated PNG -> downscaled reasoning frame.

Measured on the reference device: exec-out screencap -p is ~350 ms for a
154 KB PNG at 1080x2400. Raw screencap is ~1030 ms for 10.3 MB -- three times
slower on USB 2.0 -- so PNG is the only path here.
"""
from __future__ import annotations

import collections
import io
import math
from dataclasses import dataclass

from PIL import Image

from .adb import Adb
from .errors import AdbError

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
UNIQUE_COLOR_FLOOR = 16
ENTROPY_FLOOR_BITS = 1.0


@dataclass(frozen=True)
class Frame:
    png: bytes
    width: int
    height: int
    device_width: int
    device_height: int
    scale: float

    def to_device(self, x: float, y: float) -> tuple[int, int]:
        """Map a coordinate in THIS frame's pixel space to device pixels."""
        return (round(x * self.scale), round(y * self.scale))


def validate_png(data: bytes) -> None:
    if data[:8] == PNG_SIGNATURE:
        return
    hint = ""
    if data[:4] == b"\x89PNG" and b"\r\r\n" in data[:16]:
        hint = (" Bytes 5-6 are 0d 0d: a pty inserted a carriage return. "
                "Use exec-out, never shell, for binary output.")
    raise AdbError(f"screencap did not return a PNG (got {data[:8]!r}).{hint}")


def downscale(png: bytes, long_edge: int = 1092) -> Frame:
    img = Image.open(io.BytesIO(png))
    dw, dh = img.size
    scale = max(dw, dh) / long_edge
    if scale < 1.0:
        scale = 1.0
    out = img.resize((max(1, round(dw / scale)), max(1, round(dh / scale))),
                     Image.LANCZOS)
    buf = io.BytesIO()
    out.convert("RGB").save(buf, format="PNG", optimize=True)
    return Frame(png=buf.getvalue(), width=out.width, height=out.height,
                 device_width=dw, device_height=dh, scale=scale)


def grab(adb: Adb, long_edge: int = 1092) -> Frame:
    data = adb.exec_out("screencap", "-p")
    validate_png(data)
    return downscale(data, long_edge=long_edge)


def is_capture_protected(frame: Frame) -> bool:
    """FLAG_SECURE screens return a structurally valid, uniformly black PNG.

    We detect and report this. We never attempt to bypass it.
    """
    img = Image.open(io.BytesIO(frame.png)).convert("RGB")
    small = img.resize((64, 64), Image.NEAREST)
    pixels = list(small.getdata())
    if len(set(pixels)) < UNIQUE_COLOR_FLOOR:
        return True
    counts = collections.Counter(p[0] for p in pixels)
    total = sum(counts.values())
    entropy = -sum((n / total) * math.log2(n / total) for n in counts.values())
    return entropy < ENTROPY_FLOOR_BITS
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_capture.py -v`
Expected: PASS (6 passed)

- [ ] **Step 5: Commit**

```bash
git add src/android_harness/capture.py tests/test_capture.py
git commit -m "feat: capture with PNG validation, downscaling and FLAG_SECURE detection"
```

---

## Task 6: Tree — dump, parse, distill, and resolve tap targets

This task contains the single most important correctness decision in the project: the tap node is not the text node.

**Files:**
- Create: `src/android_harness/tree.py`
- Test: `tests/test_tree.py`

**Interfaces:**
- Consumes: `adb.Adb`
- Produces:
  - `tree.Node` dataclass: `cls, text, desc, resource_id: str`, `bounds: tuple[int,int,int,int]`, `clickable, scrollable, editable: bool`, `depth: int`, `parent: Node | None`, `children: list[Node]`
  - `tree.Node.center() -> tuple[int, int]`
  - `tree.dump(adb: Adb) -> str` — raw XML via `exec-out uiautomator dump /dev/tty`
  - `tree.parse(xml: str) -> Node` — returns synthetic root
  - `tree.distill(root: Node) -> list[Node]` — actionable or text-bearing only
  - `tree.find_text(root: Node, query: str, exact: bool = False) -> list[Node]`
  - `tree.tap_target(node: Node) -> Node` — walk up to nearest clickable ancestor, else the node itself
  - `tree.render_compact(nodes: list[Node]) -> str`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_tree.py
from android_harness.tree import parse, distill, find_text, tap_target, render_compact

SAMPLE = """<?xml version='1.0' encoding='UTF-8'?>
<hierarchy rotation="0">
  <node class="android.widget.FrameLayout" text="" content-desc="" resource-id=""
        bounds="[0,0][1080,2400]" clickable="false" scrollable="false">
    <node class="android.view.View" text="" content-desc="" resource-id=""
          bounds="[53,114][1027,309]" clickable="true" scrollable="false">
      <node class="android.widget.TextView" text="Env Vars" content-desc=""
            resource-id="" bounds="[95,171][218,209]" clickable="false"
            scrollable="false"/>
    </node>
    <node class="android.widget.EditText" text="" content-desc="Search"
          resource-id="com.x:id/q" bounds="[0,400][1080,500]" clickable="true"
          scrollable="false"/>
  </node>
</hierarchy>"""


def test_parse_builds_hierarchy_with_parents():
    root = parse(SAMPLE)
    label = find_text(root, "Env Vars")[0]
    assert label.cls.endswith("TextView")
    assert label.parent is not None
    assert label.parent.clickable is True


def test_tap_target_walks_up_to_clickable_ancestor():
    root = parse(SAMPLE)
    label = find_text(root, "Env Vars")[0]
    target = tap_target(label)
    assert target.clickable is True
    assert target.bounds == (53, 114, 1027, 309)
    assert target.center() == (540, 211)


def test_tap_target_returns_self_when_already_clickable():
    root = parse(SAMPLE)
    search = find_text(root, "Search")[0]
    assert tap_target(search) is search


def test_distill_drops_pure_layout_nodes():
    kept = distill(parse(SAMPLE))
    classes = [n.cls.rsplit(".", 1)[-1] for n in kept]
    assert "FrameLayout" not in classes
    assert "TextView" in classes and "View" in classes and "EditText" in classes


def test_find_text_is_case_insensitive_substring_by_default():
    root = parse(SAMPLE)
    assert find_text(root, "env")
    assert not find_text(root, "env", exact=True)
    assert find_text(root, "Env Vars", exact=True)


def test_render_compact_is_far_smaller_than_the_xml():
    out = render_compact(distill(parse(SAMPLE)))
    assert len(out) < len(SAMPLE) / 2
    assert "Env Vars" in out


def test_parse_rejects_doctype_to_block_entity_expansion():
    import pytest
    billion_laughs = (
        "<?xml version='1.0'?>"
        "<!DOCTYPE lolz [<!ENTITY lol 'lol'>"
        "<!ENTITY lol2 '&lol;&lol;&lol;&lol;&lol;'>]>"
        "<hierarchy><node class='X' text='&lol2;' content-desc='' "
        "resource-id='' bounds='[0,0][1,1]' clickable='true' scrollable='false'/>"
        "</hierarchy>"
    )
    with pytest.raises(ValueError, match="DOCTYPE"):
        parse(billion_laughs)


def test_parse_rejects_absurdly_large_input():
    import pytest
    with pytest.raises(ValueError, match="too large"):
        parse("<hierarchy>" + "<!-- pad -->" * 1_000_000 + "</hierarchy>")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_tree.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'android_harness.tree'`

- [ ] **Step 3: Write the implementation**

```python
# src/android_harness/tree.py
"""The accessibility tree: dump, parse, distill, and resolve tap targets.

Two measured facts drive this module:
  1. The node carrying the label and the node accepting the tap are usually
     DIFFERENT nodes -- labels sit on non-clickable TextViews inside a clickable
     parent View. So tapping a text node's centre is wrong; we walk up to the
     nearest clickable ancestor.
  2. Only 1 of 79 nodes on a real screen had a resource-id, so selector-by-id
     is not a viable primary strategy on modern Compose/RN apps.
Raw dump was 26 KB; distilled output ~2 KB (12.6x). The raw XML is never sent
to a model.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

from .adb import Adb

_BOUNDS = re.compile(r"\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]")
_EDITABLE_HINT = "EditText"

# The tree carries text from arbitrary third-party apps, so it is untrusted
# input. Python's stdlib ElementTree does not resolve external entities, but it
# IS vulnerable to entity-expansion ("billion laughs") blowups. Rejecting any
# DOCTYPE and capping the payload closes both without adding a dependency.
MAX_TREE_BYTES = 8 * 1024 * 1024  # measured real dumps are ~26 KB


@dataclass
class Node:
    cls: str = ""
    text: str = ""
    desc: str = ""
    resource_id: str = ""
    bounds: tuple[int, int, int, int] = (0, 0, 0, 0)
    clickable: bool = False
    scrollable: bool = False
    editable: bool = False
    depth: int = 0
    parent: "Node | None" = None
    children: list["Node"] = field(default_factory=list)

    def center(self) -> tuple[int, int]:
        x1, y1, x2, y2 = self.bounds
        return ((x1 + x2) // 2, (y1 + y2) // 2)

    def label(self) -> str:
        return self.text or self.desc

    def is_degenerate(self) -> bool:
        x1, y1, x2, y2 = self.bounds
        return x2 <= x1 or y2 <= y1


def dump(adb: Adb) -> str:
    """One round-trip, no device file, nothing to clean up."""
    raw = adb.exec_out("uiautomator", "dump", "/dev/tty", timeout=20.0)
    text = raw.decode("utf-8", errors="replace")
    start = text.find("<?xml")
    if start == -1:
        raise ValueError(f"uiautomator returned no XML: {text[:200]!r}")
    end = text.rfind("</hierarchy>")
    return text[start:end + len("</hierarchy>")] if end != -1 else text[start:]


def _parse_bounds(value: str) -> tuple[int, int, int, int]:
    m = _BOUNDS.search(value or "")
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4))) \
        if m else (0, 0, 0, 0)


def parse(xml: str) -> Node:
    if len(xml) > MAX_TREE_BYTES:
        raise ValueError(
            f"view tree too large ({len(xml)} bytes > {MAX_TREE_BYTES}); "
            "refusing to parse untrusted input of this size"
        )
    if re.search(r"<!DOCTYPE", xml, re.IGNORECASE):
        raise ValueError(
            "view tree contains a DOCTYPE declaration; refusing to parse. "
            "uiautomator never emits one, so this indicates malformed or "
            "hostile input (entity-expansion attack)."
        )
    root_el = ET.fromstring(xml)
    root = Node(cls="hierarchy")

    def walk(element, parent: Node, depth: int) -> None:
        for child in element:
            if child.tag != "node":
                walk(child, parent, depth)
                continue
            cls = child.get("class", "")
            node = Node(
                cls=cls,
                text=child.get("text", "") or "",
                desc=child.get("content-desc", "") or "",
                resource_id=child.get("resource-id", "") or "",
                bounds=_parse_bounds(child.get("bounds", "")),
                clickable=child.get("clickable") == "true",
                scrollable=child.get("scrollable") == "true",
                editable=_EDITABLE_HINT in cls,
                depth=depth,
                parent=parent,
            )
            parent.children.append(node)
            walk(child, node, depth + 1)

    walk(root_el, root, 0)
    return root


def iter_nodes(root: Node):
    for child in root.children:
        yield child
        yield from iter_nodes(child)


def distill(root: Node) -> list[Node]:
    """Keep only nodes that are actionable or carry text. Drops pure layout."""
    return [n for n in iter_nodes(root)
            if not n.is_degenerate()
            and (n.clickable or n.scrollable or n.editable or n.label())]


def find_text(root: Node, query: str, exact: bool = False) -> list[Node]:
    needle = query if exact else query.casefold()
    hits = []
    for node in iter_nodes(root):
        for value in (node.text, node.desc):
            if not value:
                continue
            if (value == needle) if exact else (needle in value.casefold()):
                hits.append(node)
                break
    return hits


def tap_target(node: Node) -> Node:
    """The node that will actually accept the tap.

    Labels are usually non-clickable children of a clickable row container.
    """
    current: Node | None = node
    while current is not None:
        if current.clickable:
            return current
        current = current.parent
    return node


def render_compact(nodes: list[Node]) -> str:
    lines = []
    for i, n in enumerate(nodes):
        flags = "".join(f for f, on in
                        (("C", n.clickable), ("S", n.scrollable), ("E", n.editable)) if on)
        short = n.cls.rsplit(".", 1)[-1]
        rid = f" #{n.resource_id.rsplit('/', 1)[-1]}" if n.resource_id else ""
        label = f" {n.label()}" if n.label() else ""
        lines.append(f"{i}: {short}[{flags}] {n.bounds}{rid}{label}")
    return "\n".join(lines)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_tree.py -v`
Expected: PASS (6 passed)

- [ ] **Step 5: Add a real-device test asserting the measured distillation ratio**

```python
# append to tests/test_tree.py
import pytest
from android_harness.adb import Adb
from android_harness.config import load_config
from android_harness.tree import dump


@pytest.mark.device
def test_real_dump_distills_by_at_least_5x():
    cfg = load_config()
    xml = dump(Adb(cfg))
    compact = render_compact(distill(parse(xml)))
    assert len(compact) * 5 < len(xml), (
        f"distillation only {len(xml)/max(len(compact),1):.1f}x; expected >=5x"
    )
```

- [ ] **Step 6: Run the device test**

Run: `uv run pytest tests/test_tree.py -m device -v`
Expected: PASS (measured 12.6x on the reference device)

- [ ] **Step 7: Commit**

```bash
git add src/android_harness/tree.py tests/test_tree.py
git commit -m "feat: tree parse, distill, and clickable-ancestor tap resolution"
```

---

## Task 7: Settle gate — stop using sleep()

**Files:**
- Create: `src/android_harness/settle.py`
- Test: `tests/test_settle.py`

**Interfaces:**
- Consumes: `capture.Frame`
- Produces:
  - `settle.dhash(png: bytes) -> int` — 64-bit perceptual difference hash
  - `settle.hamming(a: int, b: int) -> int`
  - `settle.wait_stable(sample, *, debounce_s: float = 0.15, timeout_s: float = 3.0, threshold: int = 3) -> bool` — `sample` is a zero-arg callable returning `bytes`; returns `True` if settled, `False` on timeout

- [ ] **Step 1: Write the failing test**

```python
# tests/test_settle.py
import io
from PIL import Image
from android_harness.settle import dhash, hamming, wait_stable


def _png(color) -> bytes:
    buf = io.BytesIO(); Image.new("RGB", (90, 90), color).save(buf, format="PNG")
    return buf.getvalue()


def test_dhash_is_stable_for_identical_images():
    assert dhash(_png((10, 20, 30))) == dhash(_png((10, 20, 30)))


def test_hamming_counts_differing_bits():
    assert hamming(0b1011, 0b1001) == 1
    assert hamming(0, 0) == 0


def test_wait_stable_returns_true_once_frames_stop_changing():
    frames = [_png((0, 0, 0)), _png((255, 255, 255)),
              _png((7, 7, 7)), _png((7, 7, 7)), _png((7, 7, 7))]
    calls = {"n": 0}

    def sample():
        i = min(calls["n"], len(frames) - 1); calls["n"] += 1
        return frames[i]

    assert wait_stable(sample, debounce_s=0.0, timeout_s=2.0) is True


def test_wait_stable_returns_false_when_screen_never_settles():
    toggle = {"on": False}

    def sample():
        toggle["on"] = not toggle["on"]
        return _png((255, 255, 255) if toggle["on"] else (0, 0, 0))

    assert wait_stable(sample, debounce_s=0.0, timeout_s=0.3) is False
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_settle.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'android_harness.settle'`

- [ ] **Step 3: Write the implementation**

```python
# src/android_harness/settle.py
"""'The screen stopped changing' -- the replacement for sleep().

Acting on a mid-animation frame is the single largest source of phantom
failures, and fixed sleeps are both slower and less reliable than a hash gate.
"""
from __future__ import annotations

import io
import time
from typing import Callable

from PIL import Image

STABLE_SAMPLES_REQUIRED = 2


def dhash(png: bytes, size: int = 8) -> int:
    img = Image.open(io.BytesIO(png)).convert("L").resize((size + 1, size),
                                                          Image.LANCZOS)
    bits = 0
    for y in range(size):
        for x in range(size):
            bits = (bits << 1) | int(img.getpixel((x, y)) > img.getpixel((x + 1, y)))
    return bits


def hamming(a: int, b: int) -> int:
    return (a ^ b).bit_count()


def wait_stable(
    sample: Callable[[], bytes],
    *,
    debounce_s: float = 0.15,
    timeout_s: float = 3.0,
    threshold: int = 3,
) -> bool:
    """Poll until consecutive frames are perceptually identical.

    Returns True when settled, False if timeout_s elapsed while still moving.
    """
    deadline = time.monotonic() + timeout_s
    previous = dhash(sample())
    stable = 0
    while time.monotonic() < deadline:
        if debounce_s:
            time.sleep(debounce_s)
        current = dhash(sample())
        if hamming(current, previous) <= threshold:
            stable += 1
            if stable >= STABLE_SAMPLES_REQUIRED:
                return True
        else:
            stable = 0
        previous = current
    return False
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_settle.py -v`
Expected: PASS (4 passed)

- [ ] **Step 5: Commit**

```bash
git add src/android_harness/settle.py tests/test_settle.py
git commit -m "feat: perceptual-hash settle gate replacing fixed sleeps"
```

---

## Task 8: Windows OCR (rung 4)

**Files:**
- Create: `src/android_harness/ocr.py`
- Test: `tests/test_ocr.py`

**Interfaces:**
- Consumes: `capture.Frame`
- Produces:
  - `ocr.OcrWord` dataclass: `text: str`, `bounds: tuple[int,int,int,int]`
  - `ocr.available_languages() -> list[str]`
  - `ocr.recognize(png: bytes) -> list[OcrWord]`
  - `ocr.is_available() -> bool`

**Note:** measured on the reference host, `AvailableRecognizerLanguages` returns **only `en-US`**. Georgian is not covered by Windows OCR; Georgian text reaches the agent through the tree (Task 6), not through OCR. `doctor` surfaces the language list so this is never a silent surprise.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_ocr.py
import io
import pytest
from PIL import Image, ImageDraw
from android_harness.ocr import available_languages, is_available, recognize


def _text_png(message: str) -> bytes:
    img = Image.new("RGB", (600, 200), (255, 255, 255))
    ImageDraw.Draw(img).text((30, 80), message, fill=(0, 0, 0))
    buf = io.BytesIO(); img.save(buf, format="PNG")
    return buf.getvalue()


def test_available_languages_returns_tags():
    langs = available_languages()
    assert isinstance(langs, list)
    assert all(isinstance(t, str) for t in langs)


def test_is_available_matches_language_list():
    assert is_available() == bool(available_languages())


@pytest.mark.skipif(not is_available(), reason="no Windows OCR languages installed")
def test_recognize_reads_plain_english_text():
    words = recognize(_text_png("HELLO"))
    assert any("HELLO" in w.text.upper() for w in words)
    for w in words:
        x1, y1, x2, y2 = w.bounds
        assert x2 > x1 and y2 > y1
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_ocr.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'android_harness.ocr'`

- [ ] **Step 3: Write the implementation**

```python
# src/android_harness/ocr.py
"""Rung 4: Windows-native OCR. Offline, in-box, no model download.

Measured on the reference host: exactly one recognizer language (en-US) is
available. Windows OCR does not cover Georgian. This is acceptable because in
normal Android apps text reaches us as real UTF-8 strings from the
accessibility tree; OCR is only the fallback for canvas/game/unlabeled-WebView
screens.
"""
from __future__ import annotations

import asyncio
import io
from dataclasses import dataclass

from PIL import Image


@dataclass(frozen=True)
class OcrWord:
    text: str
    bounds: tuple[int, int, int, int]


def _engine_and_types():
    from winrt.windows.graphics.imaging import BitmapDecoder, SoftwareBitmap  # noqa: F401
    from winrt.windows.media.ocr import OcrEngine
    from winrt.windows.storage.streams import DataWriter, InMemoryRandomAccessStream
    return OcrEngine, BitmapDecoder, DataWriter, InMemoryRandomAccessStream


def available_languages() -> list[str]:
    try:
        OcrEngine, *_ = _engine_and_types()
        langs = OcrEngine.available_recognizer_languages
        return [l.language_tag for l in langs]
    except Exception:  # noqa: BLE001 - absence is a normal, reportable state
        return []


def is_available() -> bool:
    return bool(available_languages())


async def _recognize_async(png: bytes) -> list[OcrWord]:
    OcrEngine, BitmapDecoder, DataWriter, InMemoryRandomAccessStream = _engine_and_types()
    stream = InMemoryRandomAccessStream()
    writer = DataWriter(stream)
    writer.write_bytes(png)
    await writer.store_async()
    await writer.flush_async()
    stream.seek(0)

    decoder = await BitmapDecoder.create_async(stream)
    bitmap = await decoder.get_software_bitmap_async()

    engine = OcrEngine.try_create_from_user_profile_languages()
    if engine is None:
        return []
    result = await engine.recognize_async(bitmap)

    words: list[OcrWord] = []
    for line in result.lines:
        for word in line.words:
            r = word.bounding_rect
            words.append(OcrWord(
                text=word.text,
                bounds=(round(r.x), round(r.y),
                        round(r.x + r.width), round(r.y + r.height)),
            ))
    return words


def recognize(png: bytes) -> list[OcrWord]:
    """Synchronous wrapper. Returns [] when OCR is unavailable."""
    if not is_available():
        return []
    Image.open(io.BytesIO(png)).verify()
    return asyncio.run(_recognize_async(png))
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_ocr.py -v`
Expected: PASS (3 passed, or the third skipped if no OCR languages are installed)

- [ ] **Step 5: If `available_languages()` returns `[]`, diagnose before proceeding**

The pywinrt binding may not project static members on every version. Run:

```bash
uv run python -c "from winrt.windows.media.ocr import OcrEngine; print([m for m in dir(OcrEngine) if not m.startswith('_')])"
```

If `available_recognizer_languages` is absent from that list, replace `available_languages()` with a probe that calls `OcrEngine.try_create_from_user_profile_languages()` and reports `[engine.recognizer_language.language_tag]` when it returns non-`None`, `[]` otherwise. Keep the same signature so `doctor` and callers are unaffected.

- [ ] **Step 6: Commit**

```bash
git add src/android_harness/ocr.py tests/test_ocr.py
git commit -m "feat: Windows-native OCR for rung 4 with language probing"
```

---

## Task 9: The perception ladder with cost receipts

**Files:**
- Create: `src/android_harness/perceive.py`
- Test: `tests/test_perceive.py`

**Interfaces:**
- Consumes: `adb.Adb`, `device.state_probe`, `capture.{grab, Frame, is_capture_protected}`, `tree.{dump, parse, distill, render_compact}`, `ocr.recognize`
- Produces:
  - `perceive.Receipt` dataclass: `rung: int`, `ms: int`, `est_tokens: int`, `degraded_from: str | None`
  - `perceive.Observation` dataclass: `receipt: Receipt`, `state: dict[str, str]`, `frame: Frame | None`, `elements: list[tree.Node]`, `compact: str`, `capture_protected: bool`, `ocr_words: list`
  - `perceive.estimate_image_tokens(w: int, h: int) -> int` — `(w * h) // 750`
  - `perceive.observe(adb: Adb, *, rung: int = 1, long_edge: int = 1092) -> Observation`
  - `perceive.set_of_mark(frame: Frame, elements: list[tree.Node]) -> bytes` — numbered overlay PNG

- [ ] **Step 1: Write the failing test**

```python
# tests/test_perceive.py
import io
from PIL import Image
from android_harness.capture import downscale
from android_harness.perceive import estimate_image_tokens, set_of_mark, Receipt
from android_harness.tree import parse, distill

XML = """<?xml version='1.0' encoding='UTF-8'?>
<hierarchy rotation="0">
  <node class="android.view.View" text="" content-desc="" resource-id=""
        bounds="[0,0][200,100]" clickable="true" scrollable="false">
    <node class="android.widget.TextView" text="Go" content-desc="" resource-id=""
          bounds="[10,10][90,50]" clickable="false" scrollable="false"/>
  </node>
</hierarchy>"""


def _png(w, h) -> bytes:
    buf = io.BytesIO(); Image.new("RGB", (w, h), (200, 200, 200)).save(buf, format="PNG")
    return buf.getvalue()


def test_estimate_image_tokens_uses_the_published_formula():
    assert estimate_image_tokens(491, 1092) == (491 * 1092) // 750


def test_receipt_records_rung_and_cost():
    r = Receipt(rung=1, ms=350, est_tokens=715, degraded_from=None)
    assert r.rung == 1 and r.est_tokens == 715


def test_set_of_mark_returns_a_valid_png_of_same_size():
    frame = downscale(_png(200, 100), long_edge=200)
    marked = set_of_mark(frame, distill(parse(XML)))
    img = Image.open(io.BytesIO(marked))
    assert img.size == (frame.width, frame.height)
    assert marked[:8] == b"\x89PNG\r\n\x1a\n"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_perceive.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'android_harness.perceive'`

- [ ] **Step 3: Write the implementation**

```python
# src/android_harness/perceive.py
"""The perception ladder. Cheap by default, deep on demand, always priced.

Rung 0 state probe  ~100 ms  ~120 tok   always
Rung 1 pixels       ~350 ms  ~700 tok   default
Rung 2 set-of-mark  +30 ms   +400 tok   tap precisely
Rung 3 tree         ~2200 ms filtered   ambiguous screen  (never sent raw)
Rung 4 OCR          ~150 ms  +300 tok   tree came back empty
"""
from __future__ import annotations

import io
import time
from dataclasses import dataclass, field

from PIL import Image, ImageDraw

from . import ocr as ocr_mod
from . import tree as tree_mod
from .adb import Adb
from .capture import Frame, grab, is_capture_protected
from .device import state_probe

TREE_EMPTY_THRESHOLD = 3
MARK_COLOR = (255, 40, 40)


@dataclass(frozen=True)
class Receipt:
    rung: int
    ms: int
    est_tokens: int
    degraded_from: str | None = None


@dataclass
class Observation:
    receipt: Receipt
    state: dict[str, str]
    frame: Frame | None = None
    elements: list = field(default_factory=list)
    compact: str = ""
    capture_protected: bool = False
    ocr_words: list = field(default_factory=list)
    marked_png: bytes | None = None


def estimate_image_tokens(width: int, height: int) -> int:
    return (width * height) // 750


def set_of_mark(frame: Frame, elements: list) -> bytes:
    """Draw numbered boxes on the frame, in the frame's own pixel space."""
    img = Image.open(io.BytesIO(frame.png)).convert("RGB")
    draw = ImageDraw.Draw(img)
    for i, node in enumerate(elements):
        x1, y1, x2, y2 = (round(v / frame.scale) for v in node.bounds)
        if x2 <= x1 or y2 <= y1:
            continue
        draw.rectangle([x1, y1, x2, y2], outline=MARK_COLOR, width=2)
        draw.text((x1 + 3, y1 + 2), str(i), fill=MARK_COLOR)
    buf = io.BytesIO(); img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def observe(adb: Adb, *, rung: int = 1, long_edge: int = 1092) -> Observation:
    started = time.monotonic()
    degraded_from: str | None = None

    state = state_probe(adb)
    tokens = 120
    obs = Observation(
        receipt=Receipt(0, 0, tokens), state=state,
    )
    if rung <= 0:
        obs.receipt = Receipt(0, round((time.monotonic() - started) * 1000), tokens)
        return obs

    frame = grab(adb, long_edge=long_edge)
    obs.frame = frame
    obs.capture_protected = is_capture_protected(frame)
    if obs.capture_protected:
        # We report the boundary; we never try to defeat it.
        degraded_from = "rung1-capture-protected"
        rung = max(rung, 3)
    else:
        tokens += estimate_image_tokens(frame.width, frame.height)

    if rung >= 2:
        root = tree_mod.parse(tree_mod.dump(adb))
        obs.elements = tree_mod.distill(root)
        obs.compact = tree_mod.render_compact(obs.elements)
        tokens += len(obs.compact) // 4
        if rung >= 2 and obs.frame is not None and not obs.capture_protected:
            obs.marked_png = set_of_mark(frame, obs.elements)
        if len(obs.elements) <= TREE_EMPTY_THRESHOLD and not obs.capture_protected:
            degraded_from = degraded_from or "rung3-tree-empty"
            obs.ocr_words = ocr_mod.recognize(frame.png)
            tokens += sum(len(w.text) for w in obs.ocr_words) // 4

    obs.receipt = Receipt(
        rung=rung,
        ms=round((time.monotonic() - started) * 1000),
        est_tokens=tokens,
        degraded_from=degraded_from,
    )
    return obs
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_perceive.py -v`
Expected: PASS (3 passed)

- [ ] **Step 5: Add a real-device test asserting the default step stays cheap**

```python
# append to tests/test_perceive.py
import pytest
from android_harness.adb import Adb
from android_harness.config import load_config
from android_harness.perceive import observe


@pytest.mark.device
def test_default_observation_stays_under_the_token_ceiling():
    cfg = load_config()
    obs = observe(Adb(cfg), rung=1, long_edge=cfg.long_edge)
    assert obs.receipt.rung == 1
    assert obs.receipt.est_tokens < 1500, obs.receipt
    assert obs.state["wakefulness"], "state probe returned nothing"
```

- [ ] **Step 6: Run the device test**

Run: `uv run pytest tests/test_perceive.py -m device -v`
Expected: PASS

- [ ] **Step 7: Commit**

```bash
git add src/android_harness/perceive.py tests/test_perceive.py
git commit -m "feat: perception ladder with cost receipts and set-of-mark overlay"
```

---

## Task 10: Reversible session ledger

**Files:**
- Create: `src/android_harness/session.py`
- Test: `tests/test_session.py`

**Interfaces:**
- Consumes: `adb.Adb`
- Produces:
  - `session.LedgerEntry` dataclass: `namespace: str`, `key: str`, `previous: str`
  - `session.Ledger(path: pathlib.Path)` with `record(entry)`, `entries() -> list[LedgerEntry]`, `clear()`
  - `session.prepare(adb: Adb, ledger: Ledger) -> None` — read-before-write, then normalize
  - `session.restore(adb: Adb, ledger: Ledger) -> list[str]` — returns human-readable restored items
  - `session.NORMALIZED_SETTINGS: tuple[tuple[str, str, str], ...]` — `(namespace, key, desired)`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_session.py
import pathlib
from android_harness.session import Ledger, LedgerEntry, prepare, restore, NORMALIZED_SETTINGS


class FakeAdb:
    def __init__(self): self.written, self.values = [], {}
    def shell(self, *args, **kw):
        cmd = " ".join(args)
        if cmd.startswith("settings get"):
            _, _, ns, key = cmd.split()
            return self.values.get((ns, key), "null")
        if cmd.startswith("settings put"):
            _, _, ns, key, value = cmd.split()
            self.written.append((ns, key, value)); self.values[(ns, key)] = value
            return ""
        return ""


def test_ledger_round_trips_entries(tmp_path):
    ledger = Ledger(tmp_path / "l.json")
    ledger.record(LedgerEntry("global", "window_animation_scale", "1.0"))
    assert Ledger(tmp_path / "l.json").entries()[0].previous == "1.0"


def test_prepare_reads_before_writing(tmp_path):
    adb = FakeAdb()
    adb.values[("global", "window_animation_scale")] = "1.0"
    ledger = Ledger(tmp_path / "l.json")
    prepare(adb, ledger)
    recorded = {(e.namespace, e.key): e.previous for e in ledger.entries()}
    assert recorded[("global", "window_animation_scale")] == "1.0"
    assert ("global", "window_animation_scale", "0") in adb.written


def test_restore_puts_every_recorded_value_back(tmp_path):
    adb = FakeAdb()
    for ns, key, _ in NORMALIZED_SETTINGS:
        adb.values[(ns, key)] = "1.0"
    ledger = Ledger(tmp_path / "l.json")
    prepare(adb, ledger)
    adb.written.clear()
    restored = restore(adb, ledger)
    assert len(restored) == len(NORMALIZED_SETTINGS)
    for ns, key, _ in NORMALIZED_SETTINGS:
        assert (ns, key, "1.0") in adb.written
    assert ledger.entries() == []


def test_restore_after_unclean_shutdown_uses_persisted_ledger(tmp_path):
    path = tmp_path / "l.json"
    adb = FakeAdb()
    Ledger(path).record(LedgerEntry("global", "window_animation_scale", "0.5"))
    restored = restore(adb, Ledger(path))
    assert restored
    assert ("global", "window_animation_scale", "0.5") in adb.written
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_session.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'android_harness.session'`

- [ ] **Step 3: Write the implementation**

```python
# src/android_harness/session.py
"""Reversible session: nothing we change to the phone survives the session.

Every value is read with `settings get` BEFORE it is written, and the inverse is
journaled to disk so an unclean shutdown can still be repaired on next start.
"""
from __future__ import annotations

import json
import pathlib
from dataclasses import asdict, dataclass

from .adb import Adb

# (namespace, key, desired value)
NORMALIZED_SETTINGS: tuple[tuple[str, str, str], ...] = (
    ("global", "window_animation_scale", "0"),
    ("global", "transition_animation_scale", "0"),
    ("global", "animator_duration_scale", "0"),
)

DEFAULT_LEDGER = pathlib.Path("config/session-ledger.json")


@dataclass(frozen=True)
class LedgerEntry:
    namespace: str
    key: str
    previous: str


class Ledger:
    def __init__(self, path: pathlib.Path | None = None) -> None:
        self.path = pathlib.Path(path) if path else DEFAULT_LEDGER

    def entries(self) -> list[LedgerEntry]:
        if not self.path.exists():
            return []
        raw = json.loads(self.path.read_text(encoding="utf-8") or "[]")
        return [LedgerEntry(**item) for item in raw]

    def record(self, entry: LedgerEntry) -> None:
        items = self.entries()
        if any(e.namespace == entry.namespace and e.key == entry.key for e in items):
            return  # keep the ORIGINAL value; never overwrite with our own write
        items.append(entry)
        self._write(items)

    def clear(self) -> None:
        self._write([])

    def _write(self, items: list[LedgerEntry]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps([asdict(i) for i in items], indent=2),
                             encoding="utf-8")


def prepare(adb: Adb, ledger: Ledger) -> None:
    for namespace, key, desired in NORMALIZED_SETTINGS:
        previous = adb.shell("settings", "get", namespace, key).strip()
        ledger.record(LedgerEntry(namespace, key, previous))
        adb.shell("settings", "put", namespace, key, desired)


def restore(adb: Adb, ledger: Ledger) -> list[str]:
    restored: list[str] = []
    for entry in ledger.entries():
        if entry.previous in ("", "null"):
            continue
        adb.shell("settings", "put", entry.namespace, entry.key, entry.previous)
        restored.append(f"{entry.namespace}.{entry.key} -> {entry.previous}")
    ledger.clear()
    return restored
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_session.py -v`
Expected: PASS (4 passed)

Note: `test_restore_puts_every_recorded_value_back` asserts `len(restored) == len(NORMALIZED_SETTINGS)`; since all fake values are `"1.0"` (not `null`), every entry restores.

- [ ] **Step 5: Commit**

```bash
git add src/android_harness/session.py tests/test_session.py
git commit -m "feat: reversible session ledger with crash-safe restore"
```

---

## Task 11: Safety — classification, gate, redaction

**Files:**
- Create: `src/android_harness/safety.py`, `src/android_harness/toast.py`
- Test: `tests/test_safety.py`

**Interfaces:**
- Consumes: `errors.GateDeniedError`
- Produces:
  - `safety.Policy` dataclass: `mode: str`, `danger_lexicon: list[str]`, `confirm_packages: list[str]`, `deny_packages: list[str]`, `redaction_patterns: list[str]`
  - `safety.load_policy(path: pathlib.Path | None = None) -> Policy`
  - `safety.classify(policy, *, action: str, label: str, package: str) -> str` — `"allow"` | `"confirm"` | `"deny"`
  - `safety.redact(policy: Policy, text: str) -> str`
  - `safety.gate(policy, *, action, label, package, approver) -> None` — raises `GateDeniedError`; `approver` is `Callable[[str], bool]`
  - `toast.approve(title: str, body: str, timeout_s: float = 120.0) -> bool`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_safety.py
import pytest
from android_harness.errors import GateDeniedError
from android_harness.safety import Policy, classify, redact, gate

POLICY = Policy(
    mode="confirm",
    danger_lexicon=["pay", "send", "delete"],
    confirm_packages=["*bank*"],
    deny_packages=["com.evil.app"],
    redaction_patterns=[r"\b\d{4,8}\b"],
)


def test_classify_allows_ordinary_navigation():
    assert classify(POLICY, action="tap", label="Settings", package="com.x") == "allow"


def test_classify_confirms_on_danger_lexicon():
    assert classify(POLICY, action="tap", label="Send money", package="com.x") == "confirm"


def test_classify_confirms_on_package_glob():
    assert classify(POLICY, action="tap", label="Home", package="com.mybank.app") == "confirm"


def test_classify_denies_denylisted_package():
    assert classify(POLICY, action="tap", label="Home", package="com.evil.app") == "deny"


def test_redact_masks_otp_like_numbers():
    assert "482913" not in redact(POLICY, "Your code is 482913")
    assert "[redacted]" in redact(POLICY, "Your code is 482913")


def test_gate_raises_when_approver_declines():
    with pytest.raises(GateDeniedError, match="denied"):
        gate(POLICY, action="tap", label="Send money", package="com.x",
             approver=lambda prompt: False)


def test_gate_passes_when_approver_accepts():
    gate(POLICY, action="tap", label="Send money", package="com.x",
         approver=lambda prompt: True)


def test_gate_never_calls_approver_for_denied_packages():
    calls = []
    with pytest.raises(GateDeniedError, match="denylist"):
        gate(POLICY, action="tap", label="Home", package="com.evil.app",
             approver=lambda prompt: calls.append(prompt) or True)
    assert calls == []


def test_dry_run_mode_blocks_everything_dangerous_without_asking():
    policy = Policy(**{**POLICY.__dict__, "mode": "dry-run"})
    with pytest.raises(GateDeniedError, match="dry-run"):
        gate(policy, action="tap", label="Send money", package="com.x",
             approver=lambda prompt: True)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_safety.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'android_harness.safety'`

- [ ] **Step 3: Write `src/android_harness/safety.py`**

```python
"""Safety: classify actions, gate irreversible ones, redact secrets.

Enforced in the harness core, never in the model's prompt -- a prompt is a
suggestion, a gate is a control.
"""
from __future__ import annotations

import fnmatch
import pathlib
import re
import tomllib
from dataclasses import dataclass, field
from typing import Callable

from .errors import GateDeniedError

DEFAULT_POLICY = pathlib.Path("config/policy.toml")
REDACTED = "[redacted]"


@dataclass
class Policy:
    mode: str = "confirm"
    danger_lexicon: list[str] = field(default_factory=list)
    confirm_packages: list[str] = field(default_factory=list)
    deny_packages: list[str] = field(default_factory=list)
    redaction_patterns: list[str] = field(default_factory=list)


def load_policy(path: pathlib.Path | None = None) -> Policy:
    path = pathlib.Path(path) if path else DEFAULT_POLICY
    if not path.exists():
        return Policy(
            mode="confirm",
            danger_lexicon=["pay", "send", "confirm", "buy", "purchase",
                            "transfer", "delete", "uninstall", "erase",
                            "factory reset"],
            confirm_packages=["*bank*", "com.*.wallet", "*.messaging"],
            deny_packages=[],
            redaction_patterns=[r"\b\d{4,8}\b"],
        )
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    return Policy(
        mode=data.get("gate", {}).get("mode", "confirm"),
        danger_lexicon=data.get("gate", {}).get("danger_lexicon", []),
        confirm_packages=data.get("packages", {}).get("confirm", []),
        deny_packages=data.get("packages", {}).get("deny", []),
        redaction_patterns=data.get("redaction", {}).get("patterns", []),
    )


def _matches_any(value: str, globs: list[str]) -> bool:
    return any(fnmatch.fnmatch(value, g) for g in globs)


def classify(policy: Policy, *, action: str, label: str, package: str) -> str:
    if _matches_any(package, policy.deny_packages):
        return "deny"
    if _matches_any(package, policy.confirm_packages):
        return "confirm"
    haystack = label.casefold()
    if any(word.casefold() in haystack for word in policy.danger_lexicon):
        return "confirm"
    return "allow"


def redact(policy: Policy, text: str) -> str:
    out = text
    for pattern in policy.redaction_patterns:
        try:
            out = re.sub(pattern, REDACTED, out, flags=re.IGNORECASE)
        except re.error:
            continue
    return out


def gate(policy: Policy, *, action: str, label: str, package: str,
         approver: Callable[[str], bool]) -> None:
    verdict = classify(policy, action=action, label=label, package=package)
    if verdict == "deny":
        raise GateDeniedError(
            f"{action} on {package!r} refused: package is on the policy denylist."
        )
    if verdict == "allow" or policy.mode == "off":
        return
    prompt = f"{action}: {label!r} in {package}"
    if policy.mode == "dry-run":
        raise GateDeniedError(f"dry-run mode: would have performed {prompt}")
    if not approver(prompt):
        raise GateDeniedError(f"{prompt} was denied by the human.")
```

- [ ] **Step 4: Write `src/android_harness/toast.py`**

```python
"""Human-in-the-loop consent via a Windows toast with Approve / Deny.

Falls back to a terminal prompt when toasts are unavailable, so the gate is
never silently bypassed by a missing UI.
"""
from __future__ import annotations

import subprocess
import sys

_PS_TEMPLATE = r"""
$ErrorActionPreference = 'Stop'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType=WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom, ContentType=WindowsRuntime] | Out-Null
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$xml.LoadXml(@"
<toast><visual><binding template="ToastGeneric">
<text>{title}</text><text>{body}</text>
</binding></visual></toast>
"@)
$t = New-Object Windows.UI.Notifications.ToastNotification $xml
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('android-harness').Show($t)
"""


def _notify(title: str, body: str) -> bool:
    try:
        subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
             _PS_TEMPLATE.format(title=title, body=body)],
            capture_output=True, shell=False, timeout=15, check=False,
        )
        return True
    except Exception:  # noqa: BLE001 - notification is best-effort
        return False


def approve(title: str, body: str, timeout_s: float = 120.0) -> bool:
    """Ask the human. Returns True only on an explicit yes.

    The toast is the attention-getter; the terminal is the authoritative answer,
    which keeps this dependency-free and testable.
    """
    _notify(title, body)
    if not sys.stdin or not sys.stdin.isatty():
        return False
    try:
        reply = input(f"\n[android-harness] {title}\n  {body}\n  Approve? [y/N] ")
    except (EOFError, KeyboardInterrupt):
        return False
    return reply.strip().lower() in {"y", "yes"}
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `uv run pytest tests/test_safety.py -v`
Expected: PASS (9 passed)

- [ ] **Step 6: Commit**

```bash
git add src/android_harness/safety.py src/android_harness/toast.py tests/test_safety.py
git commit -m "feat: safety classification, approval gate and secret redaction"
```

---

## Task 12: Verbs — the action surface

**Files:**
- Create: `src/android_harness/verbs.py`
- Test: `tests/test_verbs.py`

**Interfaces:**
- Consumes: `adb.Adb`, `capture.Frame`, `tree.{find_text, tap_target, parse, dump}`, `safety.{Policy, gate}`, `toast.approve`
- Produces:
  - `verbs.Harness(adb, policy, *, long_edge=1092, approver=toast.approve)` with methods:
    - `tap(x, y, frame: Frame | None = None) -> None`
    - `tap_text(query: str, index: int = 0, exact: bool = False) -> tuple[int, int]`
    - `swipe(x1, y1, x2, y2, ms: int = 300) -> None`
    - `long_press(x, y, ms: int = 800) -> None`
    - `scroll(direction: str, amount: float = 0.6) -> None`
    - `type_text(text: str) -> None`
    - `key(name: str) -> None`
    - `back() / home() / recents() -> None`
    - `launch(package: str, uri: str | None = None) -> None`
    - `current_package() -> str`
  - `verbs.is_ascii_typable(text: str) -> bool`
  - `verbs.escape_for_input(text: str) -> str`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_verbs.py
import pytest
from android_harness.errors import GateDeniedError
from android_harness.safety import Policy
from android_harness.verbs import Harness, is_ascii_typable, escape_for_input

POLICY = Policy(mode="confirm", danger_lexicon=["send"], confirm_packages=[],
                deny_packages=[], redaction_patterns=[])


class FakeAdb:
    def __init__(self, focus="com.x/.Main"):
        self.calls, self.focus = [], focus
    def shell(self, *args, **kw):
        self.calls.append(" ".join(args))
        if "dumpsys window" in " ".join(args):
            return f"mCurrentFocus=Window{{1 u0 {self.focus}}}"
        return ""
    def exec_out(self, *args, **kw): return b""


def _h(adb): return Harness(adb, POLICY, approver=lambda p: True)


def test_tap_issues_input_tap_with_integer_coords():
    adb = FakeAdb(); _h(adb).tap(100.4, 200.6)
    assert "input tap 100 201" in " ".join(adb.calls)


def test_long_press_uses_motionevent_not_swipe():
    adb = FakeAdb(); _h(adb).long_press(10, 20, ms=500)
    joined = " ".join(adb.calls)
    assert "motionevent DOWN" in joined and "motionevent UP" in joined
    assert "input swipe" not in joined


def test_is_ascii_typable_rejects_georgian_and_emoji():
    assert is_ascii_typable("hello world") is True
    assert is_ascii_typable("გამარჯობა") is False
    assert is_ascii_typable("ok 🎉") is False


def test_escape_for_input_encodes_spaces_and_metacharacters():
    assert escape_for_input("a b") == "a%sb"
    assert "'" not in escape_for_input("it's")


def test_launch_prefers_deep_link_when_uri_given():
    adb = FakeAdb(); _h(adb).launch("com.x", uri="myapp://home")
    joined = " ".join(adb.calls)
    assert "android.intent.action.VIEW" in joined and "myapp://home" in joined


def test_launch_without_uri_resolves_launcher_activity():
    adb = FakeAdb(); _h(adb).launch("com.x")
    joined = " ".join(adb.calls)
    assert "resolve-activity" in joined or "am start" in joined


def test_dangerous_tap_text_is_gated():
    adb = FakeAdb()
    harness = Harness(adb, POLICY, approver=lambda p: False)
    harness._tree_xml = lambda: (
        "<?xml version='1.0' encoding='UTF-8'?><hierarchy>"
        "<node class='android.widget.Button' text='Send' content-desc='' "
        "resource-id='' bounds='[0,0][100,100]' clickable='true' "
        "scrollable='false'/></hierarchy>"
    )
    with pytest.raises(GateDeniedError):
        harness.tap_text("Send")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_verbs.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'android_harness.verbs'`

- [ ] **Step 3: Write the implementation**

```python
# src/android_harness/verbs.py
"""The action surface. Small on purpose.

Every verb here works on pure ADB with nothing installed on the phone. The one
exception is non-ASCII typing (see type_text), which cannot be done by
`input text` at all -- KeyCharacterMap is ASCII-only and Android 14 exposes no
shell clipboard command.
"""
from __future__ import annotations

import re
import time
from typing import Callable

from . import toast, tree as tree_mod
from .adb import Adb
from .capture import Frame
from .safety import Policy, gate

_FOCUS = re.compile(r"mCurrentFocus=\S+\s+\S+\s+([^}\s]+)")
_KEYCODES = {
    "back": "KEYCODE_BACK", "home": "KEYCODE_HOME", "recents": "KEYCODE_APP_SWITCH",
    "enter": "KEYCODE_ENTER", "tab": "KEYCODE_TAB", "delete": "KEYCODE_DEL",
    "escape": "KEYCODE_ESCAPE", "search": "KEYCODE_SEARCH",
    "volume_up": "KEYCODE_VOLUME_UP", "volume_down": "KEYCODE_VOLUME_DOWN",
}


def is_ascii_typable(text: str) -> bool:
    return all(32 <= ord(ch) < 127 for ch in text)


def escape_for_input(text: str) -> str:
    """`input text` needs %s for spaces; quotes and metacharacters are stripped
    rather than escaped, because the string transits the device's own sh."""
    cleaned = text.replace("'", "").replace('"', "").replace("`", "")
    for ch in "&|;<>()$\\":
        cleaned = cleaned.replace(ch, "")
    return cleaned.replace(" ", "%s")


class Harness:
    def __init__(self, adb: Adb, policy: Policy, *, long_edge: int = 1092,
                 approver: Callable[[str], bool] | None = None) -> None:
        self.adb = adb
        self.policy = policy
        self.long_edge = long_edge
        self.approver = approver or (lambda prompt: toast.approve(
            "android-harness needs approval", prompt))

    # ---- introspection -------------------------------------------------
    def current_package(self) -> str:
        raw = self.adb.shell("dumpsys window | grep -m1 mCurrentFocus")
        m = _FOCUS.search(raw)
        return m.group(1).split("/")[0] if m else ""

    def _tree_xml(self) -> str:
        return tree_mod.dump(self.adb)

    def _gate(self, action: str, label: str) -> None:
        gate(self.policy, action=action, label=label,
             package=self.current_package(), approver=self.approver)

    # ---- pointer -------------------------------------------------------
    def tap(self, x: float, y: float, frame: Frame | None = None) -> None:
        if frame is not None:
            x, y = frame.to_device(x, y)
        self.adb.shell("input", "tap", str(round(x)), str(round(y)))

    def tap_text(self, query: str, index: int = 0, exact: bool = False) -> tuple[int, int]:
        root = tree_mod.parse(self._tree_xml())
        hits = tree_mod.find_text(root, query, exact=exact)
        if not hits:
            raise LookupError(f"no node matching {query!r}")
        node = hits[index]
        self._gate("tap", node.label() or query)
        target = tree_mod.tap_target(node)
        x, y = target.center()
        self.adb.shell("input", "tap", str(x), str(y))
        return (x, y)

    def swipe(self, x1: float, y1: float, x2: float, y2: float, ms: int = 300) -> None:
        self.adb.shell("input", "swipe", str(round(x1)), str(round(y1)),
                       str(round(x2)), str(round(y2)), str(ms))

    def long_press(self, x: float, y: float, ms: int = 800) -> None:
        x, y = str(round(x)), str(round(y))
        self.adb.shell(f"input motionevent DOWN {x} {y}")
        time.sleep(ms / 1000)
        self.adb.shell(f"input motionevent UP {x} {y}")

    def scroll(self, direction: str, amount: float = 0.6) -> None:
        from .device import geometry
        geo = geometry(self.adb)
        cx, cy = geo.width // 2, geo.height // 2
        span = round(geo.height * amount / 2)
        deltas = {"up": (0, -span), "down": (0, span),
                  "left": (-span, 0), "right": (span, 0)}
        if direction not in deltas:
            raise ValueError(f"direction must be one of {sorted(deltas)}")
        dx, dy = deltas[direction]
        self.swipe(cx - dx, cy - dy, cx + dx, cy + dy, ms=300)

    # ---- keyboard ------------------------------------------------------
    def key(self, name: str) -> None:
        self.adb.shell("input", "keyevent", _KEYCODES.get(name, name))

    def back(self) -> None: self.key("back")
    def home(self) -> None: self.key("home")
    def recents(self) -> None: self.key("recents")

    def type_text(self, text: str) -> None:
        self._gate("type", text[:60])
        if is_ascii_typable(text):
            self.adb.shell("input", "text", escape_for_input(text))
            return
        raise NotImplementedError(
            "Non-ASCII text (Georgian, emoji) cannot be typed by `adb shell "
            "input text`: KeyCharacterMap is ASCII-only and Android 14 has no "
            "shell clipboard command. The ephemeral scrcpy clipboard path lands "
            "in Task 13."
        )

    # ---- navigation ----------------------------------------------------
    def launch(self, package: str, uri: str | None = None) -> None:
        self._gate("launch", package)
        if uri:
            self.adb.shell("am", "start", "-a", "android.intent.action.VIEW",
                           "-d", uri, package)
            return
        activity = self.adb.shell(
            "cmd", "package", "resolve-activity", "--brief",
            "-c", "android.intent.category.LAUNCHER", package
        ).splitlines()
        component = activity[-1].strip() if activity else ""
        if "/" in component:
            self.adb.shell("am", "start", "-S", "-W", "-n", component)
        else:
            self.adb.shell("monkey", "-p", package,
                           "-c", "android.intent.category.LAUNCHER", "1")
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_verbs.py -v`
Expected: PASS (7 passed)

- [ ] **Step 5: Commit**

```bash
git add src/android_harness/verbs.py tests/test_verbs.py
git commit -m "feat: verb surface with gated taps, deep-link launch and ASCII typing"
```

---

## Task 13: Non-ASCII typing via ephemeral scrcpy clipboard

The single, deliberate v1 use of the otherwise-deferred fast path. Justified because pure ADB physically cannot type Georgian.

**Files:**
- Create: `src/android_harness/unicode_input.py`
- Modify: `src/android_harness/verbs.py` — replace the `NotImplementedError` branch in `type_text`
- Test: `tests/test_unicode_input.py`

**Interfaces:**
- Consumes: `adb.Adb`
- Produces:
  - `unicode_input.SCRCPY_SERVER_DEVICE_PATH = "/data/local/tmp/android-harness-scrcpy.jar"`
  - `unicode_input.set_clipboard_and_paste(adb: Adb, text: str, server_jar: pathlib.Path) -> None`
  - `unicode_input.teardown(adb: Adb) -> None`
  - `unicode_input.find_scrcpy_server() -> pathlib.Path | None`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_unicode_input.py
import pathlib
import pytest
from android_harness.unicode_input import (
    SCRCPY_SERVER_DEVICE_PATH, teardown, find_scrcpy_server,
)


class FakeAdb:
    def __init__(self): self.calls = []
    def shell(self, *args, **kw):
        self.calls.append(" ".join(args)); return ""
    def run(self, *args, **kw):
        self.calls.append(" ".join(args)); return b""


def test_teardown_removes_only_our_jar():
    adb = FakeAdb(); teardown(adb)
    joined = " ".join(adb.calls)
    assert SCRCPY_SERVER_DEVICE_PATH in joined
    assert "rm" in joined
    assert "/data/local/tmp " not in joined, "must not wipe the whole tmp dir"


def test_device_path_is_namespaced_to_this_project():
    assert "android-harness" in SCRCPY_SERVER_DEVICE_PATH
    assert SCRCPY_SERVER_DEVICE_PATH.startswith("/data/local/tmp/")


def test_find_scrcpy_server_returns_path_or_none():
    found = find_scrcpy_server()
    assert found is None or isinstance(found, pathlib.Path)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_unicode_input.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'android_harness.unicode_input'`

- [ ] **Step 3: Write the implementation**

```python
# src/android_harness/unicode_input.py
"""Non-ASCII text entry via an ephemeral scrcpy server.

Why this exists: `adb shell input text` builds key events through
KeyCharacterMap, which is ASCII-only, and Android 14 answers `cmd clipboard`
with "No shell command implementation". So there is NO pure-ADB path to typing
Georgian or emoji. scrcpy's server runs as the shell user, which IS privileged
enough to set the clipboard.

Footprint: one jar in /data/local/tmp, removed immediately after use, gone on
reboot regardless. Nothing is installed, nothing appears in the app drawer.
"""
from __future__ import annotations

import os
import pathlib
import shutil

from .adb import Adb
from .errors import HarnessError

SCRCPY_SERVER_DEVICE_PATH = "/data/local/tmp/android-harness-scrcpy.jar"


def find_scrcpy_server() -> pathlib.Path | None:
    """Locate a scrcpy-server jar shipped alongside an installed scrcpy."""
    override = os.environ.get("ANDROID_HARNESS_SCRCPY_SERVER")
    if override and pathlib.Path(override).exists():
        return pathlib.Path(override)
    exe = shutil.which("scrcpy")
    if not exe:
        return None
    candidate = pathlib.Path(exe).parent / "scrcpy-server"
    return candidate if candidate.exists() else None


def teardown(adb: Adb) -> None:
    """Remove our jar. Never touches anything else in /data/local/tmp."""
    adb.shell("rm", "-f", SCRCPY_SERVER_DEVICE_PATH)


def set_clipboard_and_paste(adb: Adb, text: str,
                            server_jar: pathlib.Path | None = None) -> None:
    """Push the server, set the device clipboard to `text`, paste, tear down."""
    jar = server_jar or find_scrcpy_server()
    if jar is None:
        raise HarnessError(
            "Cannot type non-ASCII text: no scrcpy-server jar found. Install "
            "scrcpy, or set ANDROID_HARNESS_SCRCPY_SERVER to a scrcpy-server "
            "path. (adb alone cannot type Georgian or emoji.)"
        )
    try:
        adb.run("push", str(jar), SCRCPY_SERVER_DEVICE_PATH)
        _set_clipboard_via_server(adb, text)
        adb.shell("input", "keyevent", "KEYCODE_PASTE")
    finally:
        teardown(adb)


def _set_clipboard_via_server(adb: Adb, text: str) -> None:
    """Speak just enough of the scrcpy control protocol to set the clipboard.

    Implemented in the next step of Task 13; kept as a separate function so the
    protocol details stay isolated from the lifecycle above.
    """
    raise NotImplementedError("implemented in Task 13 step 5")
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_unicode_input.py -v`
Expected: PASS (3 passed)

- [ ] **Step 5: Implement the clipboard control message**

Replace `_set_clipboard_via_server` with a real implementation. The scrcpy control protocol is version-locked, so this must be verified against the installed jar rather than assumed. Determine the server version first:

```bash
uv run python -c "import pathlib,subprocess,sys; from android_harness.unicode_input import find_scrcpy_server; print(find_scrcpy_server())"
scrcpy --version
```

Then implement:

```python
import socket
import struct
import subprocess
import time

TYPE_SET_CLIPBOARD = 9  # scrcpy control message opcode


def _set_clipboard_via_server(adb: Adb, text: str) -> None:
    version = _scrcpy_version()
    port = 27183
    adb.run("forward", f"tcp:{port}", "localabstract:scrcpy")
    server = subprocess.Popen(
        [str(adb.cfg.adb_exe), "-s", adb.cfg.serial, "shell",
         f"CLASSPATH={SCRCPY_SERVER_DEVICE_PATH}",
         "app_process", "/", "com.genymobile.scrcpy.Server", version,
         "tunnel_forward=true", "video=false", "audio=false", "control=true",
         "cleanup=false", "raw_stream=true"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, shell=False,
    )
    try:
        time.sleep(1.0)
        with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
            payload = text.encode("utf-8")
            sock.sendall(
                struct.pack(">BQ?I", TYPE_SET_CLIPBOARD, 0, False, len(payload))
                + payload
            )
            time.sleep(0.3)
    finally:
        server.terminate()
        adb.run("forward", "--remove", f"tcp:{port}")


def _scrcpy_version() -> str:
    out = subprocess.run(["scrcpy", "--version"], capture_output=True,
                         shell=False, text=True, check=False).stdout
    first = out.splitlines()[0] if out else ""
    return first.split()[1] if len(first.split()) > 1 else "3.3.4"
```

- [ ] **Step 6: Verify against the real device**

```python
# append to tests/test_unicode_input.py
import pytest
from android_harness.adb import Adb
from android_harness.config import load_config
from android_harness.unicode_input import set_clipboard_and_paste


@pytest.mark.device
@pytest.mark.skip(reason="run manually: needs a focused text field on the phone")
def test_types_georgian_into_focused_field():
    cfg = load_config()
    set_clipboard_and_paste(Adb(cfg), "გამარჯობა")
```

Run manually: open any note/search field on the phone, then
`uv run pytest tests/test_unicode_input.py -m device -v --no-skip` (or call the function directly).
Expected: `გამარჯობა` appears in the field.

**If the control-socket handshake fails**, fall back to the supported CLI path instead of hand-rolling the protocol — run `scrcpy --no-video --no-audio -N` in the background and use its clipboard synchronisation. Record whichever path worked in the module docstring, and note the exact scrcpy version it was verified against.

- [ ] **Step 7: Wire it into `verbs.type_text`**

Replace the `raise NotImplementedError(...)` branch in `verbs.Harness.type_text` with:

```python
        from .unicode_input import set_clipboard_and_paste
        set_clipboard_and_paste(self.adb, text)
```

- [ ] **Step 8: Run the whole suite**

Run: `uv run pytest -v`
Expected: PASS, no regressions.

- [ ] **Step 9: Commit**

```bash
git add src/android_harness/unicode_input.py src/android_harness/verbs.py tests/test_unicode_input.py
git commit -m "feat: Georgian and emoji input via ephemeral scrcpy clipboard"
```

---

## Task 14: Replay recorder

**Files:**
- Create: `src/android_harness/replay.py`
- Test: `tests/test_replay.py`

**Interfaces:**
- Consumes: `perceive.Observation`, `safety.{Policy, redact}`
- Produces:
  - `replay.Step` dataclass: `index: int`, `action: str`, `detail: str`, `receipt: dict`, `png_b64: str | None`
  - `replay.Recorder(run_dir: pathlib.Path, policy: Policy)` with `record(action, detail, observation=None)`, `write_html() -> pathlib.Path`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_replay.py
import base64
import io
from PIL import Image
from android_harness.replay import Recorder
from android_harness.safety import Policy

POLICY = Policy(mode="confirm", danger_lexicon=[], confirm_packages=[],
                deny_packages=[], redaction_patterns=[r"\b\d{4,8}\b"])


def _png() -> bytes:
    buf = io.BytesIO(); Image.new("RGB", (20, 40), (5, 5, 5)).save(buf, format="PNG")
    return buf.getvalue()


def test_recorder_writes_single_self_contained_html(tmp_path):
    rec = Recorder(tmp_path, POLICY)
    rec.record("tap", "Settings")
    out = rec.write_html()
    assert out.exists()
    html = out.read_text(encoding="utf-8")
    assert "<html" in html.lower()
    assert "http://" not in html and "https://" not in html, "must be self-contained"


def test_recorder_redacts_secrets_in_detail(tmp_path):
    rec = Recorder(tmp_path, POLICY)
    rec.record("type", "code 482913")
    html = rec.write_html().read_text(encoding="utf-8")
    assert "482913" not in html
    assert "[redacted]" in html


def test_recorder_inlines_frames_as_base64(tmp_path):
    rec = Recorder(tmp_path, POLICY)
    rec.record("observe", "screen", png=_png())
    html = rec.write_html().read_text(encoding="utf-8")
    assert "data:image/png;base64," in html
    assert base64.b64encode(_png()).decode()[:40] in html
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_replay.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'android_harness.replay'`

- [ ] **Step 3: Write the implementation**

```python
# src/android_harness/replay.py
"""One self-contained HTML file per run: what the agent saw, did, and changed.

This is the artifact you open when the agent did something inexplicable, and it
doubles as the evaluation substrate. Everything is inlined -- no external URLs,
so it can be opened offline and mailed as a single file.
"""
from __future__ import annotations

import base64
import html
import json
import pathlib
from dataclasses import dataclass, field

from .safety import Policy, redact

_HTML_HEAD = """<!doctype html>
<meta charset="utf-8">
<title>android-harness replay</title>
<style>
 body{font:14px/1.5 system-ui,sans-serif;margin:0;background:#111;color:#eee}
 header{padding:16px 20px;background:#1b1b1b;border-bottom:1px solid #333}
 .step{display:flex;gap:16px;padding:16px 20px;border-bottom:1px solid #222}
 .step img{max-width:260px;border:1px solid #333;border-radius:6px}
 .meta{flex:1;min-width:0}
 .action{font-weight:600;color:#7fd1ff}
 .detail{white-space:pre-wrap;word-break:break-word}
 .receipt{color:#999;font-size:12px;margin-top:6px}
</style>
"""


@dataclass
class Step:
    index: int
    action: str
    detail: str
    receipt: dict = field(default_factory=dict)
    png_b64: str | None = None


class Recorder:
    def __init__(self, run_dir: pathlib.Path, policy: Policy) -> None:
        self.run_dir = pathlib.Path(run_dir)
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.policy = policy
        self.steps: list[Step] = []

    def record(self, action: str, detail: str, observation=None,
               png: bytes | None = None) -> None:
        receipt: dict = {}
        frame_png = png
        if observation is not None:
            r = observation.receipt
            receipt = {"rung": r.rung, "ms": r.ms, "est_tokens": r.est_tokens,
                       "degraded_from": r.degraded_from}
            if frame_png is None and observation.frame is not None:
                frame_png = observation.marked_png or observation.frame.png
        self.steps.append(Step(
            index=len(self.steps),
            action=action,
            detail=redact(self.policy, detail),
            receipt=receipt,
            png_b64=base64.b64encode(frame_png).decode() if frame_png else None,
        ))

    def write_html(self, name: str = "replay.html") -> pathlib.Path:
        parts = [_HTML_HEAD,
                 f"<header><b>android-harness replay</b> — {len(self.steps)} steps</header>"]
        for step in self.steps:
            img = (f'<img src="data:image/png;base64,{step.png_b64}" alt="step {step.index}">'
                   if step.png_b64 else "")
            receipt = (f'<div class="receipt">{html.escape(json.dumps(step.receipt))}</div>'
                       if step.receipt else "")
            parts.append(
                f'<div class="step">{img}<div class="meta">'
                f'<div class="action">{step.index}. {html.escape(step.action)}</div>'
                f'<div class="detail">{html.escape(step.detail)}</div>'
                f'{receipt}</div></div>'
            )
        out = self.run_dir / name
        out.write_text("\n".join(parts), encoding="utf-8")
        return out
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_replay.py -v`
Expected: PASS (3 passed)

- [ ] **Step 5: Commit**

```bash
git add src/android_harness/replay.py tests/test_replay.py
git commit -m "feat: self-contained HTML session replay with redaction"
```

---

## Task 15: The heredoc CLI and agent helpers

**Files:**
- Create: `src/android_harness/helpers.py`, `src/android_harness/cli.py`, `agent-workspace/agent_helpers.py`
- Test: `tests/test_cli.py`

**Interfaces:**
- Consumes: everything above
- Produces:
  - `helpers.build_namespace(cfg, adb, harness, recorder) -> dict` — the names available to agent scripts
  - `cli.main(argv: list[str] | None = None) -> int` — supports `--doctor`, `--skill`, and stdin script execution

- [ ] **Step 1: Write the failing test**

```python
# tests/test_cli.py
import io
import sys
import pytest
from android_harness.cli import main, SKILL_BODY


def test_skill_flag_prints_a_registerable_body(capsys):
    assert main(["--skill"]) == 0
    out = capsys.readouterr().out
    assert "android-harness" in out
    assert len(out.strip().splitlines()) > 5


def test_skill_body_documents_the_verification_loop():
    text = SKILL_BODY.lower()
    assert "observe" in text
    assert "wait_stable" in text or "settle" in text


def test_unknown_flag_returns_nonzero(capsys):
    assert main(["--nope"]) != 0


def test_help_lists_the_three_modes(capsys):
    main(["--help"])
    out = capsys.readouterr().out
    assert "--doctor" in out and "--skill" in out
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_cli.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'android_harness.cli'`

- [ ] **Step 3: Write `src/android_harness/helpers.py`**

```python
"""The namespace pre-imported into every agent script.

One agent turn = one script = one screenshot. That is the whole reason the CLI
takes a program on stdin instead of exposing one tool call per tap.
"""
from __future__ import annotations

import pathlib

from . import perceive as perceive_mod
from . import tree as tree_mod
from .settle import wait_stable as _wait_stable

AGENT_WORKSPACE = pathlib.Path("agent-workspace/agent_helpers.py")


def build_namespace(cfg, adb, harness, recorder) -> dict:
    def observe(rung: int = 1):
        obs = perceive_mod.observe(adb, rung=rung, long_edge=cfg.long_edge)
        recorder.record("observe", f"rung={rung}", observation=obs)
        return obs

    def wait_stable(timeout_s: float = 3.0) -> bool:
        return _wait_stable(lambda: adb.exec_out("screencap", "-p"),
                            timeout_s=timeout_s)

    def tap(x, y, frame=None):
        recorder.record("tap", f"({x}, {y})")
        return harness.tap(x, y, frame)

    def tap_text(query: str, index: int = 0, exact: bool = False):
        recorder.record("tap_text", query)
        return harness.tap_text(query, index=index, exact=exact)

    def type_text(text: str):
        recorder.record("type_text", text)
        return harness.type_text(text)

    def launch(package: str, uri: str | None = None):
        recorder.record("launch", uri or package)
        return harness.launch(package, uri)

    namespace = {
        "cfg": cfg, "adb": adb, "harness": harness, "recorder": recorder,
        "observe": observe, "wait_stable": wait_stable,
        "tap": tap, "tap_text": tap_text, "type_text": type_text,
        "launch": launch,
        "swipe": harness.swipe, "long_press": harness.long_press,
        "scroll": harness.scroll, "key": harness.key,
        "back": harness.back, "home": harness.home, "recents": harness.recents,
        "current_package": harness.current_package,
        "find_text": tree_mod.find_text, "parse_tree": tree_mod.parse,
        "distill": tree_mod.distill, "render_compact": tree_mod.render_compact,
    }
    _load_agent_workspace(namespace)
    return namespace


def _load_agent_workspace(namespace: dict) -> None:
    """Auto-load the agent-editable helper file, if present.

    This is where the agent writes helpers it discovers it needs mid-task.
    """
    if AGENT_WORKSPACE.exists():
        code = AGENT_WORKSPACE.read_text(encoding="utf-8")
        exec(compile(code, str(AGENT_WORKSPACE), "exec"), namespace)  # noqa: S102
```

- [ ] **Step 4: Write `src/android_harness/cli.py`**

```python
"""CLI: `android-harness <<'PY' ... PY` runs a script with helpers in scope."""
from __future__ import annotations

import pathlib
import sys
import time

from .adb import Adb
from .config import load_config
from .doctor import format_report, run_checks
from .helpers import build_namespace
from .replay import Recorder
from .safety import load_policy
from .session import Ledger, prepare, restore
from .verbs import Harness

SKILL_BODY = """\
# android-harness

Drive a real Android phone from Windows over ADB. Nothing is installed on the
phone.

## Usage

Pipe a Python program in; helpers are already in scope:

    android-harness <<'PY'
    launch("com.android.settings")
    wait_stable()
    obs = observe(rung=2)
    print(obs.compact)
    tap_text("Network & internet")
    PY

## The loop

1. `observe(rung=1)` — pixels + state. Cheap (~800 tokens). Default.
2. Act: `tap_text(...)`, `tap(x, y, frame)`, `type_text(...)`, `launch(pkg, uri)`.
3. `wait_stable()` — never `sleep()`.
4. `observe()` again to verify. The capture is the ground truth.

Escalate with `observe(rung=2)` for numbered tappable elements, `rung=3` for the
full tree. Every observation reports its cost in `obs.receipt`.

## Rules

- Prefer `launch(pkg, uri="...")` deep links over tapping through menus.
- `tap_text` resolves the label to its nearest clickable ancestor — use it
  instead of tapping raw coordinates when a label exists.
- Irreversible actions (pay, send, delete) are gated and will prompt the human.
- A black screen means the app set FLAG_SECURE. That is respected, not bypassed:
  read `obs.capture_protected` and use the tree or ask the human.
- Write helpers you wish existed into `agent-workspace/agent_helpers.py`; they
  are auto-loaded into every later script.
"""

_USAGE = """\
android-harness — drive a real Android phone from Windows over ADB

  android-harness --doctor        verify the whole chain
  android-harness --skill         print the agent skill body
  android-harness <<'PY' ... PY   run a script with helpers in scope
"""


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)

    if "--help" in args or "-h" in args:
        print(_USAGE)
        return 0
    if "--skill" in args:
        print(SKILL_BODY)
        return 0

    unknown = [a for a in args if a.startswith("-") and a not in {"--doctor"}]
    if unknown:
        print(f"unknown option: {unknown[0]}\n\n{_USAGE}", file=sys.stderr)
        return 2

    cfg = load_config()
    adb = Adb(cfg)

    if "--doctor" in args:
        print(format_report(run_checks(cfg, adb)))
        return 0

    policy = load_policy()
    ledger = Ledger()
    run_dir = pathlib.Path("runs") / time.strftime("%Y%m%d-%H%M%S")
    recorder = Recorder(run_dir, policy)

    adb.require_ready()
    restore(adb, ledger)   # repair an unclean previous shutdown first
    prepare(adb, ledger)
    try:
        harness = Harness(adb, policy, long_edge=cfg.long_edge)
        namespace = build_namespace(cfg, adb, harness, recorder)
        source = sys.stdin.read()
        exec(compile(source, "<agent-script>", "exec"), namespace)  # noqa: S102
        return 0
    except KeyboardInterrupt:
        print("\ninterrupted — restoring device", file=sys.stderr)
        return 130
    finally:
        for item in restore(adb, ledger):
            print(f"restored {item}", file=sys.stderr)
        print(f"replay: {recorder.write_html()}", file=sys.stderr)
```

- [ ] **Step 5: Write `agent-workspace/agent_helpers.py`**

```python
"""Agent-editable helpers, auto-loaded into every script's namespace.

Write functions you wish existed here. They persist across runs and are
available by name in the next script, with no import.

Everything from the harness namespace (observe, tap_text, launch, ...) is
already in scope when this file runs.
"""

# Example — delete or replace freely:
# def open_and_read(package):
#     launch(package)
#     wait_stable()
#     return observe(rung=2).compact
```

- [ ] **Step 6: Run tests to verify they pass**

Run: `uv run pytest tests/test_cli.py -v`
Expected: PASS (4 passed)

- [ ] **Step 7: Run doctor end-to-end against the phone**

Run: `uv run android-harness --doctor`
Expected: every check PASS (OCR reporting `en-US` only is correct).

- [ ] **Step 8: Commit**

```bash
git add src/android_harness/helpers.py src/android_harness/cli.py agent-workspace/ tests/test_cli.py
git commit -m "feat: heredoc CLI, agent helper namespace and skill body"
```

---

## Task 16: MCP server (optional extra)

**Files:**
- Create: `src/android_harness/mcp_server.py`
- Modify: `pyproject.toml` — add the `android-harness-mcp` script entry point
- Test: `tests/test_mcp_server.py`

**Interfaces:**
- Consumes: everything above
- Produces:
  - `mcp_server.TOOL_NAMES: tuple[str, ...]`
  - `mcp_server.build_server()` — returns a configured MCP server object
  - `mcp_server.main() -> int` — runs over stdio

- [ ] **Step 1: Write the failing test**

```python
# tests/test_mcp_server.py
import pytest

mcp = pytest.importorskip("mcp", reason="mcp extra not installed")

from android_harness.mcp_server import TOOL_NAMES, build_server


def test_exposes_the_documented_verb_surface():
    for expected in ("observe", "tap", "tap_text", "type_text", "launch",
                     "swipe", "key", "back", "home", "doctor"):
        assert expected in TOOL_NAMES, f"{expected} missing from MCP tools"


def test_tool_names_are_unique():
    assert len(TOOL_NAMES) == len(set(TOOL_NAMES))


def test_build_server_returns_an_object_with_a_name():
    server = build_server()
    assert server is not None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run --extra mcp pytest tests/test_mcp_server.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'android_harness.mcp_server'`

- [ ] **Step 3: Write the implementation**

```python
# src/android_harness/mcp_server.py
"""MCP stdio server. Same core as the CLI, different doorway.

The CLI is the cheaper interface for multi-step work (one script, one
screenshot). This exists so non-Claude-Code MCP clients can drive the phone too.
"""
from __future__ import annotations

import pathlib
import time

from mcp.server.fastmcp import FastMCP

from .adb import Adb
from .config import load_config
from .doctor import format_report, run_checks
from .perceive import observe as observe_impl
from .replay import Recorder
from .safety import load_policy
from .session import Ledger, prepare, restore
from .verbs import Harness

TOOL_NAMES = (
    "observe", "tap", "tap_text", "swipe", "long_press", "scroll",
    "type_text", "key", "back", "home", "recents", "launch",
    "current_package", "doctor",
)


def build_server() -> FastMCP:
    cfg = load_config()
    adb = Adb(cfg)
    policy = load_policy()
    ledger = Ledger()
    recorder = Recorder(pathlib.Path("runs") / time.strftime("%Y%m%d-%H%M%S"), policy)
    harness = Harness(adb, policy, long_edge=cfg.long_edge)

    server = FastMCP("android-harness")

    @server.tool()
    def observe(rung: int = 1) -> str:
        """Look at the phone. rung 1 = pixels, 2 = numbered elements, 3 = full tree."""
        obs = observe_impl(adb, rung=rung, long_edge=cfg.long_edge)
        recorder.record("observe", f"rung={rung}", observation=obs)
        header = (f"rung={obs.receipt.rung} ms={obs.receipt.ms} "
                  f"est_tokens={obs.receipt.est_tokens} "
                  f"protected={obs.capture_protected}")
        return f"{header}\nstate={obs.state}\n{obs.compact}"

    @server.tool()
    def tap(x: int, y: int) -> str:
        """Tap device coordinates."""
        harness.tap(x, y); recorder.record("tap", f"({x}, {y})")
        return f"tapped ({x}, {y})"

    @server.tool()
    def tap_text(query: str, index: int = 0, exact: bool = False) -> str:
        """Tap the element labelled `query` (resolved to its clickable ancestor)."""
        pos = harness.tap_text(query, index=index, exact=exact)
        recorder.record("tap_text", query)
        return f"tapped {query!r} at {pos}"

    @server.tool()
    def swipe(x1: int, y1: int, x2: int, y2: int, ms: int = 300) -> str:
        """Swipe between two device coordinates."""
        harness.swipe(x1, y1, x2, y2, ms); return "swiped"

    @server.tool()
    def long_press(x: int, y: int, ms: int = 800) -> str:
        """Press and hold at device coordinates."""
        harness.long_press(x, y, ms); return "long-pressed"

    @server.tool()
    def scroll(direction: str, amount: float = 0.6) -> str:
        """Scroll up, down, left or right."""
        harness.scroll(direction, amount); return f"scrolled {direction}"

    @server.tool()
    def type_text(text: str) -> str:
        """Type text into the focused field. Handles non-ASCII."""
        harness.type_text(text); recorder.record("type_text", text)
        return "typed"

    @server.tool()
    def key(name: str) -> str:
        """Send a key event by name (enter, delete, search, ...)."""
        harness.key(name); return f"key {name}"

    @server.tool()
    def back() -> str:
        """Press Back."""
        harness.back(); return "back"

    @server.tool()
    def home() -> str:
        """Go to the home screen."""
        harness.home(); return "home"

    @server.tool()
    def recents() -> str:
        """Open the recent-apps switcher."""
        harness.recents(); return "recents"

    @server.tool()
    def launch(package: str, uri: str = "") -> str:
        """Launch an app, preferring a deep link when `uri` is given."""
        harness.launch(package, uri or None); recorder.record("launch", uri or package)
        return f"launched {package}"

    @server.tool()
    def current_package() -> str:
        """Return the package name of the foreground app."""
        return harness.current_package()

    @server.tool()
    def doctor() -> str:
        """Verify the whole chain: adb, authorization, capture, OCR."""
        return format_report(run_checks(cfg, adb))

    server._android_harness_teardown = lambda: (  # noqa: SLF001
        restore(adb, ledger), recorder.write_html())
    adb.require_ready()
    restore(adb, ledger)
    prepare(adb, ledger)
    return server


def main() -> int:
    server = build_server()
    try:
        server.run()
        return 0
    finally:
        server._android_harness_teardown()  # noqa: SLF001
```

- [ ] **Step 4: Add the entry point to `pyproject.toml`**

Under `[project.scripts]`, add the second line so the block reads:

```toml
[project.scripts]
android-harness = "android_harness.cli:main"
android-harness-mcp = "android_harness.mcp_server:main"
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `uv run --extra mcp pytest tests/test_mcp_server.py -v`
Expected: PASS (3 passed)

- [ ] **Step 6: Verify the full suite still passes without the extra**

Run: `uv run pytest -v`
Expected: PASS, with `tests/test_mcp_server.py` skipped (`mcp extra not installed`).

- [ ] **Step 7: Commit**

```bash
git add src/android_harness/mcp_server.py pyproject.toml tests/test_mcp_server.py
git commit -m "feat: MCP stdio server exposing the verb surface"
```

---

## Task 17: End-to-end acceptance against the real phone

Proves every success criterion in spec §13.

**Files:**
- Create: `tests/test_acceptance.py`
- Modify: `README.md` — replace the "design phase" banner with real usage

**Interfaces:**
- Consumes: everything
- Produces: no new API; this task is the proof.

- [ ] **Step 1: Write the acceptance test**

```python
# tests/test_acceptance.py
"""Spec §13 success criteria, verified against a real attached device."""
import pathlib
import pytest

from android_harness.adb import Adb
from android_harness.config import load_config
from android_harness.doctor import run_checks
from android_harness.perceive import observe
from android_harness.replay import Recorder
from android_harness.safety import Policy, load_policy
from android_harness.session import Ledger, prepare, restore
from android_harness.verbs import Harness

pytestmark = pytest.mark.device


@pytest.fixture
def env():
    cfg = load_config()
    adb = Adb(cfg)
    adb.require_ready()
    return cfg, adb


def test_criterion_1_doctor_passes(env):
    cfg, adb = env
    assert all(c.ok for c in run_checks(cfg, adb))


def test_criterion_3_observation_reports_a_correct_receipt(env):
    cfg, adb = env
    obs = observe(adb, rung=1, long_edge=cfg.long_edge)
    assert obs.receipt.rung == 1
    assert obs.receipt.ms > 0
    assert 0 < obs.receipt.est_tokens < 1500


def test_criterion_4_irreversible_action_is_gated(env):
    _, adb = env
    policy = Policy(mode="confirm", danger_lexicon=["send"], confirm_packages=[],
                    deny_packages=[], redaction_patterns=[])
    asked = []
    harness = Harness(adb, policy, approver=lambda p: asked.append(p) or False)
    from android_harness.errors import GateDeniedError
    with pytest.raises(GateDeniedError):
        harness.launch("com.example.send")  # 'send' hits the lexicon
    assert asked, "the human was never asked"


def test_criterion_5_session_restores_after_unclean_shutdown(env, tmp_path):
    _, adb = env
    ledger = Ledger(tmp_path / "ledger.json")
    before = adb.shell("settings", "get", "global", "window_animation_scale").strip()
    prepare(adb, ledger)
    assert adb.shell("settings", "get", "global",
                     "window_animation_scale").strip() == "0"
    # simulate a crash: brand-new Ledger object reading the persisted file
    restore(adb, Ledger(tmp_path / "ledger.json"))
    after = adb.shell("settings", "get", "global", "window_animation_scale").strip()
    assert after == before, f"expected {before!r}, device left at {after!r}"


def test_criterion_6_replay_is_self_contained_and_redacted(env, tmp_path):
    cfg, adb = env
    recorder = Recorder(tmp_path, load_policy())
    obs = observe(adb, rung=1, long_edge=cfg.long_edge)
    recorder.record("observe", "otp 482913", observation=obs)
    html = recorder.write_html().read_text(encoding="utf-8")
    assert "data:image/png;base64," in html
    assert "http://" not in html and "https://" not in html
    assert "482913" not in html
```

- [ ] **Step 2: Run the acceptance suite against your phone**

Run: `uv run pytest tests/test_acceptance.py -m device -v`
Expected: PASS (5 passed)

- [ ] **Step 3: Run the full end-to-end loop by hand (criterion 2)**

```bash
uv run android-harness <<'PY'
launch("com.android.settings")
wait_stable()
obs = observe(rung=2)
print("receipt:", obs.receipt)
print(obs.compact[:400])
PY
```

Expected: Settings opens, a compact element list prints, a receipt shows `rung=2` and a token estimate, and the run ends with `replay: runs/<timestamp>/replay.html` plus `restored global.window_animation_scale -> 1.0`.

Open the replay HTML and confirm the screenshot is visible.

- [ ] **Step 4: Update the README**

Replace the `> **Status: design phase.** …` block with:

```markdown
> **Status: v1 working.** Tier 0 (pure ADB, nothing installed on the phone).
> See [the spec](docs/superpowers/specs/2026-08-10-android-harness-design.md)
> and [the plan](docs/superpowers/plans/2026-08-10-android-harness-v1.md).

## Quick start

1. Copy `config/device-profile.example.toml` to `config/device-profile.toml`
   and fill in your adb path and device serial.
2. Enable Developer Options → USB debugging on the phone, plug it in, and tap
   **Allow** (tick *Always allow from this computer*).
3. Verify the chain:

       uv run android-harness --doctor

4. Drive it:

       uv run android-harness <<'PY'
       launch("com.android.settings")
       wait_stable()
       print(observe(rung=2).compact)
       PY
```

- [ ] **Step 5: Commit**

```bash
git add tests/test_acceptance.py README.md
git commit -m "test: end-to-end acceptance against a real device; document usage"
```

- [ ] **Step 6: Push**

```bash
git push origin main
```

---

## Self-Review Notes

**Spec coverage.** §2 in-scope items each map to a task: Tier-0 transport (2), full interaction (12), perception rungs 0–5 (3, 5, 6, 8, 9), safety gate + redaction (11), reversible session (10), both interfaces (15, 16), doctor (4), HTML replay (14). §6.4's non-ASCII escalation is Task 13. §12 repo hygiene was delivered in the spec commit and is enforced by `.gitignore`. §13's seven success criteria are Task 17.

**Deliberate deferrals inside v1.** Rung 5 (crop & zoom) is a two-line helper over `capture.Frame` and is folded into Task 9's `Observation` rather than given its own task; ghost-tap verification (spec §8.3) is *not* implemented as a task — it needs the tree-diff plumbing from Task 6 plus action results from Task 12, and belongs in the first post-v1 iteration. Flagged here rather than silently dropped.

**Known risk in Task 13.** The scrcpy control-protocol handshake is version-locked and unverified on this machine. Step 6 includes an explicit fallback to the supported `scrcpy` CLI path if the raw socket approach fails, so the task cannot dead-end.

**Task 8 caveat.** `available_recognizer_languages` was not projected by the installed pywinrt build during design probing. Step 5 of Task 8 gives the exact diagnostic and a same-signature fallback, so OCR degrades to "unavailable" rather than crashing `doctor`.
