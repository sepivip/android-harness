"""Screen capture: adb bytes -> validated PNG -> downscaled reasoning frame.

Measured on the reference device: `exec-out screencap -p` is ~350 ms for a
154 KB PNG at 1080x2400. Raw `screencap` is ~1030 ms for 10.3 MB -- three times
slower on USB 2.0 -- so PNG is the only path here.
"""

from __future__ import annotations

import collections
import io
import math
from dataclasses import dataclass

from PIL import Image

from .adb import Adb
from .errors import AdbError

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
UNIQUE_COLOR_FLOOR = 16
ENTROPY_FLOOR_BITS = 1.0


@dataclass(frozen=True)
class Frame:
    png: bytes
    width: int
    height: int
    device_width: int
    device_height: int
    scale: float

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
    )


def grab(adb: Adb, long_edge: int = 1092) -> Frame:
    data = adb.exec_out("screencap", "-p")
    validate_png(data)
    return downscale(data, long_edge=long_edge)


def is_capture_protected(frame: Frame) -> bool:
    """FLAG_SECURE screens return a structurally valid, uniformly black PNG.

    We detect and report this so the model is never shown a black rectangle it
    would happily hallucinate a UI over. We never attempt to bypass it.
    """
    img = Image.open(io.BytesIO(frame.png)).convert("RGB")
    raw = img.resize((64, 64), Image.NEAREST).tobytes()  # RGB triples, no copy
    if len({raw[i : i + 3] for i in range(0, len(raw), 3)}) < UNIQUE_COLOR_FLOOR:
        return True
    counts = collections.Counter(raw[0::3])  # red channel is enough
    total = sum(counts.values())
    entropy = -sum((n / total) * math.log2(n / total) for n in counts.values())
    return entropy < ENTROPY_FLOOR_BITS
