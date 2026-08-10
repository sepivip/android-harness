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

1. `observe(rung=1)` — pixels + state. Cheap (~800 tokens). This is the default.
2. Act: `tap_text(...)`, `tap(x, y, frame)`, `type_text(...)`, `launch(pkg, uri)`.
3. `wait_stable()` — never `sleep()`.
4. `observe()` again to verify. The capture is the ground truth.

Escalate with `observe(rung=2)` for numbered tappable elements, `rung=3` for the
full tree, `rung=4` for OCR. Every observation reports its cost in
`obs.receipt` — check it, and do not escalate without a reason.

## Rules

- Prefer `launch(pkg, uri="...")` deep links over tapping through menus: they
  skip whole sequences and are immune to layout drift.
- Use `tap_text` rather than raw coordinates when a label exists. It resolves
  the label to its nearest clickable ancestor, which is usually a different
  node than the one holding the text.
- Irreversible actions (pay, send, delete) are gated and will prompt the human.
  Do not try to route around the gate.
- A black screen means the app set FLAG_SECURE. That is respected, not
  bypassed: check `obs.capture_protected`, then use the tree or ask the human.
- `type_text` is ASCII-only on this version. Non-ASCII (Georgian, emoji) raises
  a clear error — ask the human to type it. Reading non-ASCII works fine.
- Write helpers you wish existed into `agent-workspace/agent_helpers.py`; they
  are auto-loaded into every later script.
"""

USAGE = """\
android-harness — drive a real Android phone from Windows over ADB

  android-harness --doctor        verify the whole chain
  android-harness --skill         print the agent skill body
  android-harness <<'PY' ... PY   run a script with helpers in scope
"""

KNOWN_FLAGS = {"--doctor", "--skill", "--help", "-h"}


def read_script(stream=None) -> str:
    """Read the agent's program from stdin as UTF-8, always.

    Agent scripts legitimately contain non-ASCII string literals (a Georgian
    search query, an emoji). Python decodes stdin with the console code page --
    cp1252 here -- which turns those bytes into lone surrogates, and compiling
    the result dies with "surrogates not allowed" before a single line runs.
    Reading the raw buffer bypasses the console's encoding entirely.
    """
    stream = stream if stream is not None else sys.stdin
    buffer = getattr(stream, "buffer", None)
    if buffer is not None:
        return buffer.read().decode("utf-8", errors="replace")
    return stream.read()  # already-decoded stream (tests, pipes set up by callers)


def _force_utf8_io() -> None:
    """Make stdout/stderr UTF-8 regardless of the Windows console code page.

    Measured: a default Windows console gives cp1252, so an agent script that
    prints a Georgian label (or a curly apostrophe, or "17·km") does not merely
    render badly -- it raises UnicodeEncodeError and kills the whole run. The
    accessibility tree itself is clean UTF-8; only the terminal was lossy.
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):  # pragma: no cover - exotic streams
                pass


def main(argv: list[str] | None = None) -> int:
    _force_utf8_io()
    args = list(sys.argv[1:] if argv is None else argv)

    unknown = [a for a in args if a.startswith("-") and a not in KNOWN_FLAGS]
    if unknown:
        print(f"unknown option: {unknown[0]}\n\n{USAGE}", file=sys.stderr)
        return 2
    if "--help" in args or "-h" in args:
        print(USAGE)
        return 0
    if "--skill" in args:
        print(SKILL_BODY)
        return 0

    cfg = load_config()
    adb = Adb(cfg)

    if "--doctor" in args:
        checks = run_checks(cfg, adb)
        print(format_report(checks))
        return 0 if all(c.ok for c in checks) else 1

    # Read the agent's program BEFORE any device work. Belt-and-braces against
    # a subprocess draining stdin (adb now uses stdin=DEVNULL, but this also
    # means a device failure cannot lose the script the user already typed).
    source = read_script()
    if not source.strip():
        print(
            "no script on stdin — pipe one in, e.g.\n\n"
            "  android-harness <<'PY'\n  print(observe().receipt)\n  PY\n",
            file=sys.stderr,
        )
        return 2

    # Anchored to the config directory, not the CWD, so a crash recovery run
    # from anywhere still finds the previous session's ledger.
    policy = load_policy(cfg.policy_path)
    ledger = Ledger(cfg.ledger_path)
    recorder = Recorder(pathlib.Path("runs") / time.strftime("%Y%m%d-%H%M%S"), policy)

    adb.require_ready()
    # Repair an unclean previous shutdown before touching anything else.
    for item in restore(adb, ledger):
        print(f"recovered {item}", file=sys.stderr)
    prepare(adb, ledger)
    try:
        harness = Harness(adb, policy, long_edge=cfg.long_edge)
        namespace = build_namespace(cfg, adb, harness, recorder)
        exec(compile(source, "<agent-script>", "exec"), namespace)  # noqa: S102
        return 0
    except KeyboardInterrupt:
        print("\ninterrupted — restoring device", file=sys.stderr)
        return 130
    finally:
        for item in restore(adb, ledger):
            print(f"restored {item}", file=sys.stderr)
        print(f"replay: {recorder.write_html()}", file=sys.stderr)
