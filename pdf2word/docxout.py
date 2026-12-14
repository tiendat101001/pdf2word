"""Write parsed lines to DOCX: native Word equations, original positions.

Horizontal layout is kept with indents and tab stops at the PDF coordinates,
vertical layout with space-before, and each PDF page starts a new Word page.
"""
from __future__ import annotations

import io
import re
import unicodedata

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt

from .layout import Line, Node, attach_scripts
from .pictures import Picture

TEXT_FONT = "Times New Roman"
MATH_FONT = "Cambria Math"
OPERATORS = set("=+-\u2212<>\u2264\u2265\u00b1\u00d7\u00b7")
MARKER = re.compile(r"^(Câu\s*\d|Bài\s*\d|[a-dA-D][.)]\s|[IVX]+\.|\d+\.\s|[•°●▪\-–+*]\s)")
NO_SPACE_AROUND = set("=+-−<>≤≥≠±×÷·:;,.()[]{}|/∈⊥∥∽")


# ---------------------------------------------------------------- OMML -----
def m(tag: str, *children, **attrs):
    el = OxmlElement(f"m:{tag}")
    for k, v in attrs.items():
        el.set(qn(f"m:{k}"), v)
    for c in children:
        el.append(c)
    return el


def math_run(text: str, upright: bool):
    r = m("r")
    if upright:
        r.append(m("rPr", m("sty", val="p")))
    wpr = OxmlElement("w:rPr")
    fonts = OxmlElement("w:rFonts")
    fonts.set(qn("w:ascii"), MATH_FONT)
    fonts.set(qn("w:hAnsi"), MATH_FONT)
    wpr.append(fonts)
    r.append(wpr)
    t = m("t")
    t.text = text
    t.set(qn("xml:space"), "preserve")
    r.append(t)
    return r


def _has_tall(atoms: list[Node]) -> bool:
    return any(a.kind in ("frac", "sys") for a in atoms)


def _group_parens(atoms: list[Node]) -> list[Node]:
    """Make ( ... ) a delimiter when it encloses a fraction or carries a power."""
    out: list[Node] = []
    for a in atoms:
        closer = a.parts["base"] if a.kind == "script" else a
        if closer.text == ")":
            depth = 0
            for j in range(len(out) - 1, -1, -1):
                if out[j].text == ")":
                    depth += 1
                elif out[j].text == "(":
                    if depth:
                        depth -= 1
                        continue
                    inner = out[j + 1:]
                    if a.kind == "script" or _has_tall(inner):
                        group = Node("paren", out[j].x0, a.x1, closer.base, closer.size, a.top, a.bottom,
                                     parts={"body": inner})
                        if a.kind == "script":
                            group = Node("script", group.x0, a.x1, group.base, group.size, a.top, a.bottom,
                                         parts={"base": group, "sup": a.parts["sup"], "sub": a.parts["sub"]})
                        del out[j:]
                        a = group
                    break
        out.append(a)
    return out


def math_elements(atoms: list[Node]) -> list:
    """OMML elements for a horizontal sequence of nodes."""
    atoms = _group_parens(attach_scripts(atoms))
    out: list = []
    buf, buf_upright, prev = "", False, None

    def flush():
        nonlocal buf
        if buf:
            out.append(math_run(buf, buf_upright))
            buf = ""

    for a in atoms:
        spaced = (prev is not None and a.x0 - prev.x1 > 0.3 * a.size
                  and prev.text[-1:] not in NO_SPACE_AROUND and a.text[:1] not in NO_SPACE_AROUND)
        prev = a
        if a.kind == "g":
            plain = unicodedata.normalize("NFKC", a.text)
            italic_letter = plain != a.text and plain.isalpha()
            upright = not italic_letter and any(c.isalpha() for c in plain)
            if buf and upright != buf_upright:
                flush()
            buf_upright = upright
            buf += (" " if spaced else "") + plain
            continue
        flush()
        if spaced:
            out.append(math_run(" ", True))
        out.append(_structure(a))
    flush()
    return out


