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
        self.written, self.values = [], {}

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


def test_restore_skips_settings_that_were_unset(tmp_path):
    """A setting that read 'null' had no value; writing 'null' back is wrong."""
    path = tmp_path / "l.json"
    adb = FakeAdb()
    Ledger(path).record(LedgerEntry("global", "window_animation_scale", "null"))
    assert restore(adb, Ledger(path)) == []
    assert adb.written == []


def test_restore_on_empty_ledger_is_a_noop(tmp_path):
    adb = FakeAdb()
    assert restore(adb, Ledger(tmp_path / "absent.json")) == []
