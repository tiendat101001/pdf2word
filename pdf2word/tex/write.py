"""Write the blocks of a TeX document to DOCX with native equations."""
from __future__ import annotations

import io
import re

from docx import Document
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor

from ..docxout import m as omml
from ..docxout import math_run, set_zoom
from .blocks import BULLET, Beside, Figure, Line, Metrics, Para, Table
from .read import G
from .structure import attach_scripts, group_delimiters

TEXT_FONT, MONO_FONT = "Times New Roman", "Consolas"
FUNCTIONS = {"max", "min", "log", "exp", "ln", "lim", "sup", "inf", "arg", "det", "sin", "cos", "tan", "Pr",
             "argmax", "argmin", "softmax"}
FOOTMARKS = set("0123456789,∗*†‡§¶")
RELATIONS = set("=≤≥≠<>≈≃≡∝∼,;:→←↦⇒⇔∈+−±")
OPERATORS = set("=≤≥≠<>≈≃≡∝∼→←↦⇒⇔∈+−±·×")
ALIGN_ON = ("=", "≤", "≥", "≠", "≈", "≡", "∝", ":")


# ------------------------------------------------------------------- OMML ---
def mrun(text: str, style: str = "i", face: str = ""):
    run = math_run(text, False)
    if style != "i" or face:
        props = omml("rPr")
        if face:
            props.append(omml("scr", val=face))
        if style != "i":
            props.append(omml("sty", val=style))
        run.insert(0, props)
    return run


def text_runs(text: str, style: str, face: str = "") -> list:
    """Upright words ("in", "out", "tokens") are marked as literal text."""
    if style != "p" or face:
        return [mrun(text, style, face)]
    runs = []
    for i, piece in enumerate(re.split(r"([A-Za-z]{2,})", text)):
        if not piece:
            continue
        if i % 2 and piece not in FUNCTIONS:
            run = math_run(piece, False)
            run.insert(0, omml("rPr", omml("nor")))
        else:
            run = mrun(piece, "p")
        runs.append(run)
    return runs


def omath(atoms: list[G]):
    """A whole formula. A leading or trailing operator gets an invisible operand."""
    body = equation(atoms)
    ordered = sorted(atoms, key=lambda a: a.x0)
    if ordered and ordered[0].kind == "g" and ordered[0].text in OPERATORS:
        body.insert(0, mrun("\u200b", "p"))
    if ordered and ordered[-1].kind == "g" and ordered[-1].text in OPERATORS:
        body.append(mrun("\u200b", "p"))
    return omml("oMath", *body)


def glyph_style(g: G) -> str:
    letter = any(c.isalpha() for c in g.text)
    if g.bold:
        return "bi" if g.italic else "b"
    return "i" if g.italic and letter else "p"


def equation(atoms: list[G]) -> list:
    """OMML elements for a left-to-right sequence of glyphs and structures."""
    atoms = group_delimiters(attach_scripts(atoms))
    out: list = []
    text, key, prev = "", None, None

    def flush():
        nonlocal text, key
        if text:
            out.extend(text_runs(text, *key))
        text, key = "", None

    i = 0
    while i < len(atoms):
        a = atoms[i]
        gap = a.x0 - prev.x1 if prev is not None else 0
        wordy = prev is not None and any(x.kind == "g" and not x.math and x.text.isalpha() for x in (prev, a))
        spaced = (prev is not None and gap > (0.24 if wordy else 0.55) * a.size
                  and prev.text[-1:] not in RELATIONS and a.text[:1] not in RELATIONS)
        prev = a
        i += 1
        if a.kind == "g":
            now = (glyph_style(a), a.face)
            if key is not None and (now != key or spaced):
                flush()
                if spaced:
                    out.append(mrun("\u2003" if gap > a.size else " ", "p"))
            key = now
            text += a.text
            continue
        stem = ""
        if a.kind == "script" and a.parts["base"].kind == "g" and a.parts["base"].text.isalpha() and key:
            found = re.search(r"[A-Za-z]{2,}$", text)
            if found and not spaced and (glyph_style(a.parts["base"]), "") == key:
                stem, text = found[0], text[:found.start()]
        flush()
        if spaced:
            out.append(mrun(" ", "p"))
        operand = []
        if a.kind == "nary" or (a.kind == "script" and a.parts["base"].role == "op"):
            while i < len(atoms) and not (atoms[i].kind == "g" and atoms[i].text in RELATIONS):
                operand.append(atoms[i])
                prev = atoms[i]
                i += 1
        out.append(structure(a, operand, stem))
    flush()
    return out


