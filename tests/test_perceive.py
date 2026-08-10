import io

import pytest
from PIL import Image, ImageDraw

from android_harness.adb import Adb
from android_harness.capture import downscale
from android_harness.config import load_config
from android_harness.perceive import (
    Receipt,
    crop,
    estimate_image_tokens,
    observe,
    set_of_mark,
)
from android_harness.tree import distill, parse

XML = """<?xml version='1.0' encoding='UTF-8'?>
<hierarchy rotation="0">
  <node class="android.view.View" text="" content-desc="" resource-id=""
        bounds="[0,0][200,100]" clickable="true" scrollable="false">
    <node class="android.widget.TextView" text="Go" content-desc="" resource-id=""
          bounds="[10,10][90,50]" clickable="false" scrollable="false"/>
  </node>
</hierarchy>"""


def _png(w, h) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (200, 200, 200)).save(buf, format="PNG")
    return buf.getvalue()


def test_estimate_image_tokens_uses_the_published_formula():
    assert estimate_image_tokens(491, 1092) == (491 * 1092) // 750


def test_receipt_records_rung_and_cost():
    receipt = Receipt(rung=1, ms=350, est_tokens=715, degraded_from=None)
    assert receipt.rung == 1 and receipt.est_tokens == 715
    assert "rung=1" in str(receipt) and "est_tokens=715" in str(receipt)


def test_receipt_str_surfaces_degradation():
    assert "degraded_from=rung1-capture-protected" in str(
        Receipt(3, 100, 200, "rung1-capture-protected")
    )


def test_set_of_mark_returns_a_valid_png_of_same_size():
    frame = downscale(_png(200, 100), long_edge=200)
    marked = set_of_mark(frame, distill(parse(XML)))
    assert Image.open(io.BytesIO(marked)).size == (frame.width, frame.height)
    assert marked[:8] == b"\x89PNG\r\n\x1a\n"


def _marked_pixels(marked: bytes) -> set[tuple[int, int]]:
    """Coordinates where the mark colour was drawn."""
    img = Image.open(io.BytesIO(marked)).convert("RGB")
    return {
        (x, y)
        for x in range(img.width)
        for y in range(img.height)
        if img.getpixel((x, y))[0] > 180 and img.getpixel((x, y))[1] < 120
    }


def test_set_of_mark_scales_bounds_into_frame_space():
    """Device-pixel bounds must be divided by the frame's scale, not drawn raw.

    Asserts WHERE the box lands, not merely the image size: the size is fixed by
    the frame regardless of the maths, so a size assertion cannot catch this.
    The node is [0,0][200,100] in device pixels on a scale-2.0 frame, so its box
    must land inside the top-left 100x50 region.
    """
    frame = downscale(_png(400, 200), long_edge=200)  # scale == 2.0
    assert frame.scale == pytest.approx(2.0)
    drawn = _marked_pixels(set_of_mark(frame, distill(parse(XML))))
    assert drawn, "nothing was drawn"
    assert max(x for x, _ in drawn) <= 100 + 1, "box drawn at unscaled coordinates"
    assert max(y for _, y in drawn) <= 50 + 1, "box drawn at unscaled coordinates"


def test_crop_returns_the_requested_subrect():
    frame = downscale(_png(200, 100), long_edge=200)
    out = crop(frame, (0, 0, 50, 25))
    assert Image.open(io.BytesIO(out)).size == (50, 25)