def _structure(a: Node):
    p = a.parts
    if a.kind == "frac":
        return m("f", m("num", *math_elements(p["num"])), m("den", *math_elements(p["den"])))
    if a.kind == "rad":
        pr = m("radPr") if p["deg"] else m("radPr", m("degHide", val="1"))
        return m("rad", pr, m("deg", *math_elements(p["deg"])), m("e", *math_elements(p["body"])))
    if a.kind == "sys":
        rows = [m("e", *math_elements(r)) for r in p["rows"]]
        inner = [m("eqArr", *rows)] if len(rows) > 1 else math_elements(p["rows"][0])
        return m("d", m("dPr", m("begChr", val="{"), m("endChr", val="")), m("e", *inner))
    if a.kind == "acc":
        return m("acc", m("accPr", m("chr", val=p["mark"])), m("e", *math_elements([p["letter"]])))
    if a.kind == "paren":
        return m("d", m("e", *math_elements(p["body"])))
    if a.kind == "script":
        base = m("e", *math_elements([p["base"]]))
        sup, sub = p["sup"], p["sub"]
        if sup and sub:
            return m("sSubSup", base, m("sub", *math_elements(sub)), m("sup", *math_elements(sup)))
        if sup:
            return m("sSup", base, m("sup", *math_elements(sup)))
        return m("sSub", base, m("sub", *math_elements(sub)))
    raise ValueError(a.kind)


def set_zoom(doc):
    """python-docx's template omits an attribute that the Word schema requires."""
    zoom = doc.settings.element.find(qn("w:zoom"))
    if zoom is not None:
        zoom.set(qn("w:percent"), "100")


def picture_rows(pictures: list[Picture]) -> list[list[Picture]]:
    """Group pictures that overlap vertically, top to bottom, each row left to right."""
    rows: list[list[Picture]] = []
    for p in sorted(pictures, key=lambda p: p.top):
        if rows and min(rows[-1][-1].bottom, p.bottom) - p.top > 0.5 * min(p.bottom - p.top,
                                                                        rows[-1][-1].bottom - rows[-1][-1].top):
            rows[-1].append(p)
        else:
            rows.append([p])
    return [sorted(row, key=lambda p: p.x0) for row in rows]


# ------------------------------------------------- wrapped option columns ---
OPTION = re.compile(r"^[A-D][.)]")


def chunks(line: Line, s: float) -> list[Line]:
    """Split a line into its horizontal columns (same gap rule as tab stops)."""
    out: list[Line] = []
    for a in attach_scripts(line.atoms):
        if out and a.x0 - out[-1].x1 <= max(13.0, 1.15 * s):
            out[-1].atoms.append(a)
        else:
            out.append(Line([a], line.base))
    return out


def option_block(lines: list[Line], start: int, s: float):
    """Answer options whose text wraps inside columns: return (end, columns) or None.

    Columns are lists of chunks, keyed by x position, so that each answer can be
    written into one table cell instead of being interleaved line by line.
    """
    first = chunks(lines[start], s)
    if not all(OPTION.match(plain_text(c, s)) for c in first):
        return None
    cols = {c.x0: [c] for c in first}
    end, wrapped, prev = start + 1, False, lines[start]
    while end < len(lines):
        line = lines[end]
        step = line.base - prev.base
        if step > 1.6 * s:
            break
        parts = chunks(line, s)
        homes = [next((x for x in cols if abs(x - c.x0) < 5), None) for c in parts]
        marked = [bool(OPTION.match(plain_text(c, s))) for c in parts]
        staggered = step < 0.95 * s  # options set half a line apart
        if all(h is not None and not mk for h, mk in zip(homes, marked)):
            wrapped = True
        elif not (staggered and all(mk or h is not None for h, mk in zip(homes, marked))):
            break
        for c, home in zip(parts, homes):
            cols.setdefault(c.x0 if home is None else home, []).append(c)
        wrapped = wrapped or staggered
        prev, end = line, end + 1
    if not wrapped or len(cols) < 2:
        return None
    return end, [cols[x] for x in sorted(cols)]


def line_height(line: Line, s: float) -> float:
    """Generous estimate: some editors draw inline fractions at full size."""
    height = 1.15 * line.size
    for a in line.atoms:
        if a.kind == "frac":
            height = max(height, 2.5 * s)
        elif a.kind == "sys":
            height = max(height, 1.35 * s * max(2, len(a.parts["rows"])))
    return height


