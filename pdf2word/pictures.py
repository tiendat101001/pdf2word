"""Cut areas of PDF pages out as PNG, exactly as a reader would see them."""
from __future__ import annotations

import io
from dataclasses import dataclass

import pypdfium2 as pdfium

SCALE = 220 / 72   # pictures at 220 dpi


@dataclass
class Picture:
    x0: float
    top: float           # measured from the top of the page
    x1: float
    bottom: float
    png: bytes = b""


def render(path: str, wanted: list[tuple[int, object]], pad: float = 0) -> dict[int, bytes]:
    """PNG crops keyed by id(area); `wanted` holds (page number, area) in page order.

    Cropping the rendered page keeps Word's own picture cropping and transparency.
    """
    out: dict[int, bytes] = {}
    if not wanted:
        return out
    document = pdfium.PdfDocument(path)
    try:
        current, image = None, None
        for number, area in wanted:
            if number != current:
                current, image = number, document[number - 1].render(scale=SCALE).to_pil().convert("RGB")
            box = (area.x0 - pad, area.top - pad, area.x1 + pad, area.bottom + pad)
            buffer = io.BytesIO()
            image.crop(tuple(round(v * SCALE) for v in box)).save(buffer, "PNG", optimize=True)
            out[id(area)] = buffer.getvalue()
    finally:
        document.close()
    return out
