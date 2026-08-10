"""'The screen stopped changing' -- the replacement for sleep().

Acting on a mid-animation frame is the single largest source of phantom
failures, and a fixed sleep is both slower (it always pays worst-case) and less
reliable (it sometimes doesn't) than watching the pixels settle.
"""

from __future__ import annotations

import io
import time
from typing import Callable

from PIL import Image

STABLE_SAMPLES_REQUIRED = 2


def dhash(png: bytes, size: int = 8) -> int:
    """64-bit perceptual difference hash: robust to noise, sensitive to layout."""
    img = Image.open(io.BytesIO(png)).convert("L").resize((size + 1, size), Image.LANCZOS)
    bits = 0
    for y in range(size):
        for x in range(size):
            bits = (bits << 1) | int(img.getpixel((x, y)) > img.getpixel((x + 1, y)))
    return bits


def hamming(a: int, b: int) -> int:
    return (a ^ b).bit_count()


def wait_stable(
    sample: Callable[[], bytes],
    *,
    debounce_s: float = 0.15,
    timeout_s: float = 3.0,
    threshold: int = 3,
) -> bool:
    """Poll until consecutive frames are perceptually identical.

    Returns True when settled, False if timeout_s elapsed while still moving.
    A False is informative, not fatal: a permanently animating screen (video,
    spinner) is a normal state the caller may choose to act on anyway.
    """
    deadline = time.monotonic() + timeout_s
    previous = dhash(sample())
    stable = 0
    while time.monotonic() < deadline:
        if debounce_s:
            time.sleep(debounce_s)
        current = dhash(sample())
        if hamming(current, previous) <= threshold:
            stable += 1
            if stable >= STABLE_SAMPLES_REQUIRED:
                return True
        else:
            stable = 0
        previous = current
    return False