def nary(char: str, sub: list[G], sup: list[G], operand: list[G], limits: str):
    props = omml("naryPr", omml("chr", val=char), omml("limLoc", val=limits))
    if not sub:
        props.append(omml("subHide", val="1"))
    if not sup:
        props.append(omml("supHide", val="1"))
    return omml("nary", props, omml("sub", *equation(sub)), omml("sup", *equation(sup)),
                omml("e", *equation(operand)))


def structure(a: G, operand: list[G] | None = None, stem: str = ""):
    p = a.parts
    if a.kind == "frac":
        return omml("f", omml("num", *equation(p["num"])), omml("den", *equation(p["den"])))
    if a.kind == "rad":
        props = omml("radPr") if p["deg"] else omml("radPr", omml("degHide", val="1"))
        return omml("rad", props, omml("deg", *equation(p["deg"])), omml("e", *equation(p["body"])))
    if a.kind == "nary":
        return nary(a.text, p["sub"], p["sup"], operand or [], "undOvr")
    if a.kind == "limlow":
        word = mrun(a.text, "p")
        return omml("limLow", omml("e", word), omml("lim", *equation(p["sub"])))
    if a.kind == "cases":
        rows = [omml("e", *equation(row)) for row in p["rows"]]
        inner = [omml("eqArr", *rows)] if len(rows) > 1 else equation(p["rows"][0])
        return omml("d", omml("dPr", omml("begChr", val="{"), omml("endChr", val="")), omml("e", *inner))
    if a.kind == "paren":
        props = omml("dPr", omml("begChr", val=p["open"]), omml("endChr", val=a.text))
        return omml("d", props, omml("e", *equation(p["body"])))
    if a.kind == "script":
        core, sup, sub = p["base"], p["sup"], p["sub"]
        if core.role == "op":
            return nary(core.text, sub, sup, operand or [], "subSup")
        base = omml("e", mrun(stem + core.text, glyph_style(core))) if stem else omml("e", *equation([core]))
        if sup and sub:
            return omml("sSubSup", base, omml("sub", *equation(sub)), omml("sup", *equation(sup)))
        if sup:
            return omml("sSup", base, omml("sup", *equation(sup)))
        return omml("sSub", base, omml("sub", *equation(sub)))
    raise ValueError(a.kind)


# --------------------------------------------------------------- segments ---
def style_of(g: G, vert: str = "") -> tuple:
    return (g.bold, g.italic, g.mono, g.caps, g.color, vert, g.size)


def is_math(a: G) -> bool:
    if a.kind == "script":
        base, marks = a.parts["base"], a.parts["sup"] + a.parts["sub"]
        if base.math or base.kind != "g":
            return True
        return not all(x.text in FOOTMARKS and x.kind == "g" for x in marks)  # else a footnote mark
    if a.kind != "g":
        return True
    return a.math and a.text not in ("•", "†", "‡", "□", "§", "¶", "–", "\\")


def split_words(atoms: list[G], s: float) -> list[list[G]]:
    words: list[list[G]] = []
    for a in atoms:
        if words and a.x0 - words[-1][-1].x1 <= 0.2 * s:
            words[-1].append(a)
        else:
            words.append([a])
    return words


def peel(word: list[G]) -> tuple[list[G], list[G], list[G]]:
    """Separate sentence punctuation and unmatched brackets from a math word."""
    head, tail = [], []
    word = list(word)

    def text(c):
        return sum(x.text == c for x in word if x.kind == "g")

    def letters(nodes):
        return bool(nodes) and all(x.kind == "g" and not x.math and x.text.isalpha() for x in nodes)

    dashes = [i for i, x in enumerate(word) if x.kind == "g" and x.text in ("-", "‐")]
    if dashes and letters(word[dashes[-1] + 1:]):
        tail, word = word[dashes[-1]:], word[:dashes[-1]]
    dashes = [i for i, x in enumerate(word) if x.kind == "g" and x.text in ("-", "‐")]
    if dashes and dashes[0] > 1 and letters(word[:dashes[0]]):
        head, word = word[:dashes[0] + 1], word[dashes[0] + 1:]
    while word and word[-1].kind == "g" and not word[-1].math and (
            word[-1].text in ".,;:”’?!" or (word[-1].text == ")" and text(")") > text("("))):
        tail.insert(0, word.pop())
    while word and word[0].kind == "g" and not word[0].math and (
            word[0].text in "“‘" or (word[0].text == "(" and text("(") > text(")"))):
        head.append(word.pop(0))
    return head, word, tail