def _checkerboard_png(w, h, cell=1) -> bytes:
    """Fine detail that downscaling destroys — the whole point of rung 5."""
    img = Image.new("RGB", (w, h))
    for x in range(w):
        for y in range(h):
            on = ((x // cell) + (y // cell)) % 2 == 0
            img.putpixel((x, y), (255, 255, 255) if on else (0, 0, 0))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_crop_recovers_device_resolution_detail():
    """Rung 5 must crop the ORIGINAL capture, not the downscaled frame.

    Asserts pixel CONTENT, not size: the output size is fixed by the box scaling
    regardless of which image is cropped, so a size assertion passes even when
    the wrong image is used. A 1px checkerboard survives at device resolution
    (2 colours) and is smeared into many by downscaling.
    """
    frame = downscale(_checkerboard_png(400, 400), long_edge=200)  # scale 2.0
    assert frame.source_png, "original capture was discarded"

    out = crop(frame, (0, 0, 50, 50))  # frame-space box -> 100x100 device px
    img = Image.open(io.BytesIO(out)).convert("RGB")
    assert img.size == (100, 100)
    colours = {img.getpixel((x, y)) for x in range(img.width) for y in range(img.height)}
    assert colours == {(0, 0, 0), (255, 255, 255)}, (
        f"expected crisp device pixels, got {len(colours)} colours — "
        "this cropped the downscaled frame, not the original capture"
    )


def _screen_png(w=200, h=400) -> bytes:
    """A non-uniform frame: a solid fill would be judged capture-protected,
    which correctly suppresses OCR and would mask what these tests assert."""
    img = Image.new("RGB", (w, h), (250, 250, 250))
    draw = ImageDraw.Draw(img)
    for i in range(6):
        y = 30 + i * 55
        draw.rectangle([12, y, w - 12, y + 40], fill=(40, 90, 190))
        draw.text((22, y + 12), f"row {i}", fill=(255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


class FakeAdb:
    """Enough of Adb to drive observe() without a device."""

    def __init__(self, png: bytes, xml: str):
        self.png, self.xml = png, xml

    def shell(self, *args, **kw):
        return "mWakefulness=Awake\nmInputShown=false"

    def exec_out(self, *args, **kw):
        if args and args[0] == "screencap":
            return self.png
        return self.xml.encode("utf-8")


POPULATED_XML = (
    "<?xml version='1.0' encoding='UTF-8'?><hierarchy rotation='0'>"
    + "".join(
        f"<node class='android.widget.TextView' text='row {i}' content-desc='' "
        f"resource-id='' bounds='[0,{i * 40}][200,{i * 40 + 30}]' "
        "clickable='true' scrollable='false'/>"
        for i in range(8)
    )
    + "</hierarchy>"
)


def test_rung4_runs_ocr_even_when_the_tree_is_populated(monkeypatch):
    """observe(rung=4) used to behave exactly like rung 3 while the receipt
    reported 4 — the receipt lied, which undermines the whole ladder.

    Uses a POPULATED tree so the empty-tree fallback cannot be what triggers OCR.
    """
    calls = []
    monkeypatch.setattr(
        "android_harness.perceive.ocr_mod.recognize",
        lambda png: calls.append(len(png)) or [],
    )
    adb = FakeAdb(_screen_png(), POPULATED_XML)

    obs2 = observe(adb, rung=2, long_edge=200)
    assert len(obs2.elements) > 3, "fixture tree must not be empty"
    assert calls == [], "rung 2 must not pay for OCR"

    observe(adb, rung=4, long_edge=200)
    assert calls, "rung 4 did not run OCR despite reporting rung 4"


def test_rung3_runs_ocr_when_the_tree_is_empty(monkeypatch):
    calls = []
    monkeypatch.setattr(
        "android_harness.perceive.ocr_mod.recognize",
        lambda png: calls.append(len(png)) or [],
    )
    empty_tree = "<?xml version='1.0' encoding='UTF-8'?><hierarchy></hierarchy>"
    obs = observe(FakeAdb(_screen_png(), empty_tree), rung=3, long_edge=200)
    assert calls, "an empty tree must fall back to OCR"
    assert obs.receipt.degraded_from == "rung3-tree-empty"


@pytest.mark.device
def test_default_observation_stays_under_the_token_ceiling():
    cfg = load_config()
    obs = observe(Adb(cfg), rung=1, long_edge=cfg.long_edge)
    assert obs.receipt.rung == 1
    assert obs.receipt.ms > 0
    assert 0 < obs.receipt.est_tokens < 1500, obs.receipt
    assert obs.state["wakefulness"], "state probe returned nothing"


@pytest.mark.device
def test_rung2_produces_marked_frame_and_elements():
    cfg = load_config()
    obs = observe(Adb(cfg), rung=2, long_edge=cfg.long_edge)
    assert obs.elements, "no elements distilled from a real screen"
    assert obs.compact
    if not obs.capture_protected:
        assert obs.marked_png and obs.marked_png[:8] == b"\x89PNG\r\n\x1a\n"
