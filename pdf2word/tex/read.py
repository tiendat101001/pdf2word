"""Read a TeX-made PDF: glyphs with their TeX meaning, rules and graphics.

TeX embeds Type1 fonts. Extension glyphs (big brackets, sums, radicals) have no
Unicode mapping, only a glyph name such as "parenleftbig", and their ink hangs
far below the baseline, so both are taken from the font program itself.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from fontTools import t1Lib
from fontTools.pens.boundsPen import BoundsPen
from pdfminer.layout import LTChar, LTCurve, LTFigure, LTImage
from pdfminer.pdfdocument import PDFDocument
from pdfminer.pdfinterp import PDFPageInterpreter, PDFResourceManager
from pdfminer.pdfpage import PDFPage
from pdfminer.pdfparser import PDFParser
from pdfminer.pdftypes import resolve1

from ..pdfread import _Collector, _meta

TEX_FONT = re.compile(r"^(CM[A-Z]+\d|LM[A-Z]|SF[A-Z]{2}\d|MSAM|MSBM|EUFM|EUSM|RSFS|rsfs|NimbusRom|NimbusSan|"
                      r"NimbusMon|TeXGyre|stmary|wasy|LASY)")
MATH_FONT = re.compile(r"^(CMMI|CMSY|CMEX|CMBSY|CMMIB|MSAM|MSBM|EUFM|EUSM|RSFS|rsfs|LMMath|LASY|stmary)")
BOLD = re.compile(r"CMBX|CMB\d|CMBSY|CMMIB|CMSSBX|SFBX|Medi|Bold|Demi")
ITALIC = re.compile(r"CMTI|CMSL|CMBXTI|CMBXSL|CMMI|CMITT|SFTI|Ital|Obli")
MONO = re.compile(r"CMTT|CMSLTT|CMITT|NimbusMon|Courier|Mono|Inconsolata")
SMALLCAPS = re.compile(r"CMCSC|SFCC|CapsSC")

DELIMITERS = {"parenleft": "(", "parenright": ")", "bracketleft": "[", "bracketright": "]", "braceleft": "{",
              "braceright": "}", "angbracketleft": "⟨", "angbracketright": "⟩", "floorleft": "⌊",
              "floorright": "⌋", "ceilingleft": "⌈", "ceilingright": "⌉", "vextendsingle": "|",
              "vextenddouble": "‖", "slash": "/", "backslash": "\\"}
OPERATORS = {"summation": "∑", "product": "∏", "coproduct": "∐", "integral": "∫", "contintegral": "∮",
             "union": "⋃", "intersection": "⋂", "logicalor": "⋁", "logicaland": "⋀", "unionsq": "⨆",
             "circleplus": "⨁", "circlemultiply": "⨂", "circledot": "⨀"}
ACCENTS = {"acute": "́", "grave": "̀", "dieresis": "̈", "circumflex": "̂",
           "tilde": "̃", "caron": "̌", "macron": "̄", "breve": "̆",
           "dotaccent": "̇", "ring": "̊", "vector": "⃗", "cedilla": "̧"}
SYMBOLS = {"bardbl": "‖", "lscript": "ℓ", "similarequal": "≃", "precedesequal": "⪯", "followsequal": "⪰",
           "lessmuch": "≪", "greatermuch": "≫", "nabla": "∇", "square": "□", "squaresolid": "■",
           "triangle": "△", "triangleright": "▷", "openbullet": "∘", "diamondmath": "⋄",
           "circledivide": "⊘", "follows": "≻", "precedes": "≺", "turnstileleft": "⊢", "latticetop": "⊤",
           "perpendicular": "⊥", "owner": "∋", "arrowdblright": "⇒", "arrowdblleft": "⇐",
           "arrowdblboth": "⇔", "lessorequalslant": "⩽", "greaterorequalslant": "⩾", "dotlessi": "ı",
           "dotlessj": "ȷ", "suppress": ""}


@dataclass
class G:
    """A glyph, or (after structure analysis) a 2-D math structure."""

    kind: str
    x0: float
    x1: float
    base: float          # baseline, measured from the top of the page
    size: float
    top: float
    bottom: float
    text: str = ""
    math: bool = False   # set in a math font
    bold: bool = False
    italic: bool = False
    mono: bool = False
    caps: bool = False
    face: str = ""       # "script" | "double-struck" | "fraktur"
    color: str = ""
    role: str = ""       # delim | piece | op | radical | accent | neg | mapsto
    big: bool = False
    parts: dict = field(default_factory=dict)

    @property
    def cx(self) -> float:
        return (self.x0 + self.x1) / 2


@dataclass
class Rule:
    x0: float
    x1: float
    y: float


@dataclass
class VRule:
    x: float
    y0: float
    y1: float


@dataclass
class Page:
    number: int
    width: float
    height: float
    glyphs: list[G] = field(default_factory=list)
    foreign: list[G] = field(default_factory=list)   # non-TeX fonts: labels inside figures
    rules: list[Rule] = field(default_factory=list)
    vrules: list[VRule] = field(default_factory=list)
    boxes: list[tuple] = field(default_factory=list)  # (x0, top, x1, bottom) of drawings and images
    unresolved: int = 0


class _TexCollector(_Collector):
    def render_char(self, *args):
        adv = super().render_char(*args)
        self.cur_item._objs[-1].ncolor = getattr(args[-1], "ncolor", None)
        return adv


class Font:
    def __init__(self, pdffont):
        self.name = str(getattr(pdffont, "fontname", "")).split("+")[-1]
        self.tex = bool(TEX_FONT.match(self.name))
        self.math = bool(MATH_FONT.match(self.name))
        self.bold = bool(BOLD.search(self.name))
        self.italic = bool(ITALIC.search(self.name))
        self.mono = bool(MONO.search(self.name))
        self.caps = bool(SMALLCAPS.search(self.name))
        self.encoding: list[str] = []
        self._glyphs = None
        self._bounds: dict[str, tuple | None] = {}
        stream = (getattr(pdffont, "descriptor", None) or {}).get("FontFile")
        if stream is not None and self.tex:
            try:
                t1 = t1Lib.T1Font.__new__(t1Lib.T1Font)
                t1.data, t1.encoding = resolve1(stream).get_data(), "ascii"
                t1.parse()
                self.encoding = list(t1.font["Encoding"])
                self._glyphs = t1.getGlyphSet()
            except Exception:  # unusual font program: fall back to pdfminer's text
                self._glyphs = None

    def name_of(self, cid: int) -> str:
        return self.encoding[cid] if 0 <= cid < len(self.encoding) else ""

    def bounds(self, glyph: str) -> tuple | None:
        """(yMin, yMax) in em units."""
        if glyph not in self._bounds:
            try:
                pen = BoundsPen(self._glyphs)
                self._glyphs[glyph].draw(pen)
                self._bounds[glyph] = (pen.bounds[1] / 1000, pen.bounds[3] / 1000)
            except Exception:
                self._bounds[glyph] = None
        return self._bounds[glyph]


def meaning(name: str) -> tuple[str, str, bool] | None:
    """(text, role, big) for glyph names that pdfminer cannot decode."""
    if name.startswith("vextend"):   # tall bars come in stacked segments
        return DELIMITERS.get(name, "|"), "piece", True
    if name in ACCENTS:
        return ACCENTS[name], "accent", False
    if m := re.fullmatch(r"(hat|tilde)wid(e|er|est)", name):
        return ACCENTS["circumflex" if m[1] == "hat" else "tilde"], "accent", True
    if name == "negationslash":
        return "̸", "neg", False
    if name == "mapsto":
        return "↦", "mapsto", False
    if m := re.fullmatch(r"(.+?)(big|Big|bigg|Bigg)", name):
        if m[1] in DELIMITERS:
            return DELIMITERS[m[1]], "delim", True
    if m := re.fullmatch(r"((?:paren|bracket|brace)(?:left|right))(tp|bt|mid|ex)", name):
        return DELIMITERS[m[1]], "piece", True
    if name == "braceex":
        return "{", "piece", True
    if m := re.fullmatch(r"(.+?)(text|display)", name):
        if m[1] in OPERATORS:
            return OPERATORS[m[1]], "op", m[2] == "display"
    if name.startswith("radical"):
        return "√", "radical", name != "radical"
    if name in SYMBOLS:
        return SYMBOLS[name], "", False
    return None


def is_tex_pdf(path: str) -> bool:
    """True when the fonts or metadata say the file was typeset by TeX."""
    with open(path, "rb") as fh:
        doc = PDFDocument(PDFParser(fh))
        info = " ".join(_meta(v) for d in doc.info for v in d.values() if isinstance(resolve1(v), bytes)).lower()
        if "microsoft" in info:
            return False
        if "pdftex" in info or "latex" in info or "xetex" in info or "luatex" in info or "dvips" in info:
            return True
        for n, page in enumerate(PDFPage.create_pages(doc)):
            fonts = resolve1((resolve1(page.resources) or {}).get("Font")) or {}
            for ref in fonts.values():
                base = (resolve1(ref) or {}).get("BaseFont")
                if base is not None and TEX_FONT.match(base.name.split("+")[-1]):
                    return True
            if n >= 2:
                break
    return False


def read_tex(path: str) -> list[Page]:
    with open(path, "rb") as fh:
        doc = PDFDocument(PDFParser(fh))
        manager = PDFResourceManager()
        device = _TexCollector(manager)
        interpreter = PDFPageInterpreter(manager, device)
        fonts: dict[int, Font] = {}
        pages = []
        for number, pdfpage in enumerate(PDFPage.create_pages(doc), 1):
            interpreter.process_page(pdfpage)
            pages.append(_convert(number, device.result, fonts))
        return pages


def _descendants(obj):
    for child in obj:
        if isinstance(child, LTFigure):
            yield from _descendants(child)
        else:
            yield child


def _color(value) -> str:
    """'RRGGBB' for a clearly coloured fill, else '' (black, grey, unknown)."""
    if not isinstance(value, (tuple, list)):
        return ""
    try:
        v = [float(x) for x in value]
    except (TypeError, ValueError):
        return ""
    if len(v) == 4:
        v = [(1 - v[0]) * (1 - v[3]), (1 - v[1]) * (1 - v[3]), (1 - v[2]) * (1 - v[3])]
    if len(v) != 3 or max(v) - min(v) < 0.2:
        return ""
    return "".join(f"{round(max(0, min(1, x)) * 255):02X}" for x in v)


def _convert(number: int, layout, fonts: dict[int, Font]) -> Page:
    page = Page(number, layout.width, layout.height)
    height, seen = layout.height, set()

    def add_box(x0, y0, x1, y1):
        box = (max(0, x0), max(0, height - y1), min(page.width, x1), min(height, height - y0))
        if box[2] > box[0] and box[3] > box[1] and (box[2] - box[0]) * (box[3] - box[1]) < 0.9 * page.width * height:
            page.boxes.append(box)

    def add_char(c):
        if abs(c.matrix[1]) > 1e-3:   # rotated: margin stamps and axis titles
            return
        font = fonts.get(id(c.pdffont))
        if font is None:
            font = fonts[id(c.pdffont)] = Font(c.pdffont)
        name = font.name_of(c.cid)
        known = meaning(name) if name else None
        role, big = "", False
        if known:
            text, role, big = known
        else:
            text = c.get_text()
            if text.startswith("(cid:") or (len(text) == 1 and ord(text) < 32):
                text = "�"
                page.unresolved += font.tex
            elif len(text) == 1 and "ﬀ" <= text <= "ﬆ":
                text = ("ff", "fi", "fl", "ffi", "ffl", "st", "st")[ord(text) - 0xFB00]
            elif text in "´`¨ˆ˜ˇ¯˘˙˚¸" and font.tex:
                role = "accent"
                text = dict(zip("´`¨ˆ˜ˇ¯˘˙˚¸", ("́", "̀", "̈", "̂", "̃", "̌",
                                                 "̄", "̆", "̇", "̊", "̧")))[text]
        if not text.strip() and role == "":
            return
        base = height - c.matrix[5]
        key = (round(c.matrix[4], 1), round(base, 1), c.cid, font.name)
        if key in seen:
            return
        seen.add(key)
        size = c.size if not font.tex else c.em
        ink = font.bounds(name) if name else None
        top, bottom = (base - ink[1] * size, base - ink[0] * size) if ink else (base - 0.7 * size, base + 0.2 * size)
        face = ""
        if len(text) == 1 and text.isascii() and text.isupper():
            face = ("script" if font.name.startswith("CMSY") else "double-struck" if font.name.startswith("MSBM")
                    else "fraktur" if font.name.startswith("EUFM") else "")
        glyph = G("g", c.x0, c.x1, base, size, top, bottom, text, font.math, font.bold, font.italic, font.mono,
                  font.caps, face, _color(getattr(c, "ncolor", None)), role, big)
        (page.glyphs if font.tex else page.foreign).append(glyph)

    def walk(objs):
        for obj in objs:
            if isinstance(obj, LTChar):
                add_char(obj)
            elif isinstance(obj, LTFigure):
                inside = list(_descendants(obj))
                drawn = [o for o in inside if isinstance(o, (LTCurve, LTImage))]
                if drawn:   # an included drawing: keep it whole, it becomes a picture
                    # clipped plots report ink outside their frame, so never exceed the frame
                    add_box(max(obj.x0, min(o.x0 for o in inside)), max(obj.y0, min(o.y0 for o in inside)),
                            min(obj.x1, max(o.x1 for o in inside)), min(obj.y1, max(o.y1 for o in inside)))
                    for o in inside:
                        if isinstance(o, LTChar):
                            add_char(o)
                else:
                    walk(obj)
            elif isinstance(obj, LTImage):
                add_box(obj.x0, obj.y0, obj.x1, obj.y1)
            elif isinstance(obj, LTCurve):
                if obj.height < 1.5 <= obj.width:
                    page.rules.append(Rule(obj.x0, obj.x1, height - obj.y1))
                elif obj.width < 1.5 <= obj.height:
                    page.vrules.append(VRule(obj.x0, height - obj.y1, height - obj.y0))
                elif not math.isclose(obj.width, 0) and obj.width >= 1.5 and obj.height >= 1.5:
                    add_box(obj.x0, obj.y0, obj.x1, obj.y1)

    walk(layout)
    return page
