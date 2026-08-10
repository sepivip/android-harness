"""Rung 4: Windows-native OCR. Offline, in-box, no model download.

Measured on the reference host: exactly one recognizer language (en-US) is
available. Windows OCR does not cover Georgian. This is acceptable because in
normal Android apps text reaches us as real UTF-8 strings from the
accessibility tree; OCR is only the fallback for canvas/game/unlabeled-WebView
screens where there is no tree to read.

Note on the binding: `dir(OcrEngine)` does NOT list the static members -- they
are resolved through the metaclass -- so feature-detect by calling, never by
inspecting.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass


@dataclass(frozen=True)
class OcrWord:
    text: str
    bounds: tuple[int, int, int, int]


def _imports():
    from winrt.windows.graphics.imaging import BitmapDecoder
    from winrt.windows.media.ocr import OcrEngine
    from winrt.windows.storage.streams import DataWriter, InMemoryRandomAccessStream

    return OcrEngine, BitmapDecoder, DataWriter, InMemoryRandomAccessStream


def available_languages() -> list[str]:
    """Recognizer languages Windows can actually OCR. Empty when unavailable."""
    try:
        OcrEngine, *_ = _imports()
        return [lang.language_tag for lang in OcrEngine.available_recognizer_languages]
    except Exception:  # noqa: BLE001 - absence is a normal, reportable state
        return []


def is_available() -> bool:
    return bool(available_languages())


async def _recognize_async(png: bytes) -> list[OcrWord]:
    OcrEngine, BitmapDecoder, DataWriter, InMemoryRandomAccessStream = _imports()

    stream = InMemoryRandomAccessStream()
    writer = DataWriter(stream)
    writer.write_bytes(png)
    await writer.store_async()
    await writer.flush_async()
    writer.detach_stream()
    stream.seek(0)

    decoder = await BitmapDecoder.create_async(stream)
    bitmap = await decoder.get_software_bitmap_async()

    engine = OcrEngine.try_create_from_user_profile_languages()
    if engine is None:
        return []
    result = await engine.recognize_async(bitmap)

    words: list[OcrWord] = []
    for line in result.lines:
        for word in line.words:
            rect = word.bounding_rect
            words.append(
                OcrWord(
                    text=word.text,
                    bounds=(
                        round(rect.x),
                        round(rect.y),
                        round(rect.x + rect.width),
                        round(rect.y + rect.height),
                    ),
                )
            )
    return words


def recognize(png: bytes) -> list[OcrWord]:
    """Synchronous wrapper. Returns [] when OCR is unavailable."""
    if not is_available():
        return []
    return asyncio.run(_recognize_async(png))
