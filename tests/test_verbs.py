import pytest

from android_harness.errors import GateDeniedError, HarnessError
from android_harness.safety import Policy
from android_harness.verbs import Harness, escape_for_input, is_ascii_typable

POLICY = Policy(
    mode="confirm",
    danger_lexicon=["send"],
    confirm_packages=[],
    deny_packages=[],
    redaction_patterns=[],
)

TREE_WITH_SEND = (
    "<?xml version='1.0' encoding='UTF-8'?><hierarchy>"
    "<node class='android.view.View' text='' content-desc='' resource-id='' "
    "bounds='[0,0][200,200]' clickable='true' scrollable='false'>"
    "<node class='android.widget.TextView' text='Send money' content-desc='' "
    "resource-id='' bounds='[10,10][100,50]' clickable='false' scrollable='false'/>"
    "</node></hierarchy>"
)


class FakeAdb:
    def __init__(self, focus="com.x/.Main"):
        self.calls, self.focus = [], focus

    def shell(self, *args, **kw):
        joined = " ".join(args)
        self.calls.append(joined)
        if "dumpsys window" in joined:
            return f"mCurrentFocus=Window{{1 u0 {self.focus}}}"
        if joined.startswith("wm size"):
            return "Physical size: 1080x2400\nPhysical density: 420"
        return ""

    def exec_out(self, *args, **kw):
        return b""

    def joined(self):
        return " | ".join(self.calls)


def _h(adb, approver=lambda p: True):
    return Harness(adb, POLICY, approver=approver)


def test_tap_issues_input_tap_with_integer_coords():
    adb = FakeAdb()
    assert _h(adb).tap(100.4, 200.6) == (100, 201)
    assert "input tap 100 201" in adb.joined()


def test_tap_maps_frame_space_to_device_pixels():
    import io

    from PIL import Image

    from android_harness.capture import downscale

    buf = io.BytesIO()
    Image.new("RGB", (1080, 2400), (1, 2, 3)).save(buf, format="PNG")
    frame = downscale(buf.getvalue(), long_edge=1200)  # scale 2.0

    adb = FakeAdb()
    assert _h(adb).tap(100, 200, frame=frame) == (200, 400)
    assert "input tap 200 400" in adb.joined()


def test_long_press_uses_motionevent_not_swipe():
    adb = FakeAdb()
    _h(adb).long_press(10, 20, ms=50)
    joined = adb.joined()
    assert "motionevent DOWN" in joined and "motionevent UP" in joined
    assert "input swipe" not in joined


def test_scroll_rejects_unknown_direction():
    with pytest.raises(ValueError, match="direction must be one of"):
        _h(FakeAdb()).scroll("sideways")


def test_scroll_down_moves_finger_upward():
    """Content scrolls down when the finger travels up the screen."""
    adb = FakeAdb()
    _h(adb).scroll("down")
    swipe = [c for c in adb.calls if c.startswith("input swipe")][0]
    _, _, x1, y1, x2, y2, _ms = swipe.split()
    assert int(y1) > int(y2), "finger must move up to scroll content down"
    assert x1 == x2


def test_is_ascii_typable_rejects_georgian_and_emoji():
    assert is_ascii_typable("hello world") is True
    assert is_ascii_typable("გამარჯობა") is False
    assert is_ascii_typable("ok 🎉") is False


def test_escape_for_input_encodes_spaces_and_strips_metacharacters():
    assert escape_for_input("a b") == "a%sb"
    assert "'" not in escape_for_input("it's")
    for ch in "&|;<>()$`\\\"":
        assert ch not in escape_for_input(f"a{ch}b")


def test_type_text_ascii_uses_input_text():
    adb = FakeAdb()
    _h(adb).type_text("hello world")
    assert "input text hello%sworld" in adb.joined()


def test_type_text_refuses_non_ascii_loudly():
    """A silent no-op would make the agent believe it typed. It must raise."""
    adb = FakeAdb()
    with pytest.raises(HarnessError, match="non-ASCII"):
        _h(adb).type_text("გამარჯობა")
    assert "input text" not in adb.joined()


def test_launch_prefers_deep_link_when_uri_given():
    adb = FakeAdb()
    _h(adb).launch("com.x", uri="myapp://home")
    joined = adb.joined()
    assert "android.intent.action.VIEW" in joined and "myapp://home" in joined


def test_launch_without_uri_resolves_launcher_activity():
    adb = FakeAdb()
    _h(adb).launch("com.x")
    assert "resolve-activity" in adb.joined()


def test_current_package_extracts_package_not_component():
    adb = FakeAdb(focus="com.example.app/com.example.app.MainActivity")
    assert _h(adb).current_package() == "com.example.app"


def test_tap_text_resolves_label_to_clickable_ancestor():
    adb = FakeAdb()
    harness = _h(adb)
    harness._tree_xml = lambda: TREE_WITH_SEND
    # centre of the clickable PARENT [0,0][200,200], not the label [10,10][100,50]
    assert harness.tap_text("Send money") == (100, 100)


def test_dangerous_tap_text_is_gated():
    adb = FakeAdb()
    harness = _h(adb, approver=lambda p: False)
    harness._tree_xml = lambda: TREE_WITH_SEND
    with pytest.raises(GateDeniedError):
        harness.tap_text("Send money")
    assert "input tap" not in adb.joined()


def test_tap_text_raises_when_nothing_matches():
    adb = FakeAdb()
    harness = _h(adb)
    harness._tree_xml = lambda: TREE_WITH_SEND
    with pytest.raises(LookupError, match="no node matching"):
        harness.tap_text("Nonexistent")


def test_tap_text_reports_index_out_of_range():
    adb = FakeAdb()
    harness = _h(adb)
    harness._tree_xml = lambda: TREE_WITH_SEND
    with pytest.raises(LookupError, match="out of range"):
        harness.tap_text("Send money", index=5)
