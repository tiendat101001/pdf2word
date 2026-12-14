"""PDF -> DOCX conversion of one file, with a report of anything uncertain."""
from __future__ import annotations

import time
from collections import Counter
from dataclasses import dataclass, field

from .docxout import TEXT_FONT, Writer
from .layout import body_size, page_lines
from .pdfread import Page, read_pdf
from .pictures import Picture, render
from .tex import convert_tex, is_tex_pdf


class ScanError(ValueError):
    """The PDF is only pictures of pages; there is no text to read."""


ENGLISH = {
    "not_word": "this PDF was not made by Microsoft Word/Print to PDF: equations may be wrong, "
                "please compare with the PDF",
    "no_text": "page {page}: no text layer (scanned image?) - this page was not converted",
    "unreadable": "page {page}: {count} symbol(s) unreadable, shown as \ufffd",
    "pictures": "page {page}: {count} picture(s) not copied",
    "scan": "FAILED: the PDF has no text layer (it is a scan); this converter cannot read it yet",
    "failed": "FAILED: {detail}",
}


@dataclass(frozen=True)
class Note:
    """Something the user should check; `code` lets each interface word it itself."""

    code: str
    page: int = 0
    count: int = 0
    detail: str = ""

    def __str__(self) -> str:
        return ENGLISH[self.code].format(page=self.page, count=self.count, detail=self.detail)


@dataclass
class Report:
    source: str
    output: str
    pages: int = 0
    seconds: float = 0.0
    warnings: list[Note] = field(default_factory=list)

    @property
    def failed(self) -> bool:
        return any(w.code in ("scan", "failed") for w in self.warnings)

    def __str__(self) -> str:
        head = f"{self.source} -> {self.output}  ({self.pages} pages, {self.seconds:.1f}s)"
        return "\n".join([head, *(f"  ! {w}" for w in self.warnings)])


def copyable(p: Picture, page: Page, lines: list, s: float) -> bool:
    """A figure of its own: not a background, a watermark or an icon inside a line.

    A picture is cut from the rendered page, so text lying over it would appear twice.
    """
    if (p.x1 - p.x0) * (p.bottom - p.top) > 0.85 * page.width * page.height:
        return False
    if any(g.text.strip() and p.x0 < (g.x0 + g.x1) / 2 < p.x1 and p.top < g.base - 0.3 * g.size < p.bottom
           for g in page.glyphs):
        return False
    return p.bottom - p.top >= 1.5 * s or not any(p.top - 2 < ln.base < p.bottom + 2 for ln in lines)


def body_font(pages: list[Page]) -> str:
    families = Counter(g.family for p in pages for g in p.glyphs if not g.math and g.family)
    return families.most_common(1)[0][0] if families else TEXT_FONT


def convert(source: str, output: str) -> Report:
    start = time.time()
    report = Report(source, output)
    if is_tex_pdf(source):
        report.pages, notes = convert_tex(source, output)
        if any(code == "scan" for code, _, _ in notes):
            raise ScanError(source)
        report.warnings += [Note(code, page=page, count=count) for code, page, count in notes]
        report.seconds = time.time() - start
        return report
    pages = read_pdf(source)
    report.pages = len(pages)

    if pages and "microsoft" not in pages[0].producer.lower():
        report.warnings.append(Note("not_word"))
    for n, page in enumerate(pages, 1):
        if len(page.glyphs) < 20:
            report.warnings.append(Note("no_text", page=n))
        if page.unresolved:
            report.warnings.append(Note("unreadable", page=n, count=page.unresolved))
    s = body_size(pages)
    all_lines = [page_lines(p, s) for p in pages]
    flat = [ln for lines in all_lines for ln in lines]
    if not flat:
        raise ScanError(source)

    pictures = [[p for p in page.pictures if copyable(p, page, lines, s)] for page, lines in zip(pages, all_lines)]
    for n, (page, kept) in enumerate(zip(pages, pictures), 1):
        if len(kept) < len(page.pictures):
            report.warnings.append(Note("pictures", page=n, count=len(page.pictures) - len(kept)))
    images = render(source, [(n, p) for n, kept in enumerate(pictures, 1) for p in kept])
    for kept in pictures:
        for p in kept:
            p.png = images[id(p)]

    width, height = pages[0].width, pages[0].height
    left = min(ln.x0 for ln in flat)
    right = max(ln.x1 for ln in flat)
    tops = [lines[0].base - 0.9 * s for lines in all_lines if lines]
    top = max(18.0, min(tops + [p.top for kept in pictures for p in kept]))
    bottom = 24.0  # pages break explicitly; a small margin only gives other renderers slack

    writer = Writer(width, height, s, left, right, top, bottom, body_font(pages))
    for n, lines in enumerate(all_lines):
        writer.page(lines, first_page=n == 0, pictures=pictures[n])
    writer.save(output)
    report.seconds = time.time() - start
    return report
