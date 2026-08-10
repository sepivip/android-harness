"""The perception ladder. Cheap by default, deep on demand, always priced.

  Rung 0  state probe   ~100 ms   ~120 tok   always
  Rung 1  pixels        ~350 ms   ~700 tok   default
  Rung 2  set-of-mark   +30 ms    +400 tok   when a precise tap is needed
  Rung 3  tree          ~2200 ms  filtered   ambiguous screen (never sent raw)
  Rung 4  OCR           ~150 ms   +300 tok   tree came back empty
  Rung 5  crop          ~10 ms    +200 tok   "I can't read that"

Every observation returns a Receipt, so the caller always knows what a look
cost. No other Android agent reports this, and without it an agent silently
burns 9k tokens on a raw XML dump it never needed.
"""

from __future__ import annotations

import io
import time
from dataclasses import dataclass, field

from PIL import Image, ImageDraw

from . import ocr as ocr_mod
from . import tree as tree_mod
from .adb import Adb
from .capture import Frame, downscale, grab, is_capture_protected
from .device import state_probe

TREE_EMPTY_THRESHOLD = 3
STATE_PROBE_TOKENS = 120
MARK_COLOR = (255, 40, 40)
CHARS_PER_TOKEN = 4


@dataclass(frozen=True)
class Receipt:
    rung: int
    ms: int
    est_tokens: int
    degraded_from: str | None = None

    def __str__(self) -> str:
        extra = f" degraded_from={self.degraded_from}" if self.degraded_from else ""
        return f"rung={self.rung} ms={self.ms} est_tokens={self.est_tokens}{extra}"


@dataclass
class Observation:
    receipt: Receipt
    state: dict[str, str]
    frame: Frame | None = None
    elements: list = field(default_factory=list)
    compact: str = ""
    capture_protected: bool = False
    ocr_words: list = field(default_factory=list)
    marked_png: bytes | None = None


def estimate_image_tokens(width: int, height: int) -> int:
    """Claude's image cost is approximately (w * h) / 750 tokens."""
    return (width * height) // 750


def set_of_mark(frame: Frame, elements: list) -> bytes:
    """Draw numbered boxes on the frame, in the frame's own pixel space.

    Element bounds are device pixels; the frame is downscaled, so bounds are
    divided by the same scale factor that produced the image.
    """
    img = Image.open(io.BytesIO(frame.png)).convert("RGB")
    draw = ImageDraw.Draw(img)
    for i, node in enumerate(elements):
        x1, y1, x2, y2 = (round(v / frame.scale) for v in node.bounds)
        if x2 <= x1 or y2 <= y1:
            continue
        draw.rectangle([x1, y1, x2, y2], outline=MARK_COLOR, width=2)
        draw.text((x1 + 3, y1 + 2), str(i), fill=MARK_COLOR)
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def crop(frame: Frame, box: tuple[int, int, int, int]) -> bytes:
    """Rung 5: re-read a sub-rect at DEVICE resolution.

    `box` is in the frame's image space (what the model saw). Cropping the
    downscaled frame would hand back the same pixels the model already could not
    read, so we crop the original capture and genuinely recover detail.
    """
    source = frame.source_png or frame.png
    img = Image.open(io.BytesIO(source)).convert("RGB")
    if frame.source_png:
        x1, y1, x2, y2 = box
        box = (
            round(x1 * frame.scale),
            round(y1 * frame.scale),
            round(x2 * frame.scale),
            round(y2 * frame.scale),
        )
    buf = io.BytesIO()
    img.crop(box).save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def observe(adb: Adb, *, rung: int = 1, long_edge: int = 1092) -> Observation:
    started = time.monotonic()
    degraded_from: str | None = None
    tokens = STATE_PROBE_TOKENS

    obs = Observation(receipt=Receipt(0, 0, tokens), state=state_probe(adb))

    if rung <= 0:
        obs.receipt = Receipt(0, _ms(started), tokens)
        return obs

    frame = grab(adb, long_edge=long_edge)
    obs.frame = frame
    obs.capture_protected = is_capture_protected(frame)

    if obs.capture_protected:
        # The screen is FLAG_SECURE. We report the boundary and fall back to the
        # tree; we never try to defeat it, and we never hand the model a black
        # rectangle it would hallucinate a UI over.
        degraded_from = "rung1-capture-protected"
        rung = max(rung, 3)
    else:
        tokens += estimate_image_tokens(frame.width, frame.height)

    if rung >= 2:
        obs.elements = tree_mod.distill(tree_mod.parse(tree_mod.dump(adb)))
        obs.compact = tree_mod.render_compact(obs.elements)
        tokens += len(obs.compact) // CHARS_PER_TOKEN

        if rung >= 2 and not obs.capture_protected:
            obs.marked_png = set_of_mark(frame, obs.elements)

        # OCR runs when explicitly asked for (rung >= 4) OR when the tree came
        # back empty -- canvas, game, Unity, unlabeled WebView. Previously only
        # the second condition existed, so observe(rung=4) silently behaved like
        # rung 3 while the receipt reported 4: the receipt lied.
        tree_is_empty = len(obs.elements) <= TREE_EMPTY_THRESHOLD
        if not obs.capture_protected and (rung >= 4 or tree_is_empty):
            if tree_is_empty:
                degraded_from = degraded_from or "rung3-tree-empty"
            obs.ocr_words = ocr_mod.recognize(frame.png)
            tokens += sum(len(w.text) for w in obs.ocr_words) // CHARS_PER_TOKEN

    obs.receipt = Receipt(
        rung=rung, ms=_ms(started), est_tokens=tokens, degraded_from=degraded_from
    )
    return obs


def _ms(started: float) -> int:
    return round((time.monotonic() - started) * 1000)


__all__ = [
    "Observation",
    "Receipt",
    "crop",
    "downscale",
    "estimate_image_tokens",
    "observe",
    "set_of_mark",
]
