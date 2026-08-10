"""Reversible session: nothing we change on the phone survives the session.

Every value is read with `settings get` BEFORE it is written, and the inverse is
journaled to disk, so an unclean shutdown can still be repaired on next start.
This is a personal daily-driver phone; leaving animations disabled because the
harness crashed is not acceptable.
"""

from __future__ import annotations

import json
import pathlib
from dataclasses import asdict, dataclass

from .adb import Adb
from .errors import HarnessError

# (namespace, key, desired value)
NORMALIZED_SETTINGS: tuple[tuple[str, str, str], ...] = (
    ("global", "window_animation_scale", "0"),
    ("global", "transition_animation_scale", "0"),
    ("global", "animator_duration_scale", "0"),
)

DEFAULT_LEDGER = pathlib.Path("config/session-ledger.json")
UNSET_VALUES = {"", "null", "None"}


@dataclass(frozen=True)
class LedgerEntry:
    namespace: str
    key: str
    previous: str


class Ledger:
    def __init__(self, path: pathlib.Path | None = None) -> None:
        self.path = pathlib.Path(path) if path else DEFAULT_LEDGER

    def entries(self) -> list[LedgerEntry]:
        if not self.path.exists():
            return []
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8") or "[]")
        except json.JSONDecodeError as exc:
            raise HarnessError(
                f"Session ledger at {self.path} is corrupt: {exc}. Inspect it and "
                "restore the listed settings by hand, then delete the file."
            ) from exc
        return [LedgerEntry(**item) for item in raw]

    def record(self, entry: LedgerEntry) -> None:
        items = self.entries()
        if any(e.namespace == entry.namespace and e.key == entry.key for e in items):
            # Keep the ORIGINAL value. Re-recording after our own write would
            # journal the normalized value and make restore a no-op.
            return
        items.append(entry)
        self._write(items)

    def clear(self) -> None:
        self._write([])

    def _write(self, items: list[LedgerEntry]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps([asdict(i) for i in items], indent=2), encoding="utf-8"
        )


def prepare(adb: Adb, ledger: Ledger) -> None:
    """Normalize the device for determinism, journaling the inverse first."""
    for namespace, key, desired in NORMALIZED_SETTINGS:
        previous = adb.shell("settings", "get", namespace, key).strip()
        ledger.record(LedgerEntry(namespace, key, previous))
        adb.shell("settings", "put", namespace, key, desired)


def restore(adb: Adb, ledger: Ledger) -> list[str]:
    """Put every journaled value back. Safe to call when the ledger is empty."""
    restored: list[str] = []
    for entry in ledger.entries():
        if entry.previous in UNSET_VALUES:
            continue
        adb.shell("settings", "put", entry.namespace, entry.key, entry.previous)
        restored.append(f"{entry.namespace}.{entry.key} -> {entry.previous}")
    ledger.clear()
    return restored
