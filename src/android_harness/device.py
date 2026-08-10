"""Device facts and the rung-0 state probe.

The state probe is deliberately ONE adb invocation: a bare adb round-trip costs
35-70 ms on this hardware, so four separate dumpsys calls would cost more than
the screenshot they are meant to contextualise.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .adb import Adb

# Multi-display devices emit several mCurrentFocus lines and the FIRST is
# routinely "mCurrentFocus=null" for a display nothing is focused on. Taking
# -m1 therefore yields null on a perfectly healthy phone, so we collect a few
# lines and let the parser pick the first one carrying a real component.
_STATE_PROBE_CMD = (
    "dumpsys activity activities | grep -m1 -E 'topResumedActivity|mResumedActivity'; "
    "dumpsys window | grep -m4 mCurrentFocus; "
    "dumpsys input_method | grep -m1 mInputShown; "
    "dumpsys power | grep -m1 mWakefulness="
)


@dataclass(frozen=True)
class Geometry:
    width: int
    height: int
    density: int
    #: Display rotation in quarter-turns (0=portrait, 1=90deg, 2=180, 3=270).
    rotation: int = 0

    def as_displayed(self) -> "Geometry":
        """Geometry in the CURRENT orientation.

        `wm size` reports the display's natural (unrotated) dimensions, but taps
        and screencap live in the rotated space. On a 1080x2400 phone held in
        landscape the screen is 2400x1080, so a centre computed from the natural
        size lands off-screen and the gesture silently does nothing.
        """
        if self.rotation % 2 == 0:
            return self
        return Geometry(self.height, self.width, self.density, self.rotation)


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
    """Natural geometry plus current rotation, in one adb round-trip."""
    raw = adb.shell(
        "wm size; wm density; dumpsys window | grep -m1 -oE 'mRotation=[A-Za-z0-9_]+'"
    )
    size = re.search(r"Override size:\s*(\d+)x(\d+)", raw) or re.search(
        r"Physical size:\s*(\d+)x(\d+)", raw
    )
    dens = re.search(r"Override density:\s*(\d+)", raw) or re.search(
        r"Physical density:\s*(\d+)", raw
    )
    if not size or not dens:
        raise ValueError(f"could not parse geometry from: {raw!r}")
    return Geometry(
        int(size.group(1)),
        int(size.group(2)),
        int(dens.group(1)),
        parse_rotation(raw),
    )


_ROTATION_NAMES = {"ROTATION_0": 0, "ROTATION_90": 1, "ROTATION_180": 2, "ROTATION_270": 3}


def parse_rotation(raw: str) -> int:
    """Rotation in quarter-turns. Accepts both numeric and ROTATION_* forms."""
    match = re.search(r"mRotation=([A-Za-z0-9_]+)", raw)
    if not match:
        return 0
    value = match.group(1)
    if value.isdigit():
        return int(value) % 4
    return _ROTATION_NAMES.get(value, 0)


_FACT_PROPS = (
    "ro.product.manufacturer",
    "ro.product.model",
    "ro.build.version.release",
    "ro.build.version.sdk",
    "ro.build.fingerprint",
    "ro.build.version.security_patch",
)


def facts(adb: Adb) -> DeviceFacts:
    """Read build properties, keyed by name.

    Positional parsing was fragile: an empty leading value is stripped from the
    combined output and every later field shifts up a slot, so `model` would
    silently report the Android release. Echoing the key with each value makes
    the mapping explicit.
    """
    # Quote the substitution: an unquoted $(...) is word-split and glob-expanded
    # by the device shell, so a value with repeated spaces collapses.
    script = "; ".join(f'echo {p}="$(getprop {p})"' for p in _FACT_PROPS)
    values: dict[str, str] = {}
    for line in adb.shell(script).splitlines():
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip()
    return DeviceFacts(
        *[values.get(p, "") for p in _FACT_PROPS], geometry=geometry(adb)
    )


# Real dumpsys output looks like:
#   topResumedActivity=ActivityRecord{211e438 u0 com.pkg/.MainActivity t838}
#   mCurrentFocus=Window{9dd1f37 u0 com.pkg/com.pkg.MainActivity}
# so the component is the first pkg/activity token on that line. [^\n]* keeps
# the search inside one line -- \s+ would happily match a newline and capture
# from the line below, which is exactly the bug this comment exists to prevent.
_COMPONENT = r"[^\n]*?([A-Za-z0-9_.]+/[A-Za-z0-9_.]+)"


def first_component(raw: str, key: str) -> str:
    """First `pkg/activity` for `key`, skipping lines like `key=null`.

    A multi-display device reports one line per display and the first is often
    null. Returning "" there silently disables every package-based safety rule,
    so we scan all occurrences rather than trusting the first.
    """
    for match in re.finditer(key + _COMPONENT, raw):
        if match.group(1):
            return match.group(1)
    return ""


def parse_state_probe(raw: str) -> dict[str, str]:
    ime = re.search(r"mInputShown=(\w+)", raw)
    wake = re.search(r"mWakefulness=(\w+)", raw)
    return {
        "activity": first_component(raw, r"(?:topResumedActivity|mResumedActivity)="),
        "focus": first_component(raw, r"mCurrentFocus="),
        "ime_shown": ime.group(1) if ime else "false",
        "wakefulness": wake.group(1) if wake else "",
    }


def state_probe(adb: Adb) -> dict[str, str]:
    return parse_state_probe(adb.shell(_STATE_PROBE_CMD))
