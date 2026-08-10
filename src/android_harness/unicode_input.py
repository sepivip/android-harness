"""Non-ASCII text entry (Georgian, emoji) — currently unavailable in Tier 0.

WHAT WE MEASURED (reference device, Android 14 / SDK 34, 2026-08-10):

  * `adb shell input text` builds key events through KeyCharacterMap, which is
    ASCII-only. Control experiment in one focused field, same session:
        input text "hello"      -> lands
        input text "გამარჯობა"  -> does not land
  * `cmd clipboard` on Android 14 answers "No shell command implementation",
    so the usual no-install clipboard route is closed.
  * scrcpy-server pushed to /data/local/tmp starts correctly and the real
    scrcpy client drives it, but a hand-rolled client speaking its control
    protocol did not take effect -- INJECT_TEXT with plain ASCII also failed,
    which rules out a clipboard permission boundary and points at the
    handshake. scrcpy's control protocol is explicitly internal and
    version-locked, so getting it right is a v2-sized piece of work.

CONSEQUENCE: v1 refuses non-ASCII loudly rather than failing silently. A silent
no-op here is the worst outcome -- the agent would believe it typed a message
that never arrived.

The two viable routes, both deferred to a v2 decision:
  1. A Unicode IME (the approach Appium and Maestro use): install, enable, set,
     type, restore, and optionally uninstall. Definitively works; costs the
     zero-install property.
  2. Finish the scrcpy control-protocol client, pinning the server jar by
     SHA-256 and asserting its version at push time.
"""

from __future__ import annotations

from .adb import Adb
from .errors import HarnessError

UNSUPPORTED_MESSAGE = (
    "Cannot type non-ASCII text ({sample!r}) on Tier 0.\n"
    "  `adb shell input text` is ASCII-only (KeyCharacterMap has no Georgian or "
    "emoji), and Android 14 exposes no shell clipboard command.\n"
    "  Measured on this device: 'hello' lands, 'გამარჯობა' does not.\n"
    "  Options: type it yourself on the phone, or enable a Unicode IME "
    "(planned for v2). Reading Georgian works fine — it arrives as UTF-8 from "
    "the accessibility tree."
)


def type_unicode(adb: Adb, text: str) -> None:
    """Refuse loudly. Never silently no-op: the agent must not believe it typed."""
    sample = text[:24]
    raise HarnessError(UNSUPPORTED_MESSAGE.format(sample=sample))
