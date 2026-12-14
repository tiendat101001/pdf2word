"""Convert one TeX-made PDF."""
from __future__ import annotations

import re

from ..pictures import render
from .blocks import Beside, Figure, analyse, metrics
from .read import read_tex
from .write import Writer


def vocabulary(pages) -> set[str]:
    """Hyphenated words seen whole, to tell real compounds from TeX's line breaks."""
    words: set[str] = set()
    for page in pages:
        text, prev = [], None
        for g in page.glyphs:
            if prev is not None and (abs(g.base - prev.base) > 4 or g.x0 - prev.x1 > 0.2 * g.size):
                text.append(" ")
            text.append(g.text)
            prev = g
        words.update(w.lower() for w in re.findall(r"[A-Za-z]+(?:-[A-Za-z]+)+", "".join(text)))
    return words


def convert_tex(source: str, output: str) -> tuple[int, list[tuple[str, int, int]]]:
    """Returns (pages, warnings as (code, page, count))."""
    pages = read_tex(source)
    warnings = []
    for page in pages:
        if len(page.glyphs) + len(page.foreign) < 20 and not page.boxes:
            warnings.append(("no_text", page.number, 0))
        if page.unresolved:
            warnings.append(("unreadable", page.number, page.unresolved))
    if not any(p.glyphs for p in pages):
        return len(pages), [("scan", 0, 0)]

    m = metrics(pages)
    analysed = [analyse(p, m) for p in pages]
    wanted = [(page.number, b if isinstance(b, Figure) else b.figure)
              for page, (blocks, _) in zip(pages, analysed) for b in blocks if isinstance(b, (Figure, Beside))]
    pictures = render(source, wanted, pad=2)

    writer = Writer(pages[0].width, pages[0].height, m, vocabulary(pages))
    for blocks, _ in analysed:
        writer.page(blocks, pictures)
    if any(numbered for _, numbered in analysed):
        writer.page_numbers()
    writer.save(output)
    return len(pages), warnings
