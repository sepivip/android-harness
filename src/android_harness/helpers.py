"""The namespace pre-imported into every agent script.

One agent turn = one script = one screenshot. That is the whole reason the CLI
takes a program on stdin instead of exposing one tool call per tap: fifteen taps
through fifteen tool calls costs fifteen round trips and fifteen observations.
"""

from __future__ import annotations

import pathlib

from . import perceive as perceive_mod
from . import tree as tree_mod
from .device import facts as device_facts
from .settle import wait_stable as _wait_stable

AGENT_WORKSPACE = pathlib.Path("agent-workspace/agent_helpers.py")


def build_namespace(cfg, adb, harness, recorder) -> dict:
    def observe(rung: int = 1):
        """Look at the phone. 1=pixels, 2=numbered elements, 3=tree, 4=OCR."""
        obs = perceive_mod.observe(adb, rung=rung, long_edge=cfg.long_edge)
        recorder.record("observe", f"rung={rung}", observation=obs)
        return obs

    def wait_stable(timeout_s: float = 3.0) -> bool:
        """Wait until the screen stops changing. Never use sleep()."""
        return _wait_stable(
            lambda: adb.exec_out("screencap", "-p"), timeout_s=timeout_s
        )

    # Every wrapper records AFTER the action succeeds. Recording first would put
    # gate denials and adb failures into the replay as actions that happened --
    # in a forensic artifact that is worse than no record at all.
    def tap(x, y, frame=None):
        pos = harness.tap(x, y, frame)
        recorder.record("tap", f"{pos}")
        return pos

    def tap_text(query: str, index: int = 0, exact: bool = False):
        pos = harness.tap_text(query, index=index, exact=exact)
        recorder.record("tap_text", f"{query!r} -> {pos}")
        return pos

    def type_text(text: str):
        result = harness.type_text(text)
        recorder.record("type_text", text)
        return result

    def launch(package: str, uri: str | None = None):
        result = harness.launch(package, uri)
        recorder.record("launch", uri or package)
        return result

    def swipe(*a, **k):
        result = harness.swipe(*a, **k)
        recorder.record("swipe", f"{a}")
        return result

    def scroll(direction: str, amount: float = 0.6):
        result = harness.scroll(direction, amount)
        recorder.record("scroll", direction)
        return result

    def crop(frame, box):
        """Rung 5: re-read a sub-rect of `frame` at device resolution."""
        return perceive_mod.crop(frame, box)

    namespace = {
        # context
        "cfg": cfg,
        "adb": adb,
        "harness": harness,
        "recorder": recorder,
        "device_facts": lambda: device_facts(adb),
        # perception
        "observe": observe,
        "wait_stable": wait_stable,
        "crop": crop,
        # actions
        "tap": tap,
        "tap_text": tap_text,
        "type_text": type_text,
        "launch": launch,
        "swipe": swipe,
        "scroll": scroll,
        "long_press": harness.long_press,
        "key": harness.key,
        "back": harness.back,
        "home": harness.home,
        "recents": harness.recents,
        "current_package": harness.current_package,
        # tree utilities
        "find_text": tree_mod.find_text,
        "parse_tree": tree_mod.parse,
        "distill": tree_mod.distill,
        "render_compact": tree_mod.render_compact,
    }
    load_agent_workspace(namespace)
    return namespace


def load_agent_workspace(namespace: dict, path: pathlib.Path | None = None) -> bool:
    """Auto-load the agent-editable helper file, if present.

    This is where the agent writes helpers it discovers it needs mid-task; they
    persist into every later run. Returns True if a file was loaded.
    """
    path = pathlib.Path(path) if path else AGENT_WORKSPACE
    if not path.exists():
        return False
    code = path.read_text(encoding="utf-8")
    exec(compile(code, str(path), "exec"), namespace)  # noqa: S102
    return True
