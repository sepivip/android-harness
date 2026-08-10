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

from .errors import GateDeniedError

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
]
DEFAULT_CONFIRM_PACKAGES = ["*bank*", "com.*.wallet", "*.messaging"]
DEFAULT_REDACTION = [r"\b\d{4,8}\b"]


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


def load_policy(path: pathlib.Path | None = None) -> Policy:
    path = pathlib.Path(path) if path else DEFAULT_POLICY
    if not path.exists():
        return default_policy()
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    return Policy(
        mode=data.get("gate", {}).get("mode", "confirm"),
        danger_lexicon=data.get("gate", {}).get("danger_lexicon", []),
        confirm_packages=data.get("packages", {}).get("confirm", []),
        deny_packages=data.get("packages", {}).get("deny", []),
        redaction_patterns=data.get("redaction", {}).get("patterns", []),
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


def redact(policy: Policy, text: str) -> str:
    """Mask secrets before anything reaches a log, a replay, or the model."""
    out = text
    for pattern in policy.redaction_patterns:
        try:
            out = re.sub(pattern, REDACTED, out, flags=re.IGNORECASE)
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
    prompt = f"{action}: {label!r} in {package}"
    if policy.mode == "dry-run":
        raise GateDeniedError(f"dry-run mode: would have performed {prompt}")
    if not approver(prompt):
        raise GateDeniedError(f"{prompt} was denied by the human.")
