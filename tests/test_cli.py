from android_harness.cli import SKILL_BODY, USAGE, main
from android_harness.helpers import load_agent_workspace


def test_skill_flag_prints_a_registerable_body(capsys):
    assert main(["--skill"]) == 0
    out = capsys.readouterr().out
    assert "android-harness" in out
    assert len(out.strip().splitlines()) > 5


def test_skill_body_documents_the_verification_loop():
    text = SKILL_BODY.lower()
    assert "observe" in text
    assert "wait_stable" in text
    assert "ground truth" in text


def test_skill_body_states_the_safety_posture():
    text = SKILL_BODY
    assert "FLAG_SECURE" in text
    assert "respected, not" in text
    assert "ASCII-only" in text


def test_unknown_flag_returns_nonzero(capsys):
    assert main(["--nope"]) == 2
    assert "unknown option" in capsys.readouterr().err


def test_help_lists_the_three_modes(capsys):
    assert main(["--help"]) == 0
    out = capsys.readouterr().out
    assert "--doctor" in out and "--skill" in out
    assert "<<'PY'" in USAGE


def _frontmatter(doc: str) -> dict:
    """Parse the frontmatter the way a YAML parser would.

    Deliberately strict about the failure that actually bit us: a plain scalar
    containing ": " silently loses its value.
    """
    lines = doc.splitlines()
    assert lines[0] == "---", "must open with YAML frontmatter"
    closing = lines.index("---", 1)
    block = lines[1:closing]

    out: dict[str, str] = {}
    key = None
    folded: list[str] = []
    for line in block:
        if line.startswith("  ") and key:
            folded.append(line.strip())
            continue
        if key:
            out[key] = " ".join(folded).strip()
            folded = []
        raw_key, _, raw_value = line.partition(":")
        key = raw_key.strip()
        value = raw_value.strip()
        if value in (">-", ">", "|", "|-"):
            folded = []
        else:
            assert ": " not in value or value.startswith(('"', "'")), (
                f"{key!r} is a plain scalar containing ': ' — YAML will read it "
                f"as a nested mapping and drop the value: {value!r}"
            )
            out[key] = value.strip("\"'")
            key = None
    if key:
        out[key] = " ".join(folded).strip()
    return out


def test_skill_document_is_a_valid_installable_skill_file():
    """`--skill > SKILL.md` must produce something Claude Code can index.

    Without a parseable description the skill still loads, but Claude sees no
    description and can never reach for it on its own — a silent failure.
    """
    from android_harness.cli import SKILL_DESCRIPTION, SKILL_NAME, skill_document

    front = _frontmatter(skill_document(command="/path/to/android-harness"))
    assert {"name", "description", "when_to_use", "allowed-tools"} <= set(front)
    assert front["name"] == SKILL_NAME
    assert front["description"] == SKILL_DESCRIPTION, (
        "description did not survive YAML round-trip"
    )
    assert front["description"] != SKILL_NAME, "description collapsed to the name"
    assert "/path/to/android-harness" in front["allowed-tools"]


def test_skill_name_and_description_respect_the_documented_limits():
    from android_harness.cli import (
        SKILL_DESCRIPTION,
        SKILL_NAME,
        SKILL_WHEN_TO_USE,
    )

    assert len(SKILL_NAME) <= 64
    assert SKILL_NAME == SKILL_NAME.lower()
    assert all(c.isalnum() or c == "-" for c in SKILL_NAME)
    # Hermes truncates the description to 57 chars + "..." in its skill index,
    # so a long trigger-stuffed description is decapitated there. Claude Code
    # still gets full coverage because it also reads when_to_use.
    assert 0 < len(SKILL_DESCRIPTION) <= 57, (
        f"description is {len(SKILL_DESCRIPTION)} chars; Hermes truncates at 57"
    )
    assert SKILL_DESCRIPTION.endswith("."), "Hermes house style: one sentence"
    assert len(SKILL_WHEN_TO_USE) > 100, "trigger phrases belong in when_to_use"
    # Claude Code's listing (name + description + when_to_use) truncates at ~1536.
    listing = f"{SKILL_NAME}{SKILL_DESCRIPTION}{SKILL_WHEN_TO_USE}"
    assert len(listing) <= 1536, f"listing would be truncated ({len(listing)})"
    # Belt and braces: ": " in a plain YAML scalar silently destroys the value.
    for text in (SKILL_DESCRIPTION, SKILL_WHEN_TO_USE):
        assert ": " not in text, f"': ' would break a plain YAML scalar: {text!r}"
        for token in ("<", ">"):
            assert token not in text, "XML-ish tokens are rejected"


def test_skill_document_carries_the_fields_both_harnesses_need():
    """One artifact serves Claude Code and Hermes; neither may lose its keys."""
    from android_harness.cli import skill_document

    doc = skill_document(command="ah")
    for field in (
        "name:",
        "description:",
        "when_to_use:",  # Claude Code routing
        "version:",
        "license:",
        "platforms: [windows]",  # Hermes platform gating
        "allowed-tools:",  # Claude Code pre-approval
        "metadata:",
        "hermes:",
        "requires_toolsets: [terminal]",
    ):
        assert field in doc, f"missing {field!r}"


