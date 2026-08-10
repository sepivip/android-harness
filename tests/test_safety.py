import dataclasses

import pytest

from android_harness.errors import GateDeniedError
from android_harness.safety import (
    Policy,
    classify,
    default_policy,
    gate,
    load_policy,
    redact,
)

POLICY = Policy(
    mode="confirm",
    danger_lexicon=["pay", "send", "delete"],
    confirm_packages=["*bank*"],
    deny_packages=["com.evil.app"],
    redaction_patterns=[r"\b\d{4,8}\b"],
)


def test_classify_allows_ordinary_navigation():
    assert classify(POLICY, action="tap", label="Settings", package="com.x") == "allow"


def test_classify_confirms_on_danger_lexicon():
    assert classify(POLICY, action="tap", label="Send money", package="com.x") == "confirm"


def test_classify_is_case_insensitive():
    assert classify(POLICY, action="tap", label="SEND MONEY", package="com.x") == "confirm"


def test_classify_confirms_on_package_glob():
    assert classify(POLICY, action="tap", label="Home", package="com.mybank.app") == "confirm"


def test_classify_denies_denylisted_package():
    assert classify(POLICY, action="tap", label="Home", package="com.evil.app") == "deny"


def test_redact_masks_otp_like_numbers():
    out = redact(POLICY, "Your code is 482913")
    assert "482913" not in out
    assert "[redacted]" in out


def test_redact_survives_an_invalid_user_pattern():
    policy = dataclasses.replace(POLICY, redaction_patterns=["([unclosed", r"\d{6}"])
    assert "482913" not in redact(policy, "code 482913")


def test_gate_raises_when_approver_declines():
    with pytest.raises(GateDeniedError, match="denied"):
        gate(
            POLICY,
            action="tap",
            label="Send money",
            package="com.x",
            approver=lambda prompt: False,
        )


def test_gate_passes_when_approver_accepts():
    gate(
        POLICY,
        action="tap",
        label="Send money",
        package="com.x",
        approver=lambda prompt: True,
    )


def test_gate_does_not_ask_for_ordinary_actions():
    calls = []
    gate(
        POLICY,
        action="tap",
        label="Settings",
        package="com.x",
        approver=lambda prompt: calls.append(prompt) or True,
    )
    assert calls == []


def test_gate_never_calls_approver_for_denied_packages():
    calls = []
    with pytest.raises(GateDeniedError, match="denylist"):
        gate(
            POLICY,
            action="tap",
            label="Home",
            package="com.evil.app",
            approver=lambda prompt: calls.append(prompt) or True,
        )
    assert calls == []


def test_dry_run_mode_blocks_everything_dangerous_without_asking():
    policy = dataclasses.replace(POLICY, mode="dry-run")
    with pytest.raises(GateDeniedError, match="dry-run"):
        gate(
            policy,
            action="tap",
            label="Send money",
            package="com.x",
            approver=lambda prompt: True,
        )


def test_off_mode_allows_dangerous_actions():
    policy = dataclasses.replace(POLICY, mode="off")
    gate(
        policy,
        action="tap",
        label="Send money",
        package="com.x",
        approver=lambda prompt: False,
    )


def test_missing_policy_file_falls_back_to_safe_defaults(tmp_path):
    policy = load_policy(tmp_path / "absent.toml")
    assert policy.mode == "confirm", "absent policy must never mean 'off'"
    assert policy == default_policy()
    assert classify(policy, action="tap", label="Pay now", package="com.x") == "confirm"


def test_load_policy_reads_a_real_file(tmp_path):
    path = tmp_path / "policy.toml"
    path.write_text(
        """
[gate]
mode = "dry-run"
danger_lexicon = ["zap"]
[packages]
confirm = ["com.a"]
deny = ["com.b"]
[redaction]
patterns = ["secret"]
""",
        encoding="utf-8",
    )
    policy = load_policy(path)
    assert policy.mode == "dry-run"
    assert policy.danger_lexicon == ["zap"]
    assert policy.deny_packages == ["com.b"]
    assert redact(policy, "my secret") == "my [redacted]"
