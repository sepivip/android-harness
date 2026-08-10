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
