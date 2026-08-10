"""Screen capture: adb bytes -> validated PNG -> downscaled reasoning frame.

Measured on the reference device: `exec-out screencap -p` is ~350 ms for a
154 KB PNG at 1080x2400. Raw `screencap` is ~1030 ms for 10.3 MB -- three times
slower on USB 2.0 -- so PNG is the only path here.
"""

from __future__ import annotations

import collections
import io
from dataclasses import dataclass

from PIL import Image

from .adb import Adb
from .errors import AdbError

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

# A capture-protected screen is a SOLID fill (almost always black), not merely a
# sparse one. An earlier version used "entropy < 1.0 bit" alone, which flagged an
# ordinary light-theme login page (28 unique colours, 0.35 bits) as protected and
# came within 3% of flagging the Settings list. False positives are expensive:
# they withhold the screenshot from the model and from the replay, and force a
# 2.2s tree dump. So both conditions must hold, and both are deliberately tight.
UNIQUE_COLOR_FLOOR = 4
MODAL_COVERAGE_FLOOR = 0.99
#: Fractions of the frame treated as system chrome and excluded from the
#: judgement: the status bar and the navigation bar / gesture pill.
CHROME_TOP_FRACTION = 0.06
CHROME_BOTTOM_FRACTION = 0.08


@dataclass(frozen=True)
class Frame:
    png: bytes
    width: int
    height: int
    device_width: int
    device_height: int
    scale: float
    #: The original device-resolution PNG, kept so rung 5 (crop & zoom) can
    #: actually recover detail instead of re-cropping the downscaled image.
    source_png: bytes = b""

    def to_device(self, x: float, y: float) -> tuple[int, int]:
        """Map a coordinate in THIS frame's pixel space to device pixels.

        The model only ever sees the downscaled frame, so it answers in the
        frame's space. Converting here -- once, next to the scale factor that
        produced the image -- is what keeps rotation and resize bugs out.
        """
        return (round(x * self.scale), round(y * self.scale))


def validate_png(data: bytes) -> None:
    if data[:8] == PNG_SIGNATURE:
        return
    hint = ""
    if data[:4] == b"\x89PNG" and b"\r\r\n" in data[:16]:
        hint = (
            " Bytes 5-6 are 0d 0d: a pty inserted a carriage return. "
            "Use exec-out, never shell, for binary output."
        )
    raise AdbError(f"screencap did not return a PNG (got {data[:8]!r}).{hint}")


def downscale(png: bytes, long_edge: int = 1092) -> Frame:
    img = Image.open(io.BytesIO(png))
    device_width, device_height = img.size
    scale = max(device_width, device_height) / long_edge
    if scale < 1.0:
        scale = 1.0
    resized = img.resize(
        (max(1, round(device_width / scale)), max(1, round(device_height / scale))),
        Image.LANCZOS,
    )
    buf = io.BytesIO()
    resized.convert("RGB").save(buf, format="PNG", optimize=True)
    return Frame(
        png=buf.getvalue(),
        width=resized.width,
        height=resized.height,
        device_width=device_width,
        device_height=device_height,
        scale=scale,
        source_png=png,
    )


def grab(adb: Adb, long_edge: int = 1092) -> Frame:
    data = adb.exec_out("screencap", "-p")
    validate_png(data)
    return downscale(data, long_edge=long_edge)


def capture_stats(frame: Frame) -> tuple[int, float]:
    """(unique colours, modal-colour coverage) over the frame's CONTENT region.

    System chrome is excluded. A capture-protected screen still renders its
    status bar and navigation bar normally, and when those are filled/tinted
    rather than sparse icons they contribute enough non-modal pixels to push a
    genuinely blank screen below any useful threshold. Judging the app's own
    area is both more sensitive to real protection and less prone to flagging
    ordinary screens.
    """
    img = Image.open(io.BytesIO(frame.png)).convert("RGB")
    top = int(img.height * CHROME_TOP_FRACTION)
    bottom = int(img.height * (1 - CHROME_BOTTOM_FRACTION))
    content = img.crop((0, top, img.width, max(bottom, top + 1)))
    raw = content.resize((64, 64), Image.NEAREST).tobytes()  # RGB triples
    pixels = [raw[i : i + 3] for i in range(0, len(raw), 3)]
    counts = collections.Counter(pixels)
    modal_coverage = counts.most_common(1)[0][1] / len(pixels)
    return len(counts), modal_coverage


def is_capture_protected(frame: Frame) -> bool:
    """FLAG_SECURE screens return a structurally valid, solid-filled PNG.

    We detect and report this so the model is never shown a blank rectangle it
    would happily hallucinate a UI over. We never attempt to bypass it.

    Both conditions must hold — a screen that is merely sparse (a light-theme
    login page is ~28 colours and mostly white) is NOT protected, and treating
    it as such withholds exactly the screenshot the model needs.
    """
    unique, modal_coverage = capture_stats(frame)
    return unique <= UNIQUE_COLOR_FLOOR and modal_coverage >= MODAL_COVERAGE_FLOOR
