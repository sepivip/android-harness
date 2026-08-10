from android_harness.device import (
    Geometry,
    facts,
    first_component,
    geometry,
    parse_rotation,
    parse_state_probe,
    state_probe,
)


class FakeAdb:
    def __init__(self, replies):
        self.replies, self.calls = list(replies), []

    def shell(self, *args, **kw):
        self.calls.append(args)
        return self.replies.pop(0)


def test_geometry_parses_wm_output():
    adb = FakeAdb(["Physical size: 1080x2400\nPhysical density: 420"])
    assert geometry(adb) == Geometry(width=1080, height=2400, density=420)


def test_geometry_prefers_override_when_present():
    adb = FakeAdb(
        [
            "Physical size: 1080x2400\nOverride size: 720x1600\n"
            "Physical density: 420\nOverride density: 320"
        ]
    )
    assert geometry(adb) == Geometry(width=720, height=1600, density=320)


def test_geometry_uses_one_adb_call():
    adb = FakeAdb(["Physical size: 1080x2400\nPhysical density: 420"])
    geometry(adb)
    assert len(adb.calls) == 1


# Verbatim shape of real dumpsys output observed on the reference device.
REAL_PROBE = (
    "  topResumedActivity=ActivityRecord{211e438 u0 com.example.app/.MainActivity t838}\n"
    "  mCurrentFocus=Window{9dd1f37 u0 com.example.app/com.example.app.MainActivity}\n"
    "    mInputShown=true\n"
    "  mWakefulness=Awake\n"
)


def test_state_probe_uses_exactly_one_adb_call():
    adb = FakeAdb([REAL_PROBE])
    result = state_probe(adb)
    assert len(adb.calls) == 1, "rung 0 must batch into one invocation"
    assert result["ime_shown"] == "true"
    assert result["wakefulness"] == "Awake"
    assert result["activity"] == "com.example.app/.MainActivity"
    assert result["focus"] == "com.example.app/com.example.app.MainActivity"


def test_activity_regex_does_not_bleed_across_lines():
    """The line has no component; the answer must be empty, not the next line's."""
    parsed = parse_state_probe(
        "  topResumedActivity=null\n  mCurrentFocus=Window{1 u0 com.other/.Act}\n"
    )
    assert parsed["activity"] == ""
    assert parsed["focus"] == "com.other/.Act"


# Verbatim from the reference device (a multi-display phone): the FIRST
# mCurrentFocus line is null, for a display nothing is focused on.
MULTI_DISPLAY_PROBE = (
    "  topResumedActivity=ActivityRecord{a63655c u0 "
    "com.android.launcher3/com.android.searchlauncher.SearchLauncher t818}\n"
    "  mCurrentFocus=null\n"
    "  mCurrentFocus=Window{411ce4f u0 "
    "com.android.launcher3/com.android.searchlauncher.SearchLauncher}\n"
    "    mInputShown=false\n"
    "  mWakefulness=Awake\n"
)


def test_focus_skips_null_lines_on_multi_display_devices():
    """Taking the first mCurrentFocus yields "null" on a healthy phone, and an
    empty package silently disables every package-based safety rule."""
    parsed = parse_state_probe(MULTI_DISPLAY_PROBE)
    assert parsed["focus"] == (
        "com.android.launcher3/com.android.searchlauncher.SearchLauncher"
    )
    assert parsed["activity"].startswith("com.android.launcher3/")


def test_first_component_returns_empty_when_nothing_matches():
    assert first_component("mCurrentFocus=null\n", r"mCurrentFocus=") == ""


def test_rotation_parsing_accepts_both_forms():
    assert parse_rotation("mRotation=ROTATION_90") == 1
    assert parse_rotation("mRotation=3") == 3
    assert parse_rotation("no rotation here") == 0


def test_as_displayed_swaps_axes_when_rotated():
    portrait = Geometry(1080, 2400, 420, rotation=0)
    assert portrait.as_displayed() == portrait
    landscape = Geometry(1080, 2400, 420, rotation=1)
    assert landscape.as_displayed().width == 2400
    assert landscape.as_displayed().height == 1080
    assert Geometry(1080, 2400, 420, rotation=2).as_displayed().width == 1080


def test_facts_keeps_fields_aligned_when_a_property_is_empty():
    """Positional parsing shifted every field up a slot when a leading getprop
    returned empty, so `model` silently reported the Android release."""
    reply = (
        "ro.product.manufacturer=\n"
        "ro.product.model=Pixel 9\n"
        "ro.build.version.release=15\n"
        "ro.build.version.sdk=35\n"
        "ro.build.fingerprint=goog/x/y\n"
        "ro.build.version.security_patch=2026-05-01\n"
        "Physical size: 1080x2400\nPhysical density: 420\nmRotation=ROTATION_0"
    )
    adb = FakeAdb([reply, reply])
    result = facts(adb)
    assert result.manufacturer == ""
    assert result.model == "Pixel 9", "fields shifted when a property was empty"
    assert result.release == "15"
    assert result.sdk == "35"
    assert result.security_patch == "2026-05-01"


def test_parse_state_probe_tolerates_missing_lines():
    parsed = parse_state_probe("mWakefulness=Asleep")
    assert parsed["wakefulness"] == "Asleep"
    assert parsed["activity"] == ""
    assert parsed["focus"] == ""
    assert parsed["ime_shown"] == "false"
