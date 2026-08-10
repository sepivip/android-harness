from android_harness.device import Geometry, geometry, parse_state_probe, state_probe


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


def test_parse_state_probe_tolerates_missing_lines():
    parsed = parse_state_probe("mWakefulness=Asleep")
    assert parsed["wakefulness"] == "Asleep"
    assert parsed["activity"] == ""
    assert parsed["focus"] == ""
    assert parsed["ime_shown"] == "false"
