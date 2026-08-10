"""MCP stdio server. Same core as the CLI, different doorway.

The CLI is the cheaper interface for multi-step work -- one script, one
screenshot, one round trip. This exists so MCP clients that cannot pipe a
program can still drive the phone, one verb per call.
"""

from __future__ import annotations

import atexit
import pathlib
import time

from mcp.server import MCPServer

from .adb import Adb
from .config import load_config
from .doctor import format_report, run_checks
from .perceive import observe as observe_impl
from .replay import Recorder
from .safety import load_policy
from .session import Ledger, prepare, restore
from .verbs import Harness

TOOL_NAMES = (
    "observe",
    "tap",
    "tap_text",
    "swipe",
    "long_press",
    "scroll",
    "type_text",
    "key",
    "back",
    "home",
    "recents",
    "launch",
    "current_package",
    "doctor",
)


def build_server(*, prepare_device: bool = True) -> MCPServer:
    cfg = load_config()
    adb = Adb(cfg)
    policy = load_policy(cfg.policy_path)
    ledger = Ledger(cfg.ledger_path)
    recorder = Recorder(
        pathlib.Path("runs") / time.strftime("%Y%m%d-%H%M%S"), policy
    )
    harness = Harness(adb, policy, long_edge=cfg.long_edge)

    server = MCPServer(
        "android-harness",
        instructions=(
            "Drive a real Android phone over ADB. Call observe() first, act, "
            "then observe() again to verify — the capture is the ground truth. "
            "Every observation reports its cost; do not escalate rungs without "
            "a reason. Irreversible actions are gated and will prompt the human."
        ),
    )

    @server.tool()
    def observe(rung: int = 1) -> str:
        """Look at the phone. rung 1=pixels, 2=numbered elements, 3=tree, 4=OCR."""
        obs = observe_impl(adb, rung=rung, long_edge=cfg.long_edge)
        recorder.record("observe", f"rung={rung}", observation=obs)
        header = f"{obs.receipt} protected={obs.capture_protected}"
        body = obs.compact or "(no tree read at this rung)"
        if obs.capture_protected:
            body = (
                "CAPTURE_PROTECTED: this screen is FLAG_SECURE (banking/DRM/OTP). "
                "The image is withheld by design and must not be guessed at.\n" + body
            )
        return f"{header}\nstate={obs.state}\n{body}"

    @server.tool()
    def tap(x: int, y: int) -> str:
        """Tap device coordinates."""
        pos = harness.tap(x, y)
        recorder.record("tap", f"{pos}")
        return f"tapped {pos}"

    @server.tool()
    def tap_text(query: str, index: int = 0, exact: bool = False) -> str:
        """Tap the element labelled `query`, resolved to its clickable ancestor."""
        pos = harness.tap_text(query, index=index, exact=exact)
        recorder.record("tap_text", f"{query!r} -> {pos}")
        return f"tapped {query!r} at {pos}"

    @server.tool()
    def swipe(x1: int, y1: int, x2: int, y2: int, ms: int = 300) -> str:
        """Swipe between two device coordinates."""
        harness.swipe(x1, y1, x2, y2, ms)
        recorder.record("swipe", f"({x1},{y1})->({x2},{y2})")
        return "swiped"

    @server.tool()
    def long_press(x: int, y: int, ms: int = 800) -> str:
        """Press and hold at device coordinates."""
        harness.long_press(x, y, ms)
        recorder.record("long_press", f"({x},{y}) {ms}ms")
        return "long-pressed"

    @server.tool()
    def scroll(direction: str, amount: float = 0.6) -> str:
        """Scroll up, down, left or right."""
        harness.scroll(direction, amount)
        recorder.record("scroll", direction)
        return f"scrolled {direction}"

    @server.tool()
    def type_text(text: str) -> str:
        """Type text into the focused field. ASCII only in this version."""
        harness.type_text(text)
        recorder.record("type_text", text)
        return "typed"

    @server.tool()
    def key(name: str) -> str:
        """Send a key event by name (enter, delete, search, paste, ...)."""
        harness.key(name)
        recorder.record("key", name)
        return f"key {name}"

    @server.tool()
    def back() -> str:
        """Press Back."""
        harness.back()
        recorder.record("key", "back")
        return "back"

    @server.tool()
    def home() -> str:
        """Go to the home screen."""
        harness.home()
        recorder.record("key", "home")
        return "home"

    @server.tool()
    def recents() -> str:
        """Open the recent-apps switcher."""
        harness.recents()
        recorder.record("key", "recents")
        return "recents"

    @server.tool()
    def launch(package: str, uri: str = "") -> str:
        """Launch an app, preferring a deep link when `uri` is given."""
        harness.launch(package, uri or None)
        recorder.record("launch", uri or package)
        return f"launched {package}"

    @server.tool()
    def current_package() -> str:
        """Return the package name of the foreground app."""
        return harness.current_package()

    @server.tool()
    def doctor() -> str:
        """Verify the whole chain: adb, authorization, capture, OCR."""
        return format_report(run_checks(cfg, adb))

    def teardown() -> None:
        try:
            restore(adb, ledger)
        finally:
            recorder.write_html()

    server.android_harness_teardown = teardown

    if prepare_device:
        adb.require_ready()
        restore(adb, ledger)  # repair an unclean previous shutdown
        prepare(adb, ledger)
        # A stdio server can be killed without a clean shutdown; atexit is the
        # last chance to hand the phone back the way we found it.
        atexit.register(teardown)

    return server


def main() -> int:
    server = build_server()
    try:
        server.run()
        return 0
    finally:
        server.android_harness_teardown()