# ------------------------------------------------------------ paragraphs ---
def segments(line: Line, s: float) -> list[tuple]:
    # style = (bold, italic, underline, size relative to body, in half points at 12 pt)
    """('text', str, style) | ('math', [nodes]) | ('tab', x) in reading order."""
    segs: list[tuple] = []
    prev = None
    for a in attach_scripts(line.atoms):
        is_math = a.math or a.kind != "g"
        gap = a.x0 - prev.x1 if prev is not None else 0
        if prev is not None and gap > max(13.0, 1.15 * s):
            segs.append(("tab", a.x0))
        elif prev is not None and gap > 0.17 * s:
            if not (is_math and segs and segs[-1][0] == "math"):
                style = segs[-1][2] if segs and segs[-1][0] == "text" else (False, False, False, 0)
                segs.append(("text", " ", style))
        if is_math:
            if segs and segs[-1][0] == "math":
                segs[-1][1].append(a)
            else:
                segs.append(("math", [a]))
        else:
            off = a.size - s
            style = (a.bold, a.italic, a.underline, a.size if abs(off) > 0.3 else 0)
            if segs and segs[-1][0] == "text" and segs[-1][2] == style:
                segs[-1] = ("text", segs[-1][1] + a.text, style)
            else:
                segs.append(("text", a.text, style))
        prev = a
    return segs


def plain_text(line: Line, s: float) -> str:
    return "".join(x[1] if x[0] == "text" else " " for x in segments(line, s))


def first_word_width(line: Line, s: float) -> float:
    atoms = line.atoms
    end = atoms[0].x1
    for a in atoms[1:]:
        if a.x0 - end > 0.17 * s:
            break
        end = a.x1
    return end - atoms[0].x0


def is_wrap(prev: Line, cur: Line, s: float, right: float) -> bool:
    """True when `cur` is Word's soft wrap of the paragraph containing `prev`."""
    if cur.base - prev.base > 2.0 * s + max(0, cur.base - cur.top - s):
        return False
    before, after = segments(prev, s), segments(cur, s)
    if before[-1][0] == "math" and after[0][0] == "math" and before[-1][1][-1].text[-1:] in OPERATORS:
        return True  # an equation broken after an operator
    text = plain_text(cur, s)
    if MARKER.match(text) or any(x[0] == "tab" for x in segments(prev, s) + segments(cur, s)):
        return False
    if cur.x0 > prev.x0 + 40 or cur.x0 < prev.x0 - 40:
        return False
    # the first word of this line would not have fitted on the previous one
    return prev.x1 + 0.25 * s + first_word_width(cur, s) > right - 1.5


def paragraphs(lines: list[Line], s: float, right: float) -> list[list[Line]]:
    out: list[list[Line]] = []
    for ln in lines:
        if out and is_wrap(out[-1][-1], ln, s, right):
            out[-1].append(ln)
        else:
            out.append([ln])
    return out


def add_text(par, text: str, style, scale: float = 1.0):
    run = par.add_run(text)
    run.bold, run.italic, run.underline = (style[0] or None), (style[1] or None), (style[2] or None)
    if style[3]:
        run.font.size = Pt(round(style[3] * scale * 2) / 2)
    return run


