"""PDF -> DOCX conversion of one file, with a report of anything uncertain."""
from __future__ import annotations

import time
from dataclasses import dataclass, field

from .docxout import Writer
from .layout import body_size, page_lines
from .pdfread import read_pdf
from .tex import convert_tex, is_tex_pdf


class ScanError(ValueError):
    """The PDF is only pictures of pages; there is no text to read."""


ENGLISH = {
    "not_word": "this PDF was not made by Microsoft Word/Print to PDF: equations may be wrong, "
                "please compare with the PDF",
    "no_text": "page {page}: no text layer (scanned image?) - this page was not converted",
    "unreadable": "page {page}: {count} symbol(s) unreadable, shown as \ufffd",
    "pictures": "page {page}: {count} picture(s) not copied",
    "latex": "LaTeX PDF (support is new): compare equations, tables and figures with the PDF",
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
        if page.images:
            report.warnings.append(Note("pictures", page=n, count=page.images))

    s = body_size(pages)
    all_lines = [page_lines(p, s) for p in pages]
    flat = [ln for lines in all_lines for ln in lines]
    if not flat:
        raise ScanError(source)

    width, height = pages[0].width, pages[0].height
    left = min(ln.x0 for ln in flat)
    right = max(ln.x1 for ln in flat)
    top = max(18.0, min(lines[0].base - 0.9 * s for lines in all_lines if lines))
    bottom = 24.0  # pages break explicitly; a small margin only gives other renderers slack

    writer = Writer(width, height, s, left, right, top, bottom)
    for n, lines in enumerate(all_lines):
        writer.page(lines, first_page=n == 0)
    writer.save(output)
    report.seconds = time.time() - start
    return report