NEUTRAL = re.compile(r"^[\d.,=+\-−<>()\[\]{}|/:]+$")


def segments(line: Line, m: Metrics, display: bool = False, tab_gap: float = 1.6) -> list[tuple]:
    """('text', str, style) | ('math', [nodes]) | ('tab', x) in reading order."""
    s = m.size
    atoms = attach_scripts(line.atoms)
    words = split_words(atoms, s)
    kinds = []
    for word in words:
        joined = "".join(a.text for a in word if a.kind == "g")
        if display:
            prose = (all(a.kind == "g" and not a.math for a in word) and len(joined) > 1
                     and joined.isalpha() and joined not in FUNCTIONS) or (
                re.fullmatch(r"\(\d+\)", joined) and len(kinds) == len(words) - 1
                and bool(kinds) and word[0].x0 - max(a.x1 for a in words[len(kinds) - 1]) > 2 * s)
            kinds.append("text" if prose else "math")
        elif any(is_math(a) for a in word):
            kinds.append("math")
        elif joined and NEUTRAL.match(joined) and all(a.kind == "g" for a in word):
            kinds.append("neutral")
        else:
            kinds.append("text")
    i = 0
    while i < len(kinds):   # "=", "+ 1" and numbers between math belong to the math
        if kinds[i] != "neutral":
            i += 1
            continue
        j = i
        while j < len(kinds) and kinds[j] == "neutral":
            j += 1
        sides = (kinds[i - 1] if i else "text", kinds[j] if j < len(kinds) else "text")
        operator = any(c in "=+−<>" for w in words[i:j] for a in w for c in a.text)
        kinds[i:j] = ["math" if sides == ("math", "math") or (operator and "math" in sides) else "text"] * (j - i)
        i = j

    out: list[tuple] = []
    prev_end = None

    def put_text(value: str, style: tuple):
        if out and out[-1][0] == "text" and out[-1][2] == style:
            out[-1] = ("text", out[-1][1] + value, style)
        elif value:
            out.append(("text", value, style))

    def put_math(nodes: list[G]):
        if out and out[-1][0] == "math":
            out[-1][1].extend(nodes)
        elif nodes:
            out.append(("math", list(nodes)))

    def plain(node: G):
        if node.kind == "script":   # footnote mark or ordinal on ordinary text
            plain(node.parts["base"])
            for slot, vert in (("sup", "superscript"), ("sub", "subscript")):
                for x in node.parts[slot]:
                    put_text(x.text, style_of(x, vert))
        else:
            raised = node.size < 0.86 * line.size and line.base - node.base > 1.5
            put_text(node.text, style_of(node, "superscript" if raised else ""))

    for word, kind in zip(words, kinds):
        if prev_end is not None:
            gap = word[0].x0 - prev_end
            if gap > tab_gap * s:
                out.append(("tab", word[0].x0))
            elif not (kind == "math" and out and out[-1][0] == "math"):
                last = out[-1][2] if out and out[-1][0] == "text" else style_of(word[0])
                put_text(" ", last[:5] + ("", last[6]))
        prev_end = max(a.x1 for a in word)
        if kind != "math":
            for a in word:
                plain(a)
            continue
        head, core, tail = ([], word, []) if display else peel(word)
        for a in head:
            plain(a)
        put_math(core)
        for a in tail:
            plain(a)
    return out


def relation_x(para) -> float | None:
    if not isinstance(para, Para) or para.kind != "display":
        return None
    signs = [a.x0 for a in para.lines[0].atoms if a.kind == "g" and a.text in ALIGN_ON]
    return min(signs) if signs else None


def align_rows(blocks: list) -> list:
    """Replace runs of display rows sharing a relation position by (rows, x)."""
    out, i = [], 0
    while i < len(blocks):
        at = relation_x(blocks[i])
        j = i + 1
        if at is not None:
            while j < len(blocks):
                other = relation_x(blocks[j])
                carried = (other is None and isinstance(blocks[j], Para) and blocks[j].kind == "display"
                           and blocks[j].lines[0].x0 > at + 2)
                if not carried and (other is None or abs(other - at) > 2):
                    break
                j += 1
        out.append((blocks[i:j], at) if j - i > 1 else blocks[i])
        i = j
    return out