class Writer:
    def __init__(self, width: float, height: float, s: float, left: float, right: float, top: float, bottom: float,
                 font: str = TEXT_FONT):
        self.s, self.left, self.right = s, left, right
        self.doc = Document()
        sec = self.doc.sections[0]
        sec.page_width, sec.page_height = Pt(width), Pt(height)
        sec.left_margin = Pt(left)
        sec.right_margin = Pt(max(width - right - 4, 18))  # slack against rounding re-wraps
        sec.top_margin, sec.bottom_margin = Pt(top), Pt(bottom)
        normal = self.doc.styles["Normal"]
        normal.font.name = font
        normal.font.size = Pt(round(s * 2) / 2)
        rfonts = normal.element.rPr.find(qn("w:rFonts"))
        rfonts.set(qn("w:eastAsia"), font)
        rfonts.set(qn("w:cs"), font)
        fmt = normal.paragraph_format
        fmt.space_before = fmt.space_after = Pt(0)
        fmt.line_spacing = 1.0
        self._small_fractions()

    def _small_fractions(self):
        settings = self.doc.settings.element
        props = settings.find(qn("m:mathPr"))
        if props is None:
            props = m("mathPr")
            settings.append(props)
        small = props.find(qn("m:smallFrac"))
        if small is None:
            small = m("smallFrac")
            before = [c for c in props if c.tag in (qn("m:mathFont"), qn("m:brkBin"), qn("m:brkBinSub"))]
            props.insert(len(before), small)
        small.set(qn("m:val"), "1")

    def emit(self, par, line: Line, prev: Line | None = None):
        """Append one visual line to a paragraph; `prev` is the line it wraps from."""
        found = segments(line, self.s)
        join = False
        if prev is not None:
            before = segments(prev, self.s)
            join = (before[-1][0] == "math" and found[0][0] == "math"
                    and before[-1][1][-1].text[-1:] in OPERATORS)
            if not join:
                add_text(par, " ", (False, False, False, 0))
        for seg in found:
            if seg[0] == "tab":
                par.paragraph_format.tab_stops.add_tab_stop(Pt(round(seg[1] - self.left, 1)))
                par.add_run("\t")
            elif seg[0] == "text":
                add_text(par, seg[1], seg[2], round(self.s * 2) / 2 / self.s)
            else:
                last = par._p[-1] if len(par._p) else None
                if join and seg is found[0] and last is not None and last.tag == qn("m:oMath"):
                    for el in math_elements(seg[1]):
                        last.append(el)
                else:
                    par._p.append(m("oMath", *math_elements(seg[1])))

    def table(self, columns: list[list[Line]]):
        """Borderless one-row table, column edges at the PDF positions."""
        edges = [min(c.x0 for c in col) for col in columns] + [self.right + 4]
        table = self.doc.add_table(rows=1, cols=len(columns))
        table.autofit = False
        props = table._tbl.tblPr
        margins = OxmlElement("w:tblCellMar")
        for side in ("left", "right"):
            el = OxmlElement(f"w:{side}")
            el.set(qn("w:w"), "0")
            el.set(qn("w:type"), "dxa")
            margins.append(el)
        indent = OxmlElement("w:tblInd")
        indent.set(qn("w:w"), str(round((edges[0] - self.left) * 20)))
        indent.set(qn("w:type"), "dxa")
        props.insert_element_before(indent, "w:tblBorders", "w:shd", "w:tblLayout", "w:tblCellMar", "w:tblLook")
        props.insert_element_before(margins, "w:tblLook")
        for i, (cell, col) in enumerate(zip(table.rows[0].cells, columns)):
            width = Pt(edges[i + 1] - edges[i])
            cell.width = table.columns[i].width = width
            par, previous = cell.paragraphs[0], None
            for n, chunk in enumerate(sorted(col, key=lambda c: c.base)):
                self.emit(par, chunk, previous)
                previous = chunk

    def blocks(self, lines: list[Line]):
        """Yield ('table', columns, lines) and ('par', lines) in reading order."""
        i, pending = 0, []
        while i < len(lines):
            found = option_block(lines, i, self.s)
            if found:
                for group in paragraphs(pending, self.s, self.right):
                    yield "par", group, None
                pending = []
                yield "table", lines[i:found[0]], found[1]
                i = found[0]
            else:
                pending.append(lines[i])
                i += 1
        for group in paragraphs(pending, self.s, self.right):
            yield "par", group, None

    def page(self, lines: list[Line], first_page: bool, pictures: list[Picture] = ()):
        """One PDF page = one Word page; pictures go between the lines they separated."""
        self.breaking = not first_page
        gaps, used = [], 0.0  # (paragraph format, space before) and estimated text height
        above: float | None = None   # bottom of the picture just written
        rest = list(lines)
        prev: Line | None = None
        for row in picture_rows(pictures):
            middle = (min(p.top for p in row) + max(p.bottom for p in row)) / 2
            before = [ln for ln in rest if ln.base < middle]
            rest = rest[len(before):]
            prev, height = self.text(before, prev, above, gaps)
            used += height
            floor = prev.bottom if prev is not None else above
            fmt, height = self.picture_row(row)
            if floor is not None:
                gaps.append((fmt, max(0.0, min(p.top for p in row) - floor - 2)))
            used += height
            prev, above = None, max(p.bottom for p in row)
        used += self.text(rest, prev, above, gaps)[1]
        self.fit(gaps, used)

    def paragraph(self):
        par = self.doc.add_paragraph()
        if self.breaking:
            par.paragraph_format.page_break_before = True
            self.breaking = False
        return par

    def picture_row(self, row: list[Picture]):
        """Pictures that sit side by side share one paragraph."""
        par = self.paragraph()
        fmt = par.paragraph_format
        start, end = row[0].x0, max(p.x1 for p in row)
        wide = sum(p.x1 - p.x0 for p in row)
        scale = min(1.0, (self.right + 4 - min(start, self.left)) / wide)
        if abs((start + end) / 2 - (self.left + self.right) / 2) < 8:
            par.alignment = WD_ALIGN_PARAGRAPH.CENTER
        else:
            fmt.left_indent = Pt(round(start - self.left, 1))
        for i, picture in enumerate(row):
            if i and picture.x0 - row[i - 1].x1 > 6:
                par.add_run(" ")
            run = par.add_run()
            run.add_picture(io.BytesIO(picture.png), width=Pt((picture.x1 - picture.x0) * scale))
            for inline in run._r.xpath(".//wp:inline"):
                for side in ("distT", "distB", "distL", "distR"):
                    inline.set(side, "0")   # LibreOffice pads the picture when these are absent
        return fmt, scale * max(p.bottom - p.top for p in row) + 2

    def text(self, lines: list[Line], prev: Line | None, above: float | None, gaps: list):
        """Write a run of lines; returns the last line and the height used."""
        s, used = self.s, 0.0
        for kind, group, columns in self.blocks(lines):
            head = group[0]
            if kind == "table":
                if self.breaking:
                    self.paragraph()
                self.table(columns)
                used += sum(line_height(ln, s) for ln in group)
                prev = group[-1]
                continue
            par = self.paragraph()
            fmt = par.paragraph_format
            if prev is not None:
                extra = max(0, head.base - head.top - 0.9 * s) + max(0, prev.bottom - prev.base - 0.25 * s)
                gaps.append((fmt, max(0, head.base - prev.base - 1.15 * s - extra)))
            elif above is not None:
                gaps.append((fmt, max(0, head.top - above - 0.3 * s)))
            used += sum(line_height(ln, s) for ln in group)
            prev = group[-1]

            centre = (head.x0 + head.x1) / 2
            tabbed = any(x[0] == "tab" for x in segments(head, s))
            centred = (len(group) == 1 and not tabbed and abs(centre - (self.left + self.right) / 2) < 8
                       and head.x0 - self.left > 40)
            if centred:
                par.alignment = WD_ALIGN_PARAGRAPH.CENTER
            elif tabbed:
                if head.x0 - self.left > 2:
                    fmt.tab_stops.add_tab_stop(Pt(round(head.x0 - self.left, 1)))
                    par.add_run("\t")
            else:
                indent = min(ln.x0 for ln in group) - self.left
                if indent > 2:
                    fmt.left_indent = Pt(round(indent, 1))
                if head.x0 - min(ln.x0 for ln in group) > 2:
                    fmt.first_line_indent = Pt(round(head.x0 - min(ln.x0 for ln in group), 1))
                if len(group) > 1 and all(ln.x1 > self.right - 3 for ln in group[:-1]):
                    par.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY

            for n, line in enumerate(group):
                self.emit(par, line, group[n - 1] if n else None)
        return prev, used

    def fit(self, gaps, used: float):
        """Apply the vertical gaps, shrinking them if the page would overflow."""
        sec = self.doc.sections[0]
        room = sec.page_height.pt - sec.top_margin.pt - sec.bottom_margin.pt - used
        total = sum(g for _, g in gaps)
        scale = 1.0 if total <= 0 else min(1.0, max(0.0, room / total))
        for fmt, gap in gaps:
            fmt.space_before = Pt(round(gap * scale, 1))

    def save(self, path: str):
        set_zoom(self.doc)
        self.doc.save(path)
