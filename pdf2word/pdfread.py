"""Read glyphs and rules (fraction bars, radical overlines, underlines) from a PDF.

Word-to-PDF exporters keep the original glyph IDs and embed the fonts with their
OpenType GSUB/MATH tables, so even glyphs that have no Unicode mapping (script
size digits, stretched braces and radicals) can be resolved exactly.
"""
from __future__ import annotations

import io
import math
import os
from dataclasses import dataclass, field

from fontTools.ttLib import TTCollection, TTFont
from pdfminer.converter import PDFLayoutAnalyzer
from pdfminer.layout import LTChar, LTCurve, LTFigure
from pdfminer.pdfdocument import PDFDocument
from pdfminer.pdfinterp import PDFPageInterpreter, PDFResourceManager
from pdfminer.pdfpage import PDFPage
from pdfminer.pdfparser import PDFParser
from pdfminer.pdftypes import resolve1

from .pictures import Picture

SYSTEM_MATH_FONT = os.path.join(os.environ.get("WINDIR", "C:/Windows"), "Fonts", "cambria.ttc")


@dataclass
class Glyph:
    text: str
    x0: float
    x1: float
    base: float          # baseline, measured from the top of the page
    size: float
    top: float           # real ink extent from the font outline
    bottom: float
    math: bool = False
    bold: bool = False
    italic: bool = False
    family: str = ""     # font family, e.g. "Arial"


@dataclass
class Rule:
    x0: float
    x1: float
    y: float


@dataclass
class Page:
    width: float
    height: float
    glyphs: list[Glyph] = field(default_factory=list)
    rules: list[Rule] = field(default_factory=list)
    unresolved: int = 0
    pictures: list[Picture] = field(default_factory=list)
    producer: str = ""   # PDF "Producer"/"Creator" metadata


class FontInfo:
    """Style flags, outline bounds and glyph-ID -> Unicode recovery for one font."""

    def __init__(self, pdffont):
        self.math = self.bold = self.italic = False
        self.family = ""
        self.ttf: TTFont | None = None
        self._maps: list[tuple[TTFont, dict, dict]] | None = None
        self._bounds: dict[int, tuple[float, float]] = {}
        stream = (getattr(pdffont, "descriptor", None) or {}).get("FontFile2")
        name = str(getattr(pdffont, "fontname", ""))
        if stream is not None:
            try:
                self.ttf = TTFont(io.BytesIO(resolve1(stream).get_data()), lazy=True)
                name = (self.ttf["name"].getDebugName(4) if "name" in self.ttf else None) or name
                if "name" in self.ttf:
                    self.family = self.ttf["name"].getDebugName(1) or ""
                if "head" in self.ttf:
                    self.bold = bool(self.ttf["head"].macStyle & 1)
                    self.italic = bool(self.ttf["head"].macStyle & 2)
            except Exception:  # damaged or unusual subset: fall back to names
                self.ttf = None
        low = name.lower()
        self.bold = self.bold or "bold" in low
        self.italic = self.italic or "italic" in low or "oblique" in low
        self.math = "math" in low

    def _build_maps(self):
        fonts = [self.ttf] if self.ttf is not None else []
        if self.math and os.path.exists(SYSTEM_MATH_FONT):
            fonts.append(TTCollection(SYSTEM_MATH_FONT, lazy=True).fonts[1])
        self._maps = []
        for f in fonts:
            try:
                self._maps.append((f, *_reverse_maps(f)))
            except Exception:
                continue

    def resolve(self, gid: int) -> str | None:
        """Unicode character that glyph `gid` is (a variant of)."""
        if self._maps is None:
            self._build_maps()
        for font, direct, parent in self._maps:
            order = font.getGlyphOrder()
            if gid >= len(order):
                continue
            name, depth = order[gid], 0
            while name not in direct and name in parent and depth < 5:
                name, depth = parent[name], depth + 1
            if name in direct:
                return direct[name]
        return None

    def bounds(self, gid: int) -> tuple[float, float] | None:
        """(yMin, yMax) of the glyph outline in em units."""
        if gid in self._bounds:
            return self._bounds[gid]
        try:
            glyf = self.ttf["glyf"]
            g = glyf[self.ttf.getGlyphOrder()[gid]]
            upem = self.ttf["head"].unitsPerEm
            if not hasattr(g, "yMax"):
                return None
            self._bounds[gid] = (g.yMin / upem, g.yMax / upem)
            return self._bounds[gid]
        except Exception:
            return None


