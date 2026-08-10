"""The action surface. Small on purpose.

Every verb here works on pure ADB with nothing installed on the phone. The one
exception is non-ASCII typing (see type_text): `input text` builds key events
through KeyCharacterMap, which is ASCII-only, and Android 14 answers
`cmd clipboard` with "No shell command implementation" -- so there is no
pure-ADB path to typing Georgian or emoji at all.
"""

from __future__ import annotations

import re
import time
from typing import Callable

from . import toast
from . import tree as tree_mod
from .adb import Adb
from .capture import Frame
from .device import first_component, geometry
from .errors import HarnessError
from .safety import Policy, gate

_KEYCODES = {
    "back": "KEYCODE_BACK",
    "home": "KEYCODE_HOME",
    "recents": "KEYCODE_APP_SWITCH",
    "enter": "KEYCODE_ENTER",
    "tab": "KEYCODE_TAB",
    "delete": "KEYCODE_DEL",
    "escape": "KEYCODE_ESCAPE",
    "search": "KEYCODE_SEARCH",
    "paste": "KEYCODE_PASTE",
    "volume_up": "KEYCODE_VOLUME_UP",
    "volume_down": "KEYCODE_VOLUME_DOWN",
}

_SCROLL_DIRECTIONS = ("up", "down", "left", "right")


def is_ascii_typable(text: str) -> bool:
    """True when every character has a KeyCharacterMap entry (printable ASCII)."""
    return all(32 <= ord(ch) < 127 for ch in text)


#: `input text` performs its own %s -> space substitution before typing, so a
#: literal % cannot survive: "100%safe" arrives as "100 afe". Measured, not
#: assumed. There is no escape for it, so we refuse rather than corrupt.
UNTYPABLE_CHARS = "%"


def quote_for_device(value: str) -> str:
    """Quote `value` as ONE argument for the device's shell.

    adb joins shell arguments into a single command string, so anything
    unquoted is re-parsed on the phone: a space splits the argument and an
    ampersand backgrounds the command. Deep-link URIs routinely contain both.
    `'\\''` is the POSIX close-escape-reopen idiom for an embedded quote.
    """
    return "'" + value.replace("'", "'\\''") + "'"


def escape_for_input(text: str) -> str:
    """Quote `text` as a single argument for `input text`.

    Measured on the reference device: with proper single-quoting, spaces work
    directly (no %s needed) and glob metacharacters stop expanding --
    `input text '*'` types an asterisk instead of the root directory listing.
    Nothing is silently stripped; characters that cannot be typed faithfully
    raise in `type_text` instead.
    """
    return quote_for_device(text)


def untypable_characters(text: str) -> str:
    """The characters in `text` that `input text` cannot reproduce."""
    return "".join(sorted({ch for ch in text if ch in UNTYPABLE_CHARS}))


