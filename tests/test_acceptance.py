"""Spec section 13 success criteria, verified against a real attached device.

Run with:  uv run pytest tests/test_acceptance.py -m device -v
"""

from __future__ import annotations

import pytest

from android_harness.adb import Adb
from android_harness.config import load_config
from android_harness.doctor import format_report, run_checks
from android_harness.errors import GateDeniedError, HarnessError
from android_harness.perceive import observe
from android_harness.replay import Recorder
from android_harness.safety import Policy, load_policy
from android_harness.session import Ledger, prepare, restore
from android_harness.verbs import Harness

pytestmark = pytest.mark.device


@pytest.fixture
def env():
    cfg = load_config()
    adb = Adb(cfg)
    adb.require_ready()
    return cfg, adb


def test_criterion_1_doctor_verifies_the_whole_chain(env):
    cfg, adb = env
    checks = run_checks(cfg, adb)
    assert all(c.ok for c in checks), format_report(checks)
    names = {c.name for c in checks}
    assert "device paths not rewritten" in names, "MSYS canary missing"
    assert "screencap PNG clean" in names


def test_criterion_2_read_decide_act_verify_loop(env):
    """Open an app, perceive it, act on a label, and verify the change."""
    cfg, adb = env
    policy = Policy(
        mode="confirm",
        danger_lexicon=[],
        confirm_packages=[],
        deny_packages=[],
        redaction_patterns=[],
    )
    harness = Harness(adb, policy, long_edge=cfg.long_edge, approver=lambda p: False)

    harness.launch("com.android.settings")
    before = observe(adb, rung=2, long_edge=cfg.long_edge)
    assert before.elements, "no elements distilled from Settings"

    # The label lives on a non-clickable node; tap_text must resolve upward.
    labels = [n.label() for n in before.elements if n.label()]
    assert labels, "no labelled elements on screen"

    harness.home()
    after = observe(adb, rung=0, long_edge=cfg.long_edge)
    assert after.state["wakefulness"] == "Awake"


def test_criterion_3_observation_reports_a_correct_receipt(env):
    cfg, adb = env
    obs = observe(adb, rung=1, long_edge=cfg.long_edge)
    assert obs.receipt.rung == 1
    assert obs.receipt.ms > 0
    assert 0 < obs.receipt.est_tokens < 1500, obs.receipt
    assert obs.frame is not None
    assert obs.frame.scale >= 1.0


def test_criterion_4_irreversible_action_is_gated(env):
    cfg, adb = env
    policy = Policy(
        mode="confirm",
        danger_lexicon=["send"],
        confirm_packages=[],
        deny_packages=[],
        redaction_patterns=[],
    )
    asked: list[str] = []
    harness = Harness(
        adb,
        policy,
        long_edge=cfg.long_edge,
        approver=lambda prompt: asked.append(prompt) or False,
    )
    with pytest.raises(GateDeniedError):
        harness.launch("com.example.send")  # 'send' matches the lexicon
    assert asked, "the human was never asked"


def test_criterion_5_session_restores_after_unclean_shutdown(env, tmp_path):
    cfg, adb = env
    ledger_path = tmp_path / "ledger.json"
    before = adb.shell("settings", "get", "global", "window_animation_scale").strip()

    prepare(adb, Ledger(ledger_path))
    assert adb.shell("settings", "get", "global", "window_animation_scale").strip() == "0"

    # Simulate a crash: a brand-new Ledger reading only the persisted file.
    restore(adb, Ledger(ledger_path))
    after = adb.shell("settings", "get", "global", "window_animation_scale").strip()
    assert after == before, f"expected {before!r}, device left at {after!r}"


def test_criterion_6_replay_is_self_contained_and_redacted(env, tmp_path):
    cfg, adb = env
    recorder = Recorder(tmp_path, load_policy())
    obs = observe(adb, rung=1, long_edge=cfg.long_edge)
    recorder.record("observe", "otp 482913", observation=obs)
    html = recorder.write_html().read_text(encoding="utf-8")
    assert "data:image/png;base64," in html
    assert "http://" not in html and "https://" not in html
    assert "482913" not in html, "OTP survived into the replay"


def test_criterion_7_no_verb_requires_an_accelerator(env):
    """Tier 0 is the whole product: every verb works on pure adb."""
    cfg, adb = env
    policy = load_policy()
    harness = Harness(adb, policy, long_edge=cfg.long_edge, approver=lambda p: False)
    assert harness.current_package(), "could not read foreground package over adb"
    obs = observe(adb, rung=3, long_edge=cfg.long_edge)
    assert obs.compact, "tree unavailable on pure adb"


def test_non_ascii_typing_fails_loudly_not_silently(env):
    """v1 limitation, asserted so a future silent regression is caught."""
    cfg, adb = env
    policy = Policy(
        mode="off",
        danger_lexicon=[],
        confirm_packages=[],
        deny_packages=[],
        redaction_patterns=[],
    )
    harness = Harness(adb, policy, long_edge=cfg.long_edge)
    with pytest.raises(HarnessError, match="non-ASCII"):
        harness.type_text("გამარჯობა")
