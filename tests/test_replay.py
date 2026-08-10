import base64
import io

from PIL import Image

from android_harness.replay import Recorder
from android_harness.safety import Policy

POLICY = Policy(
    mode="confirm",
    danger_lexicon=[],
    confirm_packages=[],
    deny_packages=[],
    redaction_patterns=[r"\b\d{4,8}\b"],
)


def _png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (20, 40), (5, 5, 5)).save(buf, format="PNG")
    return buf.getvalue()


def test_recorder_writes_single_self_contained_html(tmp_path):
    rec = Recorder(tmp_path, POLICY)
    rec.record("tap", "Settings")
    out = rec.write_html()
    assert out.exists()
    html = out.read_text(encoding="utf-8")
    assert "<!doctype html>" in html.lower()
    assert "http://" not in html and "https://" not in html, "must be self-contained"


def test_recorder_redacts_secrets_in_detail(tmp_path):
    rec = Recorder(tmp_path, POLICY)
    rec.record("type", "code 482913")
    html = rec.write_html().read_text(encoding="utf-8")
    assert "482913" not in html
    assert "[redacted]" in html


def test_recorder_inlines_frames_as_base64(tmp_path):
    rec = Recorder(tmp_path, POLICY)
    rec.record("observe", "screen", png=_png())
    html = rec.write_html().read_text(encoding="utf-8")
    assert "data:image/png;base64," in html
    assert base64.b64encode(_png()).decode()[:40] in html


def test_recorder_escapes_html_in_detail(tmp_path):
    rec = Recorder(tmp_path, POLICY)
    rec.record("type", "<script>alert(1)</script>")
    html = rec.write_html().read_text(encoding="utf-8")
    assert "<script>" not in html
    assert "&lt;script&gt;" in html


def test_recorder_surfaces_capture_protection(tmp_path):
    class FakeReceipt:
        rung, ms, est_tokens, degraded_from = 3, 10, 100, "rung1-capture-protected"

    class FakeObs:
        receipt = FakeReceipt()
        capture_protected = True
        frame = None
        marked_png = None

    rec = Recorder(tmp_path, POLICY)
    rec.record("observe", "rung=1", observation=FakeObs())
    html = rec.write_html().read_text(encoding="utf-8")
    assert "CAPTURE_PROTECTED" in html
    assert "FLAG_SECURE" in html


def test_recorder_totals_perception_tokens(tmp_path):
    class R:
        def __init__(self, t):
            self.rung, self.ms, self.est_tokens, self.degraded_from = 1, 5, t, None

    class Obs:
        def __init__(self, t):
            self.receipt = R(t)
            self.capture_protected = False
            self.frame = None
            self.marked_png = None

    rec = Recorder(tmp_path, POLICY)
    rec.record("observe", "a", observation=Obs(300))
    rec.record("observe", "b", observation=Obs(450))
    assert "~750 perception tokens" in rec.write_html().read_text(encoding="utf-8")
