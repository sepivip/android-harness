import pytest

from android_harness.errors import GateDeniedError, HarnessError
from android_harness.safety import Policy
from android_harness.verbs import (
    Harness,
    escape_for_input,
    is_ascii_typable,
    untypable_characters,
)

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
    def __init__(self, focus="com.x/.Main", rotation="ROTATION_0"):
        self.calls, self.focus, self.rotation = [], focus, rotation

    def __init_subclass__(cls, **kw):  # pragma: no cover - defensive
        super().__init_subclass__(**kw)

    def shell(self, *args, **kw):
        joined = " ".join(args)
        self.calls.append(joined)
        if joined.startswith("wm size"):
            return (
                "Physical size: 1080x2400\nPhysical density: 420\n"
                f"mRotation={self.rotation}"
            )
        if "dumpsys window" in joined:
            # Multi-display shape: a null line first, the real one second.
            return "mCurrentFocus=null\n" + f"mCurrentFocus=Window{{1 u0 {self.focus}}}"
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


def _swipe_coords(adb):
    swipe = [c for c in adb.calls if c.startswith("input swipe")][0]
    _, _, x1, y1, x2, y2, _ms = swipe.split()
    return int(x1), int(y1), int(x2), int(y2)


def test_scroll_down_moves_finger_upward():
    """Content scrolls down when the finger travels up the screen."""
    adb = FakeAdb()
    _h(adb).scroll("down")
    x1, y1, x2, y2 = _swipe_coords(adb)
    assert y1 > y2, "finger must move up to scroll content down"
    assert x1 == x2


def test_scroll_stays_on_screen_in_landscape():
    """`wm size` reports NATURAL dimensions; taps live in the rotated space.

    On a rotated 1080x2400 device the screen is 2400x1080, so a centre computed
    from the natural size lands at y=1200 on a 1080-tall display and the gesture
    silently does nothing.
    """
    adb = FakeAdb(rotation="ROTATION_90")
    _h(adb).scroll("down")
    x1, y1, x2, y2 = _swipe_coords(adb)
    for value in (y1, y2):
        assert 0 <= value <= 1080, f"y={value} is off-screen in landscape"
    for value in (x1, x2):
        assert 0 <= value <= 2400, f"x={value} is off-screen in landscape"


def test_is_ascii_typable_rejects_georgian_and_emoji():
    assert is_ascii_typable("hello world") is True
    assert is_ascii_typable("გამარჯობა") is False
    assert is_ascii_typable("ok 🎉") is False


def test_escape_for_input_quotes_instead_of_stripping():
    """Measured on device: quoting handles spaces and stops glob expansion.

    Stripping metacharacters silently corrupted text ("p&ss$word" -> "pssword")
    and reported success, which is undebuggable in a masked password field.
    """
    assert escape_for_input("a b") == "'a b'"
    assert escape_for_input("*") == "'*'"
    # Nothing is dropped: every original character survives inside the quotes.
    for payload in ("p&ss$word", "a;b|c", "back\\slash", "star*glob?"):
        quoted = escape_for_input(payload)
        assert quoted.startswith("'") and quoted.endswith("'")
        for ch in payload:
            assert ch in quoted, f"{ch!r} was silently dropped from {payload!r}"


def test_escape_for_input_neutralises_embedded_single_quotes():
    assert escape_for_input("it's") == "'it'\\''s'"


def test_type_text_ascii_uses_quoted_input_text():
    adb = FakeAdb()
    _h(adb).type_text("hello world")
    assert "input text 'hello world'" in adb.joined()


def test_type_text_refuses_percent_rather_than_corrupting():
    """Measured: `input text '100%safe'` arrives as '100 afe'.

    `input` consumes % as part of its own %s escape, so there is no faithful
    encoding. Refusing beats silently typing the wrong thing.
    """
    adb = FakeAdb()
    with pytest.raises(HarnessError, match="%"):
        _h(adb).type_text("100%safe")
    assert "input text" not in adb.joined()


def test_untypable_characters_reports_what_would_break():
    assert untypable_characters("plain") == ""
    assert untypable_characters("100%safe") == "%"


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


def test_launch_quotes_the_uri_for_the_device_shell():
    """adb concatenates shell args, so an unquoted & backgrounds the command on
    the phone and nothing launches. Deep links contain & and spaces routinely."""
    adb = FakeAdb()
    uri = "google.navigation:q=Some Place&mode=d"
    _h(adb).launch("com.google.android.apps.maps", uri=uri)
    sent = [c for c in adb.calls if c.startswith("am start")][0]
    assert f"'{uri}'" in sent, f"uri was not quoted: {sent}"
    # The raw & must never appear outside the quotes.
    assert sent.count("'") >= 2


def test_launch_without_uri_resolves_launcher_activity():
    adb = FakeAdb()
    _h(adb).launch("com.x")
    assert "resolve-activity" in adb.joined()


def test_current_package_extracts_package_not_component():
    adb = FakeAdb(focus="com.example.app/com.example.app.MainActivity")
    assert _h(adb).current_package() == "com.example.app"


def test_current_package_survives_a_null_focus_line():
    """Real multi-display output starts with mCurrentFocus=null. Returning ""
    there disables every package-based safety rule -- including the permission
    gate -- so this must resolve to the real foreground package."""
    adb = FakeAdb(focus="com.google.android.permissioncontroller/.GrantActivity")
    assert _h(adb).current_package() == "com.google.android.permissioncontroller"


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
