import io

import pytest
from PIL import Image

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


def test_crop_recovers_device_resolution_detail():
    """Rung 5 must crop the ORIGINAL capture, not the downscaled frame.

    Cropping the frame would return the same blurry pixels the model already
    could not read — the rung would cost tokens and add nothing.
    """
    frame = downscale(_png(1080, 2400), long_edge=1200)  # scale 2.0
    assert frame.source_png, "original capture was discarded"
    out = crop(frame, (0, 0, 100, 100))  # frame-space box
    # 100x100 in frame space is 200x200 of real device pixels.
    assert Image.open(io.BytesIO(out)).size == (200, 200)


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