def _reverse_maps(font: TTFont) -> tuple[dict, dict]:
    """glyph -> character (cmap) and variant glyph -> base glyph (GSUB, MATH)."""
    direct: dict[str, str] = {}
    for code, name in (font.getBestCmap() or {}).items():
        direct.setdefault(name, chr(code))
    parent: dict[str, str] = {}
    if "GSUB" in font and font["GSUB"].table.LookupList:
        for lookup in font["GSUB"].table.LookupList.Lookup:
            for sub in lookup.SubTable:
                kind = lookup.LookupType
                if kind == 7:
                    sub, kind = sub.ExtSubTable, sub.ExtensionLookupType
                if kind == 1:
                    for src, dst in sub.mapping.items():
                        parent.setdefault(dst, src)
                elif kind == 3:
                    for src, dsts in sub.alternates.items():
                        for dst in dsts:
                            parent.setdefault(dst, src)
    if "MATH" in font:
        var = font["MATH"].table.MathVariants
        for cov, cons in ((var.VertGlyphCoverage, var.VertGlyphConstruction),
                          (var.HorizGlyphCoverage, var.HorizGlyphConstruction)):
            if not cov:
                continue
            for base, item in zip(cov.glyphs, cons):
                for rec in item.MathGlyphVariantRecord:
                    if rec.VariantGlyph != base:
                        parent.setdefault(rec.VariantGlyph, base)
                if item.GlyphAssembly:
                    for part in item.GlyphAssembly.PartRecords:
                        parent.setdefault(part.glyph, base)
    return direct, parent


class _Collector(PDFLayoutAnalyzer):
    """pdfminer device that remembers the glyph ID and font of every character."""

    def render_char(self, matrix, font, fontsize, scaling, rise, cid, ncs, graphicstate):
        adv = super().render_char(matrix, font, fontsize, scaling, rise, cid, ncs, graphicstate)
        item = self.cur_item._objs[-1]
        item.cid, item.pdffont = cid, font
        item.em = fontsize * math.hypot(matrix[2], matrix[3])
        return adv

    def receive_layout(self, ltpage):
        self.result = ltpage


def read_pdf(path: str) -> list[Page]:
    with open(path, "rb") as fh:
        doc = PDFDocument(PDFParser(fh))
        rm = PDFResourceManager()
        device = _Collector(rm)
        interp = PDFPageInterpreter(rm, device)
        fonts: dict[int, FontInfo] = {}
        producer = " ".join(_meta(info.get(k)) for info in doc.info for k in ("Producer", "Creator"))
        pages = []
        for pdfpage in PDFPage.create_pages(doc):
            interp.process_page(pdfpage)
            pages.append(_convert(device.result, fonts))
            pages[-1].producer = producer
        return pages


def _meta(value) -> str:
    value = resolve1(value)
    if isinstance(value, bytes):
        return value.decode("utf-16" if value[:2] in (b"\xfe\xff", b"\xff\xfe") else "latin-1", "replace")
    return str(value or "")


def _convert(layout, fonts: dict[int, FontInfo]) -> Page:
    page = Page(width=layout.width, height=layout.height)
    seen = set()

    def walk(objs):
        for obj in objs:
            if isinstance(obj, LTChar):
                add_char(obj)
            elif isinstance(obj, LTCurve):  # LTRect and LTLine are subclasses
                if obj.height < 2 and obj.width > 2:
                    page.rules.append(Rule(obj.x0, obj.x1, page.height - obj.y1))
            elif isinstance(obj, LTFigure):
                walk(obj)
            elif type(obj).__name__ == "LTImage":
                box = Picture(max(0, obj.x0), max(0, page.height - obj.y1),
                              min(page.width, obj.x1), min(page.height, page.height - obj.y0))
                if box.x1 - box.x0 > 4 and box.bottom - box.top > 4:
                    page.pictures.append(box)

    def add_char(c):
        info = fonts.get(id(c.pdffont))
        if info is None:
            info = fonts[id(c.pdffont)] = FontInfo(c.pdffont)
        text = c.get_text()
        if text.startswith("(cid:") or (len(text) == 1 and ord(text) < 32):
            text = info.resolve(c.cid)
            if text is None:
                page.unresolved += 1
                text = "\ufffd"
        if not text.strip():
            return
        base = page.height - c.matrix[5]
        key = (round(c.matrix[4], 1), round(base, 1), c.cid)
        if key in seen:  # same glyph painted twice (fake bold, clipping)
            return
        seen.add(key)
        size = c.em
        ink = info.bounds(c.cid)
        top, bottom = (base - ink[1] * size, base - ink[0] * size) if ink else (base - 0.7 * size, base + 0.2 * size)
        page.glyphs.append(Glyph(text, c.x0, c.x1, base, size, top, bottom,
                                 info.math, info.bold, info.italic, info.family))

    walk(layout)
    return page
