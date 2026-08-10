import io

import pytest
from PIL import Image

from android_harness.capture import downscale, is_capture_protected, validate_png
from android_harness.errors import AdbError


def _png(w, h, color=(30, 90, 200)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), color).save(buf, format="PNG")
    return buf.getvalue()


def _noise_png(w, h) -> bytes:
    img = Image.new("RGB", (w, h))
    for x in range(w):
        for y in range(h):
            img.putpixel((x, y), (x % 256, y % 256, (x * y) % 256))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_validate_png_accepts_clean_signature():
    validate_png(_png(4, 4))


def test_validate_png_names_the_pty_cause():
    corrupted = b"\x89PNG\r\r\n\x1a" + _png(4, 4)[8:]
    with pytest.raises(AdbError, match="exec-out"):
        validate_png(corrupted)


def test_validate_png_rejects_non_png():
    with pytest.raises(AdbError, match="did not return a PNG"):
        validate_png(b"error: device offline\n")


def test_downscale_preserves_aspect_and_reports_scale():
    frame = downscale(_png(1080, 2400), long_edge=1200)
    assert frame.height == 1200
    assert frame.width == 540
    assert frame.device_width == 1080 and frame.device_height == 2400
    assert frame.scale == pytest.approx(2.0)


def test_downscale_never_upscales_small_images():
    frame = downscale(_png(100, 200), long_edge=1200)
    assert (frame.width, frame.height) == (100, 200)
    assert frame.scale == 1.0


def test_to_device_maps_image_space_back_to_pixels():
    frame = downscale(_png(1080, 2400), long_edge=1200)
    assert frame.to_device(270, 600) == (540, 1200)


def test_capture_protected_detects_uniform_black():
    assert is_capture_protected(downscale(_png(200, 400, (0, 0, 0)))) is True


def test_capture_protected_false_for_normal_screen():
    assert is_capture_protected(downscale(_noise_png(200, 400))) is False
