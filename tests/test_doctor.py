import pytest

from android_harness.adb import Adb
from android_harness.config import load_config
from android_harness.doctor import Check, check_path_rewrite, format_report, run_checks


class FakeAdb:
    def __init__(self, reply):
        self.reply = reply

    def shell(self, *a, **k):
        return self.reply


def test_path_rewrite_check_passes_when_path_survives():
    check = check_path_rewrite(FakeAdb("/sdcard/android-harness-probe"))
    assert check.ok is True


def test_path_rewrite_check_fails_on_msys_mangling():
    check = check_path_rewrite(
        FakeAdb("C:/Program Files/Git/sdcard/android-harness-probe")
    )
    assert check.ok is False
    assert "MSYS" in check.detail or "Git Bash" in check.detail


def test_format_report_marks_failures_visibly():
    text = format_report(
        [Check("adb pinned", True, "ok"), Check("device authorized", False, "tap Allow")]
    )
    assert "PASS" in text and "FAIL" in text
    assert "tap Allow" in text
    assert "1 check(s) failed" in text


def test_format_report_reports_all_clear():
    assert "all checks passed" in format_report([Check("x", True, "ok")])


@pytest.mark.device
def test_doctor_passes_against_real_device():
    cfg = load_config()
    checks = run_checks(cfg, Adb(cfg))
    report = format_report(checks)
    assert all(c.ok for c in checks), report