# ----------------------------------------------------------------- writer ---
class Writer:
    def __init__(self, width: float, height: float, metrics: Metrics, vocabulary: set[str]):
        self.m, self.vocabulary = metrics, vocabulary
        self.doc = Document()
        sec = self.doc.sections[0]
        sec.page_width, sec.page_height = Pt(width), Pt(height)
        sec.left_margin = Pt(metrics.left)
        sec.right_margin = Pt(max(18, width - metrics.right - 2))
        sec.top_margin, sec.bottom_margin = Pt(min(54, 0.09 * height)), Pt(28)
        sec.footer_distance = Pt(18)
        self.room = height - sec.top_margin.pt - sec.bottom_margin.pt
        self.spacing = max(0.9, min(1.1, metrics.lead / (1.15 * metrics.size)))
        normal = self.doc.styles["Normal"]
        self._font(normal, metrics.size)
        normal.paragraph_format.space_before = normal.paragraph_format.space_after = Pt(0)
        normal.paragraph_format.line_spacing = self.spacing
        for level, scale in ((1, 1.2), (2, 1.05), (3, 1.0)):
            style = self.doc.styles[f"Heading {level}"]
            self._font(style, metrics.size * scale)
            style.font.color.rgb, style.font.bold, style.font.italic = RGBColor(0, 0, 0), True, False
            style.paragraph_format.space_before = style.paragraph_format.space_after = Pt(0)
        self.page_start = True
        self.first_page = True

    def _font(self, style, size: float):
        style.font.name, style.font.size = TEXT_FONT, Pt(round(size * 2) / 2)
        fonts = style.element.rPr.find(qn("w:rFonts"))
        for key in ("w:ascii", "w:hAnsi", "w:eastAsia", "w:cs"):
            fonts.set(qn(key), TEXT_FONT)
        for key in ("w:asciiTheme", "w:hAnsiTheme", "w:eastAsiaTheme", "w:cstheme"):
            fonts.attrib.pop(qn(key), None)

    # ---------------------------------------------------------- paragraphs ---
    def paragraph(self, style: str | None = None, container=None):
        par = (container or self.doc).add_paragraph(style=style)
        if self.page_start and container is None:
            if not self.first_page:
                par.paragraph_format.page_break_before = True
            self.page_start = False
        return par

    def run(self, par, text: str, style: tuple, size: float):
        bold, italic, mono, caps, color, vert, glyph_size = style
        run = par.add_run(text)
        run.bold, run.italic = bold or None, italic or None
        if mono:
            run.font.name = MONO_FONT
        if caps:
            run.font.small_caps = True
        if color:
            run.font.color.rgb = RGBColor.from_string(color)
        if vert:
            setattr(run.font, vert, True)
        elif abs(glyph_size - size) > 0.6:
            run.font.size = Pt(round(glyph_size * 2) / 2)
        return run

    def emit(self, par, lines: list[Line], base_size: float, display: bool = False):
        """Append the lines of one paragraph, rejoining hyphenated words."""
        previous: list[tuple] = []
        for index, line in enumerate(lines):
            found = segments(line, self.m, display)
            if index and previous and found:
                self._join(par, previous, found)
            for seg in found:
                if seg[0] == "text":
                    self.run(par, seg[1], seg[2], base_size)
                elif seg[0] == "math":
                    par._p.append(omath(seg[1]))
                else:
                    stop = max(1.0, round(seg[1] - self.m.left, 1))
                    par.paragraph_format.tab_stops.add_tab_stop(Pt(stop))
                    par.add_run("\t")
            previous = found

    def _join(self, par, before: list[tuple], after: list[tuple]):
        last, first = before[-1], after[0]
        if last[0] == "text" and last[1].endswith(("-", "—", "/")) and first[0] == "text":
            stem = re.search(r"([A-Za-z-]+)-$", last[1])
            tail = re.match(r"[a-z]+", first[1])
            if stem and tail:
                compound = f"{stem[1]}-{tail[0]}".lower()
                if compound not in self.vocabulary and "-" not in stem[1]:
                    run = par.runs[-1]
                    run.text = run.text[:-1]   # TeX's own hyphenation
            return
        if last[0] == "text" and first[0] == "text" and last[2][2] and first[2][2]:
            return   # a web address broken across lines
        par.add_run(" ")

    def block(self, para: Para, container=None):
        m, first = self.m, para.lines[0]
        left = min(ln.x0 for ln in para.lines)
        style = f"Heading {para.level}" if para.kind == "heading" else None
        par = self.paragraph(style, container)
        fmt = par.paragraph_format
        size = first.size
        if para.kind == "heading":
            size = m.size * {1: 1.2, 2: 1.05, 3: 1.0}[para.level]
            fmt.keep_with_next = True
        elif abs(size - m.size) > 0.6:
            fmt.line_spacing = 1.0
        if para.kind == "display":
            self.emit_display(par, para)
            return fmt
        centred = para.kind in ("title", "centre") or (
            para.kind == "heading" and abs((first.x0 + first.x1) / 2 - (para.left + para.right) / 2) < 5
            and first.x0 > para.left + 40)
        if centred:
            par.alignment = WD_ALIGN_PARAGRAPH.CENTER
        elif para.kind == "code":
            if first.x0 - m.left > 1:
                fmt.left_indent = Pt(round(first.x0 - m.left, 1))
        else:
            indent = (para.lines[1].x0 if len(para.lines) > 1 else left) - para.left
            if len(para.lines) == 1 and BULLET.match("".join(a.text for a in first.atoms[:1]) + " "):
                indent = first.x0 - para.left + 1.2 * m.size
            offset = first.x0 - para.left - indent
            if indent > 2:
                fmt.left_indent = Pt(round(indent, 1))
            if abs(offset) > 2:
                fmt.first_line_indent = Pt(round(offset, 1))
            right = max(ln.x1 for ln in para.lines)
            if para.right - right > 15 and indent > 15:
                fmt.right_indent = Pt(round(para.right - right - 2, 1))
            address = any(a.mono for ln in para.lines for a in ln.atoms)
            if not address and len(para.lines) > 1 and sum(ln.x1 > right - 2 for ln in para.lines[:-1]) >= 0.8 * (len(para.lines) - 1):
                par.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        if para.rule_above and para.kind == "footnote":
            self._border(par, "top")
            if len(para.lines) == 1:
                par.paragraph_format.right_indent = Pt(max(0, round(m.right - max(first.x1, m.left + 150), 1)))
        elif para.rule_above:
            self._border(par, "top")
        if para.rule_below:
            self._border(par, "bottom")
        self.emit(par, para.lines, size if para.kind == "heading" else m.size)
        if size < m.size - 0.6:
            for run in par.runs:
                if run.font.size is None and not run.font.superscript and not run.font.subscript:
                    run.font.size = Pt(round(size * 2) / 2)
        return fmt

    def emit_display(self, par, para: Para):
        """A displayed equation: centred, text such as "and" or "(1)" kept as text."""
        found = segments(para.lines[0], self.m, display=True, tab_gap=2.5)
        maths = [seg for seg in found if seg[0] == "math"]
        par.paragraph_format.line_spacing = 1.0
        if len(maths) == 1 and all(seg[0] in ("math", "tab") for seg in found):
            par._p.append(omml("oMathPara", omath(maths[0][1])))
            return
        par.alignment = WD_ALIGN_PARAGRAPH.CENTER
        for seg in found:
            if seg[0] == "text":
                self.run(par, seg[1], seg[2], self.m.size)
            elif seg[0] == "math":
                par._p.append(omath(seg[1]))
            else:
                par.add_run("  ")

    @staticmethod
    def _border(par, side: str):
        props = par._p.get_or_add_pPr()
        borders = props.find(qn("w:pBdr"))
        if borders is None:
            borders = OxmlElement("w:pBdr")
            props.insert_element_before(borders, "w:shd", "w:tabs", "w:suppressAutoHyphens", "w:spacing", "w:ind",
                                        "w:jc", "w:rPr", "w:sectPr")
        edge = OxmlElement(f"w:{side}")
        for key, value in (("val", "single"), ("sz", "6"), ("space", "1"), ("color", "000000")):
            edge.set(qn(f"w:{key}"), value)
        borders.append(edge)

    # ------------------------------------------------------------- objects ---
    def picture(self, png: bytes, width: float, container=None):
        par = self.paragraph(container=container)
        par.paragraph_format.line_spacing = 1.0   # a multiple would scale the picture
        par.alignment = WD_ALIGN_PARAGRAPH.CENTER
        par.add_run().add_picture(io.BytesIO(png), width=Pt(width))
        return par.paragraph_format

    @staticmethod
    def _cell_margins(table, points: float):
        margins = OxmlElement("w:tblCellMar")
        for side in ("left", "right"):
            el = OxmlElement(f"w:{side}")
            el.set(qn("w:w"), str(round(points * 20)))
            el.set(qn("w:type"), "dxa")
            margins.append(el)
        table._tbl.tblPr.insert_element_before(margins, "w:tblLook")

    def table(self, block: Table):
        self.anchor()
        columns = block.columns
        edges = [columns[0][0] - 3]
        edges += [(a[1] + b[0]) / 2 for a, b in zip(columns, columns[1:])]
        edges.append(columns[-1][1] + 3)
        table = self.doc.add_table(rows=len(block.rows), cols=len(columns))
        table.autofit, table.alignment = False, WD_TABLE_ALIGNMENT.CENTER
        self._cell_margins(table, 1)
        widths = [Pt((b - a) * 1.04) for a, b in zip(edges, edges[1:])]
        for column, width in zip(table.columns, widths):
            column.width = width
        for r, row in enumerate(block.rows):
            cells = table.rows[r].cells
            for cell, width in zip(cells, widths):
                cell.width = width
            for index, (first, span, atoms) in enumerate(row):
                free = row[index + 1][0] if index + 1 < len(row) else len(columns)
                width = max(a.x1 for a in atoms) - min(a.x0 for a in atoms)
                while first + span < free and width * 1.15 > edges[first + span] - edges[first]:
                    span += 1
                cell = cells[first] if span == 1 else cells[first].merge(cells[first + span - 1])
                line = Line(sorted(atoms, key=lambda a: a.x0), atoms[0].base)
                par = cell.paragraphs[0]
                middle = (line.x0 + line.x1) / 2
                centre = (edges[first] + edges[first + span]) / 2
                if abs(middle - centre) < 4 and line.x0 - edges[first] > 5:
                    par.alignment = WD_ALIGN_PARAGRAPH.CENTER
                elif edges[first + span] - line.x1 < line.x0 - edges[first] - 4:
                    par.alignment = WD_ALIGN_PARAGRAPH.RIGHT
                par.paragraph_format.line_spacing = 1.0
                self.emit(par, [line], self.m.size)
            for index, cell in enumerate(table.rows[r].cells):
                sides = (["top"] if r in block.ruled else []) + (
                    ["bottom"] if r == len(block.rows) - 1 and len(block.rows) in block.ruled else [])
                if sides:
                    props = cell._tc.get_or_add_tcPr()
                    if props.find(qn("w:tcBorders")) is None:
                        borders = OxmlElement("w:tcBorders")
                        for side in sides:
                            edge = OxmlElement(f"w:{side}")
                            edge.set(qn("w:val"), "single")
                            edge.set(qn("w:sz"), "6")
                            borders.append(edge)
                        props.insert_element_before(borders, "w:shd", "w:noWrap", "w:tcMar", "w:vAlign", "w:hideMark")

    def beside(self, block: Beside, png: bytes):
        """Figure and the text next to it: a borderless two-column table."""
        self.anchor()
        m, fig = self.m, block.figure
        table = self.doc.add_table(rows=1, cols=2)
        table.autofit = False
        self._cell_margins(table, 3)
        left = block.split - m.left
        widths = [Pt(left), Pt(m.right - block.split + 2)]
        cells = table.rows[0].cells
        for cell, column, width in zip(cells, table.columns, widths):
            cell.width = column.width = width
        mine, other = (cells[0], cells[1]) if block.figure_first else (cells[1], cells[0])
        self.picture(png, min(fig.x1 - fig.x0, (left if block.figure_first else m.right - block.split) - 8), mine)
        for cell, paragraphs, origin in ((mine, block.under, m.left if block.figure_first else block.split),
                                         (other, block.side, block.split if block.figure_first else m.left)):
            for para in paragraphs:
                par = self.paragraph(container=cell)
                if para.lines[0].size < m.size - 0.6:
                    par.paragraph_format.line_spacing = 1.0
                if len(para.lines) > 1:
                    par.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
                if para.kind == "heading":
                    par.paragraph_format.keep_with_next = True
                self.emit(par, para.lines, m.size)
        for cell in (mine, other):   # drop the empty paragraph every cell starts with
            first = cell.paragraphs[0]
            if len(cell.paragraphs) > 1 and not first.text and not first._p.findall(qn("w:r")):
                first._p.getparent().remove(first._p)

    def page_numbers(self):
        par = self.doc.sections[0].footer.paragraphs[0]
        par.alignment = WD_ALIGN_PARAGRAPH.CENTER
        field = OxmlElement("w:fldSimple")
        field.set(qn("w:instr"), "PAGE")
        par._p.append(field)

    def anchor(self):
        """A table cannot carry the page break itself: a hairline paragraph does."""
        if not self.page_start:
            return
        par = self.paragraph()
        par.paragraph_format.line_spacing = Pt(1)

    def aligned(self, rows: list[Para], at: float):
        """Two borderless columns: left of the relation sign, and from it onwards."""
        self.anchor()
        m = self.m
        table = self.doc.add_table(rows=len(rows), cols=2)
        table.autofit = False
        self._cell_margins(table, 0)
        widths = [Pt(at - m.left), Pt(m.right - at + 2)]
        for column, width in zip(table.columns, widths):
            column.width = width
        for row, para in zip(table.rows, rows):
            line = para.lines[0]
            parts = ([a for a in line.atoms if a.x0 < at - 1], [a for a in line.atoms if a.x0 >= at - 1])
            for cell, width, atoms, side in zip(row.cells, widths, parts, ("right", "left")):
                cell.width = width
                cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
                par = cell.paragraphs[0]
                par.paragraph_format.line_spacing = 1.0
                par.alignment = WD_ALIGN_PARAGRAPH.RIGHT if side == "right" else WD_ALIGN_PARAGRAPH.LEFT
                if not atoms:
                    continue
                found = segments(Line(atoms, line.base), m, display=True, tab_gap=2.5)
                if len(found) == 1 and found[0][0] == "math":
                    props = omml("oMathParaPr", omml("jc", val=side))
                    par._p.append(omml("oMathPara", props, omath(found[0][1])))
                    continue
                for seg in found:
                    if seg[0] == "text":
                        self.run(par, seg[1], seg[2], m.size)
                    elif seg[0] == "math":
                        par._p.append(omath(seg[1]))
                    else:
                        par.add_run("\u2003\u2003")

    # ---------------------------------------------------------------- page ---
    def page(self, blocks: list, pictures: dict):
        """One PDF page = one Word page; vertical gaps shrink if it would overflow."""
        m = self.m
        self.page_start = True
        gaps, used, bottom = [], 0.0, None
        for block in align_rows(blocks):
            if isinstance(block, tuple):
                rows, at = block
                self.aligned(rows, at)
                used += sum(max(m.lead, 1.2 * (r.lines[0].bottom - r.lines[0].top)) for r in rows)
                bottom = rows[-1].lines[0].bottom
            elif isinstance(block, Para):
                head, tail = block.lines[0], block.lines[-1]
                fmt = self.block(block)
                if bottom is not None:
                    gaps.append((fmt, max(0.0, head.top - bottom - 0.45 * m.size)))
                height = len(block.lines) * m.lead
                if block.kind == "display":
                    height = max(height, 1.25 * (head.bottom - head.top))
                elif block.kind == "title":
                    height = len(block.lines) * 1.25 * head.size
                used += height
                bottom = tail.bottom
            elif isinstance(block, Figure):
                width = min(block.x1 - block.x0, m.right - m.left)
                fmt = self.picture(pictures[id(block)], width)
                if bottom is not None:
                    gaps.append((fmt, max(0.0, block.top - bottom - 4)))
                used += (block.bottom - block.top) * width / (block.x1 - block.x0) + 4
                bottom = block.bottom
            elif isinstance(block, Table):
                self.table(block)
                used += len(block.rows) * 1.2 * m.size + 4
                bottom = block.bottom
            else:
                self.beside(block, pictures[id(block.figure)])
                low = max([block.figure.bottom] + [p.lines[-1].bottom for p in block.under + block.side])
                used += 1.08 * (low - block.figure.top)
                bottom = low
        total = sum(g for _, g in gaps)
        scale = 1.0 if total <= 0 else min(1.0, max(0.0, (0.97 * self.room - used) / total))
        for fmt, gap in gaps:
            fmt.space_before = Pt(round(gap * scale, 1))
        self.first_page = False

    def save(self, path: str):
        set_zoom(self.doc)
        self.doc.save(path)
