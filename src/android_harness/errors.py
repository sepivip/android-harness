"""Typed errors. Every failure the agent can act on has its own class."""


class HarnessError(Exception):
    """Base for every android-harness failure."""


class AdbError(HarnessError):
    """An adb invocation failed or returned unusable output."""


class NoDeviceError(HarnessError):
    """No device is attached, or the configured serial is not present."""


class UnauthorizedError(HarnessError):
    """Device is attached but USB debugging is not authorized.

    This is a human-in-the-loop state, never a retryable error.
    """


class CaptureProtectedError(HarnessError):
    """The screen is capture-protected (FLAG_SECURE). We report, never bypass."""


class GateDeniedError(HarnessError):
    """The safety gate denied an irreversible action."""
