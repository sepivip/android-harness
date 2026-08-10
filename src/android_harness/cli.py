"""CLI: `android-harness <<'PY' ... PY` runs a script with helpers in scope."""

from __future__ import annotations

import pathlib
import shutil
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

SKILL_NAME = "android-harness"

# The listing (name + description + when_to_use) is ALL Claude sees before
# deciding to invoke a skill, and it is truncated from the end at ~1536 chars.
# So the action goes first and the user's own phrasings go next.
# These are emitted as YAML folded block scalars (verified to load correctly),
# and additionally kept free of ": " so they would survive as plain scalars too.
# That second belt matters: a plain scalar containing ": " is read as a nested
# mapping and the value is silently lost, leaving a skill that loads but reports
# its own name as its description and can therefore never be discovered. We hit
# exactly that on the first install. Enforced by a test.
SKILL_DESCRIPTION = (
    "Drive the user's real Android phone from this PC over ADB — open apps, read "
    "the screen, tap, type, swipe, and navigate multi-step flows. Use whenever the "
    "user wants something done ON their phone, such as \"open X on my phone\", "
    "\"what's on my phone screen\", \"check my phone\", \"tap that\", \"navigate to "
    "X in Maps\", reading a notification or SMS, or any task that only exists in a "
    "mobile app. Requires a USB-connected Android device with USB debugging "
    "authorised."
)

SKILL_WHEN_TO_USE = (
    "Trigger on phrasings like — my phone, on the phone, on my Android, open an "
    "app on my phone, what does my phone say, tap/type/swipe on the phone, phone "
    "screenshot, navigate in Maps, read my notifications, check a mobile-only app."
)

SKILL_BODY = """\
# android-harness

Drive a real Android phone from this PC over ADB. Nothing is installed on the
phone.

## Usage

Pipe a Python program in; helpers are already in scope. One turn = one script =
one screenshot, so do several steps per invocation rather than one call per tap:

    {command} <<'PY'
    launch("com.android.settings")
    wait_stable()
    obs = observe(rung=2)
    print(obs.compact)
    tap_text("Network & internet")
    PY

Check the connection first if anything looks wrong: `{command} --doctor`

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

## Connection is the human's job

The harness never enables debugging or authorises itself. If `--doctor` reports
the device is `unauthorized`, STOP and ask the user to tap "Allow" on the phone
(ticking "Always allow from this computer"). Never retry it in a loop.
"""


def _invocation() -> str:
    """How to invoke this harness on THIS machine.

    Baked into the generated skill so the installed copy works regardless of
    where the project lives. Forward slashes throughout: the skill's commands
    run through Git Bash on Windows.
    """
    argv0 = pathlib.Path(sys.argv[0])
    for candidate in (argv0, argv0.with_suffix(".exe")):
        if candidate.suffix.lower() == ".exe" and candidate.exists():
            return candidate.resolve().as_posix()
    found = shutil.which(SKILL_NAME)
    if found:
        return pathlib.Path(found).as_posix()
    return f"{pathlib.Path(sys.executable).as_posix()} -m android_harness"


def _yaml_folded(key: str, value: str, width: int = 78) -> str:
    """Emit `key` as a YAML folded block scalar.

    A plain (unquoted) YAML scalar MUST NOT contain ": " -- the parser reads it
    as a nested mapping and the value is lost. Our description legitimately
    contains colons ("over ADB: open apps") and both quote characters, so a
    block scalar is the only form that needs no escaping at all. Getting this
    wrong is silent: the skill still loads, but with no usable description, so
    Claude can never discover it on its own.
    """
    lines: list[str] = []
    current = "  "
    for word in value.split():
        if len(current) + len(word) + 1 > width and current.strip():
            lines.append(current.rstrip())
            current = "  "
        current += word + " "
    if current.strip():
        lines.append(current.rstrip())
    return f"{key}: >-\n" + "\n".join(lines)


def skill_document(command: str | None = None) -> str:
    """A complete, installable SKILL.md: YAML frontmatter plus the body.

    The CLI is the single source of truth for its own instructions, so the
    registered skill cannot drift from the code -- re-run the install one-liner
    after a pull and the docs are current.
    """
    command = command or _invocation()
    frontmatter = "\n".join(
        [
            "---",
            f"name: {SKILL_NAME}",
            _yaml_folded("description", SKILL_DESCRIPTION),
            _yaml_folded("when_to_use", SKILL_WHEN_TO_USE),
            f'allowed-tools: "Bash({command} *)"',
            "---",
            "",
        ]
    )
    return frontmatter + SKILL_BODY.replace("{command}", command)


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
        print(skill_document())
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
