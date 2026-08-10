import os

import pytest

from android_harness.errors import HarnessError
from android_harness.session import (
    NORMALIZED_SETTINGS,
    Ledger,
    LedgerEntry,
    prepare,
    restore,
)


class FakeAdb:
    def __init__(self):
        self.written, self.values, self.deleted = [], {}, []

    def shell(self, *args, **kw):
        cmd = " ".join(args)
        if cmd.startswith("settings get"):
            _, _, ns, key = cmd.split()
            return self.values.get((ns, key), "null")
        if cmd.startswith("settings put"):
            _, _, ns, key, value = cmd.split()
            self.written.append((ns, key, value))
            self.values[(ns, key)] = value
            return ""
        if cmd.startswith("settings delete"):
            _, _, ns, key = cmd.split()
            self.deleted.append((ns, key))
            self.values.pop((ns, key), None)
            return ""
        return ""


def test_ledger_round_trips_entries(tmp_path):
    ledger = Ledger(tmp_path / "l.json")
    ledger.record(LedgerEntry("global", "window_animation_scale", "1.0"))
    assert Ledger(tmp_path / "l.json").entries()[0].previous == "1.0"


def test_ledger_keeps_the_original_value_on_rerecord(tmp_path):
    """Re-recording after our own write would make restore a no-op."""
    ledger = Ledger(tmp_path / "l.json")
    ledger.record(LedgerEntry("global", "window_animation_scale", "1.0"))
    ledger.record(LedgerEntry("global", "window_animation_scale", "0"))
    assert ledger.entries()[0].previous == "1.0"
    assert len(ledger.entries()) == 1


def test_corrupt_ledger_raises_with_recovery_instructions(tmp_path):
    path = tmp_path / "l.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(HarnessError, match="corrupt"):
        Ledger(path).entries()


def test_prepare_reads_before_writing(tmp_path):
    adb = FakeAdb()
    adb.values[("global", "window_animation_scale")] = "1.0"
    ledger = Ledger(tmp_path / "l.json")
    prepare(adb, ledger)
    recorded = {(e.namespace, e.key): e.previous for e in ledger.entries()}
    assert recorded[("global", "window_animation_scale")] == "1.0"
    assert ("global", "window_animation_scale", "0") in adb.written


def test_restore_puts_every_recorded_value_back(tmp_path):
    adb = FakeAdb()
    for ns, key, _ in NORMALIZED_SETTINGS:
        adb.values[(ns, key)] = "1.0"
    ledger = Ledger(tmp_path / "l.json")
    prepare(adb, ledger)
    adb.written.clear()
    restored = restore(adb, ledger)
    assert len(restored) == len(NORMALIZED_SETTINGS)
    for ns, key, _ in NORMALIZED_SETTINGS:
        assert (ns, key, "1.0") in adb.written
    assert ledger.entries() == []


def test_restore_after_unclean_shutdown_uses_persisted_ledger(tmp_path):
    path = tmp_path / "l.json"
    adb = FakeAdb()
    Ledger(path).record(LedgerEntry("global", "window_animation_scale", "0.5"))
    restored = restore(adb, Ledger(path))
    assert restored
    assert ("global", "window_animation_scale", "0.5") in adb.written


def test_restore_deletes_settings_that_were_previously_unset(tmp_path):
    """The inverse of "was unset" is DELETE, not "do nothing".

    On a stock phone `settings get global window_animation_scale` returns null
    until Developer Options is opened. Skipping meant we set it to 0, cleared
    the ledger, and left animations permanently off with no record to repair
    from -- the exact outcome this module exists to prevent.
    """
    path = tmp_path / "l.json"
    adb = FakeAdb()
    Ledger(path).record(LedgerEntry("global", "window_animation_scale", "null"))
    restored = restore(adb, Ledger(path))
    assert restored == ["global.window_animation_scale -> (unset)"]
    assert ("global", "window_animation_scale") in adb.deleted


def test_full_cycle_on_a_stock_phone_leaves_no_trace(tmp_path):
    """prepare() then restore() on a device where nothing was ever set."""
    adb = FakeAdb()  # every `settings get` returns "null"
    ledger = Ledger(tmp_path / "l.json")
    prepare(adb, ledger)
    assert all(v == "0" for v in adb.values.values())
    restore(adb, ledger)
    for ns, key, _ in NORMALIZED_SETTINGS:
        assert (ns, key) in adb.deleted, f"{key} left behind on a stock phone"


def test_ledger_write_is_atomic(tmp_path, monkeypatch):
    """A torn write would brick the mechanism that repairs crashes."""
    path = tmp_path / "l.json"
    ledger = Ledger(path)
    ledger.record(LedgerEntry("global", "a", "1"))

    real_replace = os.replace
    monkeypatch.setattr(
        "android_harness.session.os.replace",
        lambda *a, **k: (_ for _ in ()).throw(OSError("crash mid-write")),
    )
    with pytest.raises(OSError):
        ledger.record(LedgerEntry("global", "b", "2"))
    monkeypatch.setattr("android_harness.session.os.replace", real_replace)

    # The original ledger is still intact and readable.
    assert [e.key for e in Ledger(path).entries()] == ["a"]


def test_ledger_with_unknown_schema_reports_corruption(tmp_path):
    path = tmp_path / "l.json"
    path.write_text('[{"unexpected": 1}]', encoding="utf-8")
    with pytest.raises(HarnessError, match="corrupt"):
        Ledger(path).entries()


def test_restore_on_empty_ledger_is_a_noop(tmp_path):
    adb = FakeAdb()
    assert restore(adb, Ledger(tmp_path / "absent.json")) == []