def test_skill_body_documents_triggers_for_harnesses_that_ignore_when_to_use():
    """Hermes reads only the description for routing, then the body once
    activated — so the triggers must also exist as a body section."""
    from android_harness.cli import skill_document

    doc = skill_document(command="ah")
    assert "## When to Use" in doc
    assert "Don't use for" in doc
    assert "## Verification" in doc


def test_skill_document_carries_the_safety_rules_the_agent_must_follow():
    from android_harness.cli import skill_document

    doc = skill_document(command="ah")
    assert "FLAG_SECURE" in doc and "respected, not" in doc
    assert "ASCII-only" in doc
    assert "gated" in doc
    assert "unauthorized" in doc, "the human-only connection step must be stated"


def test_committed_skill_copy_has_no_machine_local_paths():
    """`.claude/skills/` is published, and Hermes' Skills Hub installs from that
    exact path in a GitHub repo. A baked-in absolute path breaks every other
    user — Hermes' authoring rules call it "an instant review flag"."""
    import pathlib

    published = (
        pathlib.Path(__file__).parent.parent
        / ".claude/skills/android-harness/SKILL.md"
    )
    if not published.exists():  # generated by `--skill --portable`
        return
    text = published.read_text(encoding="utf-8")
    for marker in (":/", ":\\", "\\Users\\", "/Users/", ".venv"):
        assert marker not in text, f"machine-local path leaked: {marker!r}"


def test_skill_document_embeds_the_resolved_command_everywhere():
    from android_harness.cli import skill_document

    doc = skill_document(command="XYZCMD")
    assert "{command}" not in doc, "placeholder left unsubstituted"
    assert doc.count("XYZCMD") >= 3


def test_read_script_decodes_utf8_regardless_of_console_codepage():
    """A Georgian string literal in the agent's script must survive.

    Python decodes stdin with the console code page (cp1252 on a default
    Windows box), which turns those bytes into lone surrogates and makes
    compile() die with "surrogates not allowed" before any line runs.
    """
    import io

    from android_harness.cli import read_script

    program = 'q = "გამარჯობა ცოდორეთის ტბა"  # 17·km, don’t\n'

    class FakeStdin:
        def __init__(self, data: bytes):
            self.buffer = io.BytesIO(data)

    got = read_script(FakeStdin(program.encode("utf-8")))
    assert got == program
    assert "გამარჯობა" in got
    compile(got, "<agent-script>", "exec")  # must not raise


def test_read_script_accepts_an_already_decoded_stream():
    import io

    from android_harness.cli import read_script

    assert read_script(io.StringIO("print(1)\n")) == "print(1)\n"


def test_force_utf8_io_reconfigures_both_streams():
    """A default Windows console is cp1252, so printing a Georgian label raises
    UnicodeEncodeError and kills the agent's whole run. The tree itself is clean
    UTF-8 -- only the terminal was lossy."""
    from android_harness.cli import _force_utf8_io

    calls = []

    class FakeStream:
        def reconfigure(self, **kw):
            calls.append(kw)

    import sys as _sys

    original = (_sys.stdout, _sys.stderr)
    _sys.stdout, _sys.stderr = FakeStream(), FakeStream()
    try:
        _force_utf8_io()
    finally:
        _sys.stdout, _sys.stderr = original

    assert len(calls) == 2
    assert all(c["encoding"] == "utf-8" for c in calls)
    assert all(c["errors"] == "replace" for c in calls)


def test_force_utf8_io_survives_streams_without_reconfigure():
    from android_harness.cli import _force_utf8_io

    import sys as _sys

    original = (_sys.stdout, _sys.stderr)
    _sys.stdout, _sys.stderr = object(), object()
    try:
        _force_utf8_io()  # must not raise
    finally:
        _sys.stdout, _sys.stderr = original


def test_empty_stdin_is_reported_not_silently_successful(monkeypatch, capsys):
    """An empty script used to exec("") and exit 0, looking like success."""
    import io
    import sys as _sys

    monkeypatch.setattr(_sys, "stdin", io.StringIO("   \n"))
    assert main([]) == 2
    assert "no script on stdin" in capsys.readouterr().err


def test_agent_workspace_loads_into_namespace(tmp_path):
    path = tmp_path / "agent_helpers.py"
    path.write_text("def my_helper():\n    return 42\n", encoding="utf-8")
    ns: dict = {}
    assert load_agent_workspace(ns, path) is True
    assert ns["my_helper"]() == 42


def test_agent_workspace_absent_is_not_an_error(tmp_path):
    ns: dict = {}
    assert load_agent_workspace(ns, tmp_path / "nope.py") is False


def test_agent_workspace_sees_harness_names(tmp_path):
    """Helpers must be able to call observe/tap_text without importing."""
    path = tmp_path / "agent_helpers.py"
    path.write_text("def uses_observe():\n    return observe(rung=1)\n", encoding="utf-8")
    ns = {"observe": lambda rung=1: f"observed rung={rung}"}
    load_agent_workspace(ns, path)
    assert ns["uses_observe"]() == "observed rung=1"
