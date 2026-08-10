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
    raw = adb.shell("wm size; wm density")
    size = re.search(r"Override size:\s*(\d+)x(\d+)", raw) or re.search(
        r"Physical size:\s*(\d+)x(\d+)", raw
    )
    dens = re.search(r"Override density:\s*(\d+)", raw) or re.search(
        r"Physical density:\s*(\d+)", raw
    )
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


# Real dumpsys output looks like:
#   topResumedActivity=ActivityRecord{211e438 u0 com.pkg/.MainActivity t838}
#   mCurrentFocus=Window{9dd1f37 u0 com.pkg/com.pkg.MainActivity}
# so the component is the first pkg/activity token on that line. [^\n]* keeps
# the search inside one line -- \s+ would happily match a newline and capture
# from the line below, which is exactly the bug this comment exists to prevent.
_COMPONENT = r"[^\n]*?([A-Za-z0-9_.]+/[A-Za-z0-9_.]+)"


def parse_state_probe(raw: str) -> dict[str, str]:
    activity = re.search(
        r"(?:topResumedActivity|mResumedActivity)=" + _COMPONENT, raw
    )
    focus = re.search(r"mCurrentFocus=" + _COMPONENT, raw)
    ime = re.search(r"mInputShown=(\w+)", raw)
    wake = re.search(r"mWakefulness=(\w+)", raw)
    return {
        "activity": activity.group(1) if activity else "",
        "focus": focus.group(1) if focus else "",
        "ime_shown": ime.group(1) if ime else "false",
        "wakefulness": wake.group(1) if wake else "",
    }


def state_probe(adb: Adb) -> dict[str, str]:
    return parse_state_probe(adb.shell(_STATE_PROBE_CMD))
