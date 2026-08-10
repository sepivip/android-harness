import io

import pytest
from PIL import Image, ImageDraw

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


def _login_page_png(w=1080, h=2400) -> bytes:
    """A realistic sparse light-theme screen: white bg, 2 fields, 1 button.

    This is the case that matters. An entropy-only detector flagged this as
    FLAG_SECURE, which withholds the screenshot from the model and the replay
    and forces a 2.2s tree dump — on exactly the screen where pixels matter most.
    """
    img = Image.new("RGB", (w, h), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    draw.rectangle([w // 8, h // 3, w * 7 // 8, h // 3 + 120], outline=(200, 200, 200), width=3)
    draw.rectangle([w // 8, h // 3 + 200, w * 7 // 8, h // 3 + 320], outline=(200, 200, 200), width=3)
    draw.rectangle([w // 8, h // 3 + 420, w * 7 // 8, h // 3 + 540], fill=(60, 120, 220))
    draw.text((w // 6, h // 3 + 40), "Email", fill=(120, 120, 120))
    draw.text((w // 6, h // 3 + 240), "Password", fill=(120, 120, 120))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _settings_list_png(w=1080, h=2400, rows=17) -> bytes:
    """A dark list screen with many rows — the other realistic negative case."""
    img = Image.new("RGB", (w, h), (18, 18, 20))
    draw = ImageDraw.Draw(img)
    for i in range(rows):
        y = 100 + i * 130
        draw.rectangle([40, y, w - 40, y + 100], fill=(30, 30, 34))
        draw.text((90, y + 30), f"Setting row {i}", fill=(220, 220, 220))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_capture_protected_detects_uniform_black():
    assert is_capture_protected(downscale(_png(200, 400, (0, 0, 0)))) is True


def test_capture_protected_detects_solid_non_black_fill():
    assert is_capture_protected(downscale(_png(200, 400, (17, 17, 17)))) is True


def test_capture_protected_false_for_realistic_login_page():
    """The regression that matters: a sparse light UI is NOT capture-protected."""
    assert is_capture_protected(downscale(_login_page_png())) is False


def test_capture_protected_false_for_settings_list():
    assert is_capture_protected(downscale(_settings_list_png())) is False


def test_capture_protected_false_for_normal_screen():
    assert is_capture_protected(downscale(_noise_png(200, 400))) is False
