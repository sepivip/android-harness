import io

from PIL import Image

from android_harness.settle import dhash, hamming, wait_stable


def _png(color) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (90, 90), color).save(buf, format="PNG")
    return buf.getvalue()


def test_dhash_is_stable_for_identical_images():
    assert dhash(_png((10, 20, 30))) == dhash(_png((10, 20, 30)))


def test_hamming_counts_differing_bits():
    assert hamming(0b1011, 0b1001) == 1
    assert hamming(0, 0) == 0


def test_wait_stable_returns_true_once_frames_stop_changing():
    frames = [
        _png((0, 0, 0)),
        _png((255, 255, 255)),
        _png((7, 7, 7)),
        _png((7, 7, 7)),
        _png((7, 7, 7)),
    ]
    calls = {"n": 0}

    def sample():
        i = min(calls["n"], len(frames) - 1)
        calls["n"] += 1
        return frames[i]

    assert wait_stable(sample, debounce_s=0.0, timeout_s=2.0) is True


def test_wait_stable_returns_false_when_screen_never_settles():
    """A permanently animating screen is a normal state, reported not raised."""
    noise = {"n": 0}

    def sample():
        noise["n"] += 1
        img = Image.new("RGB", (90, 90))
        for x in range(90):
            for y in range(90):
                img.putpixel((x, y), ((x * noise["n"]) % 256, y % 256, 0))
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()

    assert wait_stable(sample, debounce_s=0.0, timeout_s=0.3) is False
