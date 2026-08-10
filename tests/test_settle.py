import io

from PIL import Image

from android_harness.settle import dhash, hamming, wait_stable


def _gradient_png(seed: int, size: int = 90) -> bytes:
    """A structured image whose dhash actually depends on `seed`.

    Uniform-colour images all hash to 0 -- dhash compares neighbouring pixels --
    so a settle test built from flat fills proves nothing: the frames were never
    different in the first place.
    """
    img = Image.new("L", (size, size))
    for x in range(size):
        for y in range(size):
            img.putpixel((x, y), (x * (seed + 1) + y * seed) % 256)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_uniform_images_all_hash_alike_which_is_why_we_use_gradients():
    """Guards the test methodology itself."""
    flat_black = Image.new("RGB", (90, 90), (0, 0, 0))
    flat_white = Image.new("RGB", (90, 90), (255, 255, 255))
    pngs = []
    for img in (flat_black, flat_white):
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        pngs.append(buf.getvalue())
    assert dhash(pngs[0]) == dhash(pngs[1]) == 0


def test_dhash_is_stable_for_identical_images():
    assert dhash(_gradient_png(3)) == dhash(_gradient_png(3))


def test_dhash_differs_for_visually_different_images():
    assert dhash(_gradient_png(1)) != dhash(_gradient_png(9))


def test_hamming_counts_differing_bits():
    assert hamming(0b1011, 0b1001) == 1
    assert hamming(0, 0) == 0


def test_wait_stable_returns_true_once_frames_stop_changing():
    frames = [
        _gradient_png(1),
        _gradient_png(9),
        _gradient_png(4),
        _gradient_png(4),
        _gradient_png(4),
        _gradient_png(4),
    ]
    calls = {"n": 0}

    def sample():
        i = min(calls["n"], len(frames) - 1)
        calls["n"] += 1
        return frames[i]

    assert wait_stable(sample, debounce_s=0.0, timeout_s=2.0) is True
    assert calls["n"] >= 4, "settled before the frames had actually stopped"


def test_wait_stable_returns_false_when_screen_never_settles():
    """A permanently animating screen is a normal state, reported not raised."""
    toggle = {"n": 0}

    def sample():
        toggle["n"] += 1
        return _gradient_png(1 if toggle["n"] % 2 else 9)

    assert wait_stable(sample, debounce_s=0.0, timeout_s=0.3) is False


def test_wait_stable_actually_reads_its_input():
    """A wait_stable that ignored `sample` would still pass a flat-fill test."""
    seen = {"n": 0}

    def sample():
        seen["n"] += 1
        return _gradient_png(2)

    wait_stable(sample, debounce_s=0.0, timeout_s=0.5)
    assert seen["n"] >= 2