class Harness:
    def __init__(
        self,
        adb: Adb,
        policy: Policy,
        *,
        long_edge: int = 1092,
        approver: Callable[[str], bool] | None = None,
    ) -> None:
        self.adb = adb
        self.policy = policy
        self.long_edge = long_edge
        self.approver = approver or (
            lambda prompt: toast.approve("android-harness needs approval", prompt)
        )

    # ---- introspection --------------------------------------------------
    def current_package(self) -> str:
        """Foreground package, or "" if it genuinely cannot be determined.

        Reads several focus lines (multi-display devices report one per display
        and the first is often null) and falls back to the resumed activity.
        An empty answer here disables every package-based safety rule, so it is
        worth two greps to avoid.
        """
        raw = self.adb.shell(
            "dumpsys window | grep -m4 mCurrentFocus; "
            "dumpsys activity activities | grep -m1 -E "
            "'topResumedActivity|mResumedActivity'"
        )
        component = first_component(raw, r"mCurrentFocus=") or first_component(
            raw, r"(?:topResumedActivity|mResumedActivity)="
        )
        return component.split("/")[0] if component else ""

    def _tree_xml(self) -> str:
        return tree_mod.dump(self.adb)

    def _gate(self, action: str, label: str) -> None:
        gate(
            self.policy,
            action=action,
            label=label,
            package=self.current_package(),
            approver=self.approver,
        )

    # ---- pointer --------------------------------------------------------
    def tap(self, x: float, y: float, frame: Frame | None = None) -> tuple[int, int]:
        """Tap. With `frame`, x/y are in that frame's image space, not device.

        Gated on the foreground package. A coordinate carries no label, so the
        danger lexicon cannot apply here -- but the package allow/denylist can,
        and without this an agent could reach any button by index (via
        set_of_mark) and bypass the gate entirely.
        """
        if frame is not None:
            x, y = frame.to_device(x, y)
        x, y = round(x), round(y)
        self._gate("tap", f"({x}, {y})")
        self.adb.shell("input", "tap", str(x), str(y))
        return (x, y)

    def tap_text(self, query: str, index: int = 0, exact: bool = False) -> tuple[int, int]:
        """Find a label, then tap its nearest clickable ancestor.

        This is the project's core primitive: on real screens the node holding
        the text is usually NOT the node that accepts the tap.
        """
        root = tree_mod.parse(self._tree_xml())
        hits = tree_mod.find_text(root, query, exact=exact)
        if not hits:
            raise LookupError(f"no node matching {query!r}")
        if index >= len(hits):
            raise LookupError(
                f"{query!r} matched {len(hits)} node(s); index {index} out of range"
            )
        node = hits[index]
        self._gate("tap", node.label() or query)
        target = tree_mod.tap_target(node)
        x, y = target.center()
        self.adb.shell("input", "tap", str(x), str(y))
        return (x, y)

    def swipe(self, x1: float, y1: float, x2: float, y2: float, ms: int = 300) -> None:
        self.adb.shell(
            "input",
            "swipe",
            str(round(x1)),
            str(round(y1)),
            str(round(x2)),
            str(round(y2)),
            str(ms),
        )

    def long_press(self, x: float, y: float, ms: int = 800) -> None:
        """A stationary hold. `input swipe` cannot express this."""
        x, y = str(round(x)), str(round(y))
        self.adb.shell(f"input motionevent DOWN {x} {y}")
        time.sleep(ms / 1000)
        self.adb.shell(f"input motionevent UP {x} {y}")

    def scroll(self, direction: str, amount: float = 0.6) -> None:
        if direction not in _SCROLL_DIRECTIONS:
            raise ValueError(f"direction must be one of {list(_SCROLL_DIRECTIONS)}")
        geo = geometry(self.adb).as_displayed()
        cx, cy = geo.width // 2, geo.height // 2
        span = round(min(geo.width, geo.height) * amount / 2)
        # Content moves opposite to the finger: to scroll DOWN the finger goes up.
        deltas = {
            "up": (0, -span),
            "down": (0, span),
            "left": (-span, 0),
            "right": (span, 0),
        }
        dx, dy = deltas[direction]
        self.swipe(cx + dx, cy + dy, cx - dx, cy - dy, ms=300)

    # ---- keyboard -------------------------------------------------------
    def key(self, name: str) -> None:
        self.adb.shell("input", "keyevent", _KEYCODES.get(name, name))

    def back(self) -> None:
        self.key("back")

    def home(self) -> None:
        self.key("home")

    def recents(self) -> None:
        self.key("recents")

    def type_text(self, text: str) -> None:
        self._gate("type", text[:60])
        if not is_ascii_typable(text):
            from .unicode_input import type_unicode

            type_unicode(self.adb, text)
            return
        bad = untypable_characters(text)
        if bad:
            raise HarnessError(
                f"Cannot type {bad!r} faithfully: `input text` consumes % as part "
                "of its own %s escape, so it would be silently corrupted "
                "(e.g. '100%safe' arrives as '100 afe'). Rephrase, or type it "
                "on the phone yourself."
            )
        self.adb.shell("input", "text", escape_for_input(text))

    # ---- navigation -----------------------------------------------------
    def launch(self, package: str, uri: str | None = None) -> None:
        """Launch an app, preferring a deep link.

        Deep links skip entire multi-tap sequences and are immune to layout
        drift, so they are tried first whenever the caller knows one.
        """
        self._gate("launch", uri or package)
        if uri:
            # The URI MUST be quoted: adb concatenates shell arguments, so an
            # unquoted "&" (ubiquitous in deep links) would background the
            # command on the device and silently launch nothing.
            self.adb.shell(
                "am",
                "start",
                "-a",
                "android.intent.action.VIEW",
                "-d",
                quote_for_device(uri),
                package,
            )
            return
        resolved = self.adb.shell(
            "cmd",
            "package",
            "resolve-activity",
            "--brief",
            "-c",
            "android.intent.category.LAUNCHER",
            package,
        ).splitlines()
        component = resolved[-1].strip() if resolved else ""
        if "/" in component:
            self.adb.shell("am", "start", "-S", "-W", "-n", component)
        else:
            self.adb.shell(
                "monkey", "-p", package, "-c", "android.intent.category.LAUNCHER", "1"
            )
