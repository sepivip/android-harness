"""Safety: classify actions, gate irreversible ones, redact secrets.

Enforced in the harness core, never in the model's prompt -- a prompt is a
suggestion, a gate is a control.

This module protects the human from the agent. The other half of the safety
posture (respecting the phone's own boundaries: FLAG_SECURE detection, no
integrity spoofing, no anti-detection) lives in capture.py and is a project
rule rather than a runtime check.
"""

from __future__ import annotations

import fnmatch
import pathlib
import re
import tomllib
from dataclasses import dataclass, field
from typing import Callable

from .errors import GateDeniedError, HarnessError

DEFAULT_POLICY = pathlib.Path("config/policy.toml")
REDACTED = "[redacted]"

DEFAULT_LEXICON = [
    "pay",
    "send",
    "confirm",
    "buy",
    "purchase",
    "transfer",
    "delete",
    "uninstall",
    "erase",
    "factory reset",
    # Permission and privilege grants. Found in real use: a Maps location
    # dialog sailed straight past the gate, so an unsupervised agent could
    # silently hand an app permanent access to the user's location.
    "grant",
    "permission",
]

#: The system permission and install UIs are ALWAYS confirm-worthy, whatever
#: wording they use. Matching the package rather than the words is precise:
#: it catches every permission dialog and produces no false positives
#: elsewhere, unlike putting a word as common as "allow" in the lexicon.
PERMISSION_PACKAGES = [
    "*permissioncontroller*",
    "*packageinstaller*",
]
DEFAULT_CONFIRM_PACKAGES = [
    "*bank*",
    "com.*.wallet",
    "*.messaging",
    *PERMISSION_PACKAGES,
]
# Patterns must capture the SECRET, not its label. A bare "password" pattern
# turns "password: hunter2" into "[redacted]: hunter2" -- masking the harmless
# word and publishing the secret. Group 2 is what gets replaced.
LABELLED_SECRET = (
    r"(?i)\b(password|passcode|pin|cvv|otp|code|seed phrase|iban)\b"
    r"\s*(?:is|was|:|=)?\s*(\S+)"
)
DEFAULT_REDACTION = [LABELLED_SECRET, r"\b\d{4,}\b"]


@dataclass
class Policy:
    mode: str = "confirm"
    danger_lexicon: list[str] = field(default_factory=list)
    confirm_packages: list[str] = field(default_factory=list)
    deny_packages: list[str] = field(default_factory=list)
    redaction_patterns: list[str] = field(default_factory=list)


def default_policy() -> Policy:
    """Used when no policy.toml exists: safe defaults, never 'off'."""
    return Policy(
        mode="confirm",
        danger_lexicon=list(DEFAULT_LEXICON),
        confirm_packages=list(DEFAULT_CONFIRM_PACKAGES),
        deny_packages=[],
        redaction_patterns=list(DEFAULT_REDACTION),
    )


VALID_MODES = frozenset({"off", "confirm", "dry-run"})


def load_policy(path: pathlib.Path | None = None) -> Policy:
    """Load policy.toml, falling back to safe defaults PER KEY.

    A partial file must not silently disable the gate: a policy.toml containing
    only `mode = "confirm"` previously produced an empty lexicon and empty
    package lists, so every action classified as "allow" while the config
    claimed to be confirming.
    """
    path = pathlib.Path(path) if path else DEFAULT_POLICY
    if not path.exists():
        return default_policy()
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    gate_cfg = data.get("gate", {})
    packages = data.get("packages", {})
    redaction = data.get("redaction", {})

    mode = gate_cfg.get("mode", "confirm")
    if mode not in VALID_MODES:
        raise HarnessError(
            f"{path}: [gate].mode is {mode!r}; must be one of {sorted(VALID_MODES)}."
        )

    return Policy(
        mode=mode,
        danger_lexicon=gate_cfg.get("danger_lexicon") or list(DEFAULT_LEXICON),
        confirm_packages=packages.get("confirm") or list(DEFAULT_CONFIRM_PACKAGES),
        deny_packages=packages.get("deny") or [],
        redaction_patterns=redaction.get("patterns") or list(DEFAULT_REDACTION),
    )


def _matches_any(value: str, globs: list[str]) -> bool:
    return any(fnmatch.fnmatch(value, glob) for glob in globs)


def classify(policy: Policy, *, action: str, label: str, package: str) -> str:
    """Return 'allow', 'confirm' or 'deny' for a proposed action."""
    if _matches_any(package, policy.deny_packages):
        return "deny"
    if _matches_any(package, policy.confirm_packages):
        return "confirm"
    haystack = label.casefold()
    if any(word.casefold() in haystack for word in policy.danger_lexicon):
        return "confirm"
    return "allow"


def has_capture_group(pattern: str) -> bool:
    """True when the pattern targets a labelled secret rather than masking whole."""
    try:
        return re.compile(pattern).groups > 0
    except re.error:
        return False


def redact(policy: Policy, text: str, *, labelled_only: bool = False) -> str:
    """Mask secrets before anything reaches a log, a replay, a prompt, or the model.

    A pattern with capture groups replaces only its LAST PARTICIPATING group, so
    `(password)\\s*[:=]\\s*(\\S+)` masks the value and keeps the label. A pattern
    with no groups is replaced whole.

    `labelled_only` keeps blunt whole-match patterns (e.g. any run of digits) out
    of human-facing approval prompts. Masking an IBAN there is right; masking the
    amount in "Pay 2500 GEL" destroys the very decision the gate exists to
    enable, leaving the human approving an unknown sum.
    """

    def _sub(match: re.Match[str]) -> str:
        if not match.groups():
            return REDACTED
        # lastindex is the last group that PARTICIPATED, which may be None when
        # every group is optional and none matched. Falling back to the whole
        # match keeps redaction from silently doing nothing.
        if match.lastindex is None:
            return REDACTED
        secret = match.group(match.lastindex)
        if not secret:
            return REDACTED
        return match.group(0).replace(secret, REDACTED)

    out = text
    for pattern in policy.redaction_patterns:
        if labelled_only and not has_capture_group(pattern):
            continue
        try:
            out = re.sub(pattern, _sub, out, flags=re.IGNORECASE)
        except re.error:
            continue  # a bad user pattern must not disable the rest
    return out


def gate(
    policy: Policy,
    *,
    action: str,
    label: str,
    package: str,
    approver: Callable[[str], bool],
) -> None:
    """Block an irreversible action until the human approves it."""
    verdict = classify(policy, action=action, label=label, package=package)
    if verdict == "deny":
        raise GateDeniedError(
            f"{action} on {package!r} refused: package is on the policy denylist."
        )
    if verdict == "allow" or policy.mode == "off":
        return
    # Redact BEFORE the label reaches a prompt: the approval path renders it
    # into a Windows toast (persisted in the Action Center) and a console line.
    # type_text gates on its own payload, so an unredacted prompt would publish
    # the very password or OTP the redaction rules exist to protect.
    #
    # labelled_only: the human must still be able to SEE what they are approving.
    # "Pay [redacted] GEL" is not a consent decision — only labelled secrets are
    # masked here, while blunt digit-run masking still applies to logs/replays.
    prompt = f"{action}: {redact(policy, label, labelled_only=True)!r} in {package}"
    if policy.mode == "dry-run":
        raise GateDeniedError(f"dry-run mode: would have performed {prompt}")
    if not approver(prompt):
        raise GateDeniedError(
            f"{prompt} was not approved. If this ran unattended, no human could "
            "answer and the gate denies by design — re-run interactively to "
            "approve, or narrow the policy for this specific action. Do not "
            "retry in a loop."
        )
