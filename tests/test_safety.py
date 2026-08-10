import dataclasses

import pytest

from android_harness.errors import GateDeniedError, HarnessError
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
    with pytest.raises(GateDeniedError, match="not approved"):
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


def test_permission_dialogs_require_approval():
    """Found in real use: a Maps location dialog sailed past the gate, so an
    agent could have granted permanent location access unsupervised."""
    policy = default_policy()
    for package in (
        "com.google.android.permissioncontroller",
        "com.android.permissioncontroller",
        "com.google.android.packageinstaller",
    ):
        assert (
            classify(policy, action="tap", label="While using the app", package=package)
            == "confirm"
        ), package


def test_permission_gate_does_not_overtrigger_on_ordinary_apps():
    """Matching the package, not the word "allow", keeps this precise."""
    policy = default_policy()
    for package in ("com.android.settings", "com.google.android.apps.maps", "com.x"):
        assert (
            classify(policy, action="tap", label="Allow", package=package) == "allow"
        ), package


def test_partial_policy_file_keeps_defaults_rather_than_disabling_the_gate(tmp_path):
    """A file with only `mode` used to yield empty lists, so everything was
    classified 'allow' while the config claimed to be confirming."""
    path = tmp_path / "policy.toml"
    path.write_text('[gate]\nmode = "confirm"\n', encoding="utf-8")
    policy = load_policy(path)
    assert policy.danger_lexicon, "lexicon silently emptied"
    assert policy.confirm_packages, "package list silently emptied"
    assert (
        classify(policy, action="tap", label="Confirm payment", package="com.mybank.app")
        == "confirm"
    )


def test_invalid_mode_is_rejected_loudly(tmp_path):
    path = tmp_path / "policy.toml"
    path.write_text('[gate]\nmode = "yolo"\n', encoding="utf-8")
    with pytest.raises(HarnessError, match="must be one of"):
        load_policy(path)


def test_redaction_masks_the_secret_not_the_label():
    """A bare "password" pattern turns "password: hunter2" into
    "[redacted]: hunter2" -- masking the harmless word and publishing the
    secret. The value must be what disappears."""
    policy = default_policy()
    out = redact(policy, "password: hunter2")
    assert "hunter2" not in out
    assert "password" in out.lower()


def test_redaction_covers_card_length_digit_runs():
    """\\b\\d{4,8}\\b cannot match a 16-digit PAN: no word boundary inside a run."""
    assert "4111111111111111" not in redact(default_policy(), "card 4111111111111111")


def test_gate_prompt_is_redacted_before_it_reaches_a_human(monkeypatch):
    """The prompt is rendered into a Windows toast that persists in the Action
    Center, so an unredacted payload would publish the very secret we mask."""
    seen: list[str] = []
    policy = dataclasses.replace(
        POLICY,
        danger_lexicon=["send"],
        redaction_patterns=default_policy().redaction_patterns,
    )
    with pytest.raises(GateDeniedError):
        gate(
            policy,
            action="type",
            label="send password: hunter2",
            package="com.x",
            approver=lambda prompt: seen.append(prompt) or False,
        )
    assert seen, "approver was never called"
    assert "hunter2" not in seen[0]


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
