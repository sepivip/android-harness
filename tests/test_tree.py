import pytest

from android_harness.adb import Adb
from android_harness.config import load_config
from android_harness.tree import (
    distill,
    dump,
    find_text,
    parse,
    render_compact,
    tap_target,
)

# Shaped after a real dump: the label sits on a non-clickable TextView inside a
# clickable container, and only one node has a resource-id.
SAMPLE = """<?xml version='1.0' encoding='UTF-8'?>
<hierarchy rotation="0">
  <node class="android.widget.FrameLayout" text="" content-desc="" resource-id=""
        bounds="[0,0][1080,2400]" clickable="false" scrollable="false">
    <node class="android.view.View" text="" content-desc="" resource-id=""
          bounds="[53,114][1027,309]" clickable="true" scrollable="false">
      <node class="android.widget.TextView" text="Env Vars" content-desc=""
            resource-id="" bounds="[95,171][218,209]" clickable="false"
            scrollable="false"/>
    </node>
    <node class="android.widget.EditText" text="" content-desc="Search"
          resource-id="com.x:id/q" bounds="[0,400][1080,500]" clickable="true"
          scrollable="false"/>
  </node>
</hierarchy>"""


def test_parse_builds_hierarchy_with_parents():
    label = find_text(parse(SAMPLE), "Env Vars")[0]
    assert label.cls.endswith("TextView")
    assert label.parent is not None
    assert label.parent.clickable is True


def test_tap_target_walks_up_to_clickable_ancestor():
    label = find_text(parse(SAMPLE), "Env Vars")[0]
    target = tap_target(label)
    assert target.clickable is True
    assert target.bounds == (53, 114, 1027, 309)
    assert target.center() == (540, 211)


def test_tap_target_returns_self_when_already_clickable():
    search = find_text(parse(SAMPLE), "Search")[0]
    assert tap_target(search) is search


def test_tap_target_returns_node_when_nothing_is_clickable():
    xml = SAMPLE.replace('clickable="true"', 'clickable="false"')
    label = find_text(parse(xml), "Env Vars")[0]
    assert tap_target(label) is label


def test_distill_drops_pure_layout_nodes():
    classes = [n.cls.rsplit(".", 1)[-1] for n in distill(parse(SAMPLE))]
    assert "FrameLayout" not in classes
    assert "TextView" in classes and "View" in classes and "EditText" in classes


def test_find_text_is_case_insensitive_substring_by_default():
    root = parse(SAMPLE)
    assert find_text(root, "env")
    assert not find_text(root, "env", exact=True)
    assert find_text(root, "Env Vars", exact=True)


def test_render_compact_is_far_smaller_than_the_xml():
    out = render_compact(distill(parse(SAMPLE)))
    assert len(out) < len(SAMPLE) / 2
    assert "Env Vars" in out


def test_editable_nodes_are_flagged():
    edit = [n for n in distill(parse(SAMPLE)) if n.editable]
    assert len(edit) == 1
    assert edit[0].resource_id.endswith("q")


# --- untrusted-input hardening -------------------------------------------
# The tree carries text from arbitrary third-party apps, so parse() must not be
# a soft target for entity-expansion attacks.


def test_parse_rejects_doctype_to_block_entity_expansion():
    billion_laughs = (
        "<?xml version='1.0'?>"
        "<!DOCTYPE lolz [<!ENTITY lol 'lol'>"
        "<!ENTITY lol2 '&lol;&lol;&lol;&lol;&lol;'>]>"
        "<hierarchy><node class='X' text='&lol2;' content-desc='' "
        "resource-id='' bounds='[0,0][1,1]' clickable='true' scrollable='false'/>"
        "</hierarchy>"
    )
    with pytest.raises(ValueError, match="DOCTYPE"):
        parse(billion_laughs)


def test_parse_rejects_absurdly_large_input():
    with pytest.raises(ValueError, match="too large"):
        parse("<hierarchy>" + "<!-- pad -->" * 1_000_000 + "</hierarchy>")


@pytest.mark.device
def test_real_dump_distills_by_at_least_5x():
    cfg = load_config()
    xml = dump(Adb(cfg))
    compact = render_compact(distill(parse(xml)))
    ratio = len(xml) / max(len(compact), 1)
    assert ratio >= 5, f"distillation only {ratio:.1f}x; expected >=5x"
