"""Split a TeX page into figures, tables, algorithms and paragraphs."""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

from . import structure
from .read import G, Page, Rule


@dataclass
class Line:
    atoms: list[G]
    base: float

    @property
    def x0(self):
        return min(a.x0 for a in self.atoms)

    @property
    def x1(self):
        return max(a.x1 for a in self.atoms)

    @property
    def top(self):
        return min(a.top for a in self.atoms)

    @property
    def bottom(self):
        return max(a.bottom for a in self.atoms)

    @property
    def size(self):
        big = [a.size for a in self.atoms if a.kind == "g"] or [a.size for a in self.atoms]
        return Counter(round(x, 1) for x in big).most_common(1)[0][0]


@dataclass
class Metrics:
    size: float       # body text size
    left: float       # text column
    right: float
    lead: float       # baseline to baseline


@dataclass
class Para:
    lines: list[Line]
    kind: str            # text | title | heading | display | centre | footnote | code
    left: float
    right: float
    level: int = 0
    rule_above: bool = False
    rule_below: bool = False


@dataclass
class Figure:
    x0: float
    top: float
    x1: float
    bottom: float


@dataclass
class Table:
    rows: list[list[tuple[int, int, list[G]]]]   # (first column, span, atoms)
    columns: list[tuple[float, float]]
    ruled: set[int]                                # rows with a rule above
    top: float
    bottom: float


@dataclass
class Beside:
    """A figure with text flowing next to it."""

    figure: Figure
    under: list          # blocks under the figure (its caption)
    side: list           # blocks in the other column
    split: float
    figure_first: bool


# ------------------------------------------------------------------ lines ---
def cluster(items: list[G], s: float) -> list[Line]:
    """Full-size glyphs make the baselines; small ones join the line they touch."""
    main = sorted((i for i in items if i.kind != "g" or i.size >= 0.88 * s), key=lambda i: i.base)
    lines: list[Line] = []
    for a in main:
        if lines and a.base - lines[-1].base <= 3.0:
            lines[-1].atoms.append(a)
        else:
            lines.append(Line([a], a.base))
    for line in lines:
        bases = sorted(a.base for a in line.atoms if a.kind == "g") or sorted(a.base for a in line.atoms)
        line.base = bases[len(bases) // 2]
    rest = sorted(without_ids(items, main), key=lambda i: i.x0)
    changed = True
    while changed and rest:
        changed = False
        for item in list(rest):
            near = [ln for ln in lines if -0.75 * s <= item.base - ln.base <= 0.55 * s
                    and any(max(a.x0 - item.x1, item.x0 - a.x1) < 0.9 * s for a in ln.atoms)]
            if near:
                min(near, key=lambda ln: abs(item.base - ln.base)).atoms.append(item)
                rest.remove(item)
                changed = True
    # what is left is text of a smaller size (footnotes): cluster it at its own size
    small = cluster(rest, max(i.size for i in rest)) if rest else []
    for line in lines:
        line.atoms.sort(key=lambda a: a.x0)
    return sorted(lines + small, key=lambda ln: ln.base)


def without_ids(items, gone):
    ids = set(map(id, gone))
    return [i for i in items if id(i) not in ids]


def text_of(line: Line) -> str:
    out, prev = "", None
    for a in line.atoms:
        if prev is not None and a.x0 - prev.x1 > 0.2 * a.size:
            out += " "
        out += a.text or "§"
        prev = a
    return out


def metrics(pages: list[Page]) -> Metrics:
    sizes = Counter(round(g.size, 1) for p in pages for g in p.glyphs)
    s = sizes.most_common(1)[0][0] if sizes else 10.0
    lefts, rights, leads = Counter(), Counter(), Counter()
    for p in pages:
        lines = cluster([g for g in p.glyphs if not g.role], s)
        for prev, line in zip([None, *lines], lines):
            if len(line.atoms) > 30:
                lefts[round(line.x0)] += 1
                rights[round(line.x1)] += 1
                if prev is not None and len(prev.atoms) > 30 and 0.9 * s < line.base - prev.base < 1.7 * s:
                    leads[round(line.base - prev.base, 1)] += 1
    left = lefts.most_common(1)[0][0] if lefts else 72.0
    right = rights.most_common(1)[0][0] if rights else pages[0].width - 72.0
    return Metrics(s, left, right, leads.most_common(1)[0][0] if leads else 1.2 * s)


# ---------------------------------------------------------------- figures ---
def _gap(a, b) -> tuple[float, float]:
    return max(b[0] - a[2], a[0] - b[2]), max(b[1] - a[3], a[1] - b[3])


def _merge(boxes: list[tuple]) -> list[tuple]:
    boxes = list(boxes)
    merged = True
    while merged:
        merged = False
        for i in range(len(boxes)):
            for j in range(len(boxes) - 1, i, -1):
                a, b = boxes[i], boxes[j]
                dx, dy = _gap(a, b)
                side_by_side = dy < -0.5 * min(a[3] - a[1], b[3] - b[1]) and dx < 30
                if (dx < 12 and dy < 12) or side_by_side:
                    boxes[i] = (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))
                    del boxes[j]
                    merged = True
    return boxes


def figures(page: Page, s: float) -> list[Figure]:
    """Drawing areas, grown to take in their labels."""
    boxes = _merge(page.boxes)
    boxes = [b for b in boxes if b[2] - b[0] > 25 and b[3] - b[1] > 15]
    grown = True
    while grown and boxes:
        grown = False
        for i, b in enumerate(boxes):
            for g in page.foreign:
                if (b[0] - 25 < g.cx < b[2] + 25 and b[1] - 25 < (g.top + g.bottom) / 2 < b[3] + 25
                        and not (g.x0 >= b[0] and g.x1 <= b[2] and g.top >= b[1] and g.bottom <= b[3])):
                    b = (min(b[0], g.x0), min(b[1], g.top), max(b[2], g.x1), max(b[3], g.bottom))
                    boxes[i], grown = b, True
        boxes = _merge(boxes)
    return [Figure(*b) for b in sorted(boxes, key=lambda b: b[1])]


def inside(fig: Figure, x: float, y: float, margin: float = 3.0) -> bool:
    return fig.x0 - margin <= x <= fig.x1 + margin and fig.top - margin <= y <= fig.bottom + margin


# ----------------------------------------------------- tables / algorithms ---
def ruled_regions(page: Page, rules: list[Rule], nodes: list[G]) -> list[tuple[list[Rule], bool]]:
    """Groups of three or more long rules with the same ends: (rules, is_algorithm)."""
    groups: list[list[Rule]] = []
    for r in sorted((r for r in rules if r.x1 - r.x0 > 140), key=lambda r: r.y):
        home = next((g for g in groups if abs(g[0].x0 - r.x0) < 3 and abs(g[0].x1 - r.x1) < 3), None)
        (home.append(r) if home else groups.append([r]))
    found = []
    for g in groups:
        if len(g) < 3:
            continue
        top, bottom = g[0].y, g[-1].y
        within = [n for n in nodes if top < n.base < bottom and g[0].x0 - 2 <= n.x0 <= g[0].x1]
        first = "".join(n.text for n in sorted((n for n in within if n.base < g[1].y), key=lambda n: n.x0))
        bars = [v for v in page.vrules if top < v.y0 < bottom and g[0].x0 < v.x < g[0].x1 and v.y1 - v.y0 > 5]
        found.append((g, first.startswith("Algorithm") or bool(bars)))
    return found


def table(rules: list[Rule], nodes: list[G], s: float) -> Table:
    lines = cluster(nodes, s)
    rows = []
    for line in lines:
        cells: list[list[G]] = []
        for a in line.atoms:
            if cells and a.x0 - max(x.x1 for x in cells[-1]) <= 0.55 * s:
                cells[-1].append(a)
            else:
                cells.append([a])
        rows.append(cells)
    most = max(len(r) for r in rows)
    spans = sorted((min(a.x0 for a in c), max(a.x1 for a in c))
                   for r in rows if len(r) >= max(2, round(0.7 * most)) for c in r)
    columns: list[tuple[float, float]] = []
    for x0, x1 in spans:
        if columns and x0 <= columns[-1][1]:
            columns[-1] = (columns[-1][0], max(columns[-1][1], x1))
        else:
            columns.append((x0, x1))
    columns = columns or [(rules[0].x0, rules[0].x1)]
    out = []
    for cells in rows:
        row, taken = [], 0
        for cell in cells:
            x0, x1 = min(a.x0 for a in cell), max(a.x1 for a in cell)
            hit = [i for i, (c0, c1) in enumerate(columns) if x1 > c0 and x0 < c1]
            if not hit:
                hit = [min(range(len(columns)), key=lambda i: abs((x0 + x1) / 2 - sum(columns[i]) / 2))]
            first, last = max(hit[0], taken), max(hit[-1], taken)
            if first >= len(columns):
                row[-1][2].extend(cell)
                continue
            row.append((first, last - first + 1, list(cell)))
            taken = last + 1
        out.append(row)
    ruled = {next((i for i, ln in enumerate(lines) if ln.base > r.y), len(lines)) for r in rules}
    return Table(out, columns, ruled, rules[0].y, rules[-1].y)


# ------------------------------------------------------------- paragraphs ---
BULLET = re.compile(r"^([•∗–‣◦]|\(?\d{1,2}[.)])(\s|$)")
SECTION = re.compile(r"^([A-Z]|\d{1,2})(\.\d{1,2})*\s")


def classify(line: Line, m: Metrics, left: float, right: float) -> tuple[str, int]:
    s = m.size
    glyphs = [a for a in line.atoms if a.kind == "g"]
    words = [a for a in glyphs if not a.math and a.text.isalnum()]
    bold = bool(words) and sum(a.bold for a in words) >= 0.95 * len(words)
    text = text_of(line)
    if line.size >= 1.45 * s:
        return "title", 0
    if bold and len(text) < 110 and (line.size >= 1.12 * s or (SECTION.match(text) and line.x0 - left < 3)):
        number = SECTION.match(text)
        depth = len(number[0].strip().split(".")) if number else 1
        return "heading", min(depth, 3)
    centred = abs((line.x0 + line.x1) / 2 - (left + right) / 2) < 5 and line.x0 > left + 20 and line.x1 < right - 20
    structured = any(a.kind in ("frac", "nary", "cases", "limlow", "rad") for a in line.atoms)
    mathy = sum(a.math or a.kind != "g" for a in line.atoms) / len(line.atoms)
    plain_words = len(re.findall(r"[A-Za-z]{3,}", text))
    if (line.x0 > left + 22 and line.x1 < right - 8 and plain_words <= 14
            and (structured or mathy >= 0.3 or (centred and "=" in text))):
        return "display", 0
    return ("centre" if centred else "text"), 0


def paragraphs(lines: list[Line], m: Metrics, left: float, right: float) -> list[Para]:
    out: list[Para] = []
    for line in lines:
        kind, level = classify(line, m, left, right)
        cur = out[-1] if out else None
        if cur is not None and _continues(cur, line, kind, m, left, right):
            cur.lines.append(line)
            continue
        out.append(Para([line], kind, left, right, level))
    return out


def _continues(para: Para, line: Line, kind: str, m: Metrics, left: float, right: float) -> bool:
    first, prev = para.lines[0], para.lines[-1]
    s = m.size
    extra = max(0.0, line.base - line.top - 0.8 * s) + max(0.0, prev.bottom - prev.base - 0.3 * s)
    if line.base - prev.base > 1.2 * m.lead + extra or line.base <= prev.base:
        return False
    if para.kind in ("title", "heading"):
        return kind == para.kind and abs(line.size - first.size) < 0.6
    if kind in ("title", "heading") or para.kind == "display" or abs(line.size - first.size) > 0.7:
        return False
    text = text_of(line)
    if BULLET.match(text) and line.x0 <= first.x0 + 3:
        return False
    cont = para.lines[1].x0 if len(para.lines) > 1 else None
    bullet = BULLET.match(text_of(first))
    if bullet:
        hang = first.x0 + 6 <= line.x0 <= first.x0 + 2.6 * s
        return (abs(line.x0 - cont) < 3) if cont is not None else hang
    # reference lists hang by about one em; paragraph indents are wider
    hanging = 0.6 * s <= line.x0 - first.x0 <= 1.25 * s and abs(first.x0 - left) < 3
    if hanging and (cont is None or abs(line.x0 - cont) < 3):
        return True
    if kind == "display" or kind == "centre" and para.kind == "centre" and len(para.lines) == 1 and prev.x1 < right - 40:
        return False
    if cont is None:
        if line.x0 > first.x0 + 3:
            return False
    elif abs(line.x0 - cont) > 3:
        return False
    indent = max(0.0, line.x0 - left)
    full = prev.x1 >= right - 7 or prev.x1 >= right - indent - 7
    return full and para.kind in ("text", "centre", "footnote")


# ------------------------------------------------------------------- page ---
def analyse(page: Page, m: Metrics) -> tuple[list, bool]:
    """Blocks of one page in reading order, and whether it carried a page number."""
    s = m.size
    figs = figures(page, s)
    glyphs = [g for g in page.glyphs if not any(inside(f, g.cx, (g.top + g.bottom) / 2) for f in figs)]
    rules = [r for r in page.rules if not any(inside(f, (r.x0 + r.x1) / 2, r.y) for f in figs)]
    vrules = [v for v in page.vrules if not any(inside(f, v.x, (v.y0 + v.y1) / 2) for f in figs)]

    number = [g for g in glyphs if g.base > page.height - 80 and g.text.isdigit()]
    low = max((g.base for g in glyphs), default=0)
    number = [g for g in number if low - g.base < 2]
    others = [g for g in glyphs if low - g.base < 2 and not g.text.isdigit()]
    numbered = bool(number) and not others and abs((min(g.x0 for g in number) + max(g.x1 for g in number)) / 2
                                                   - page.width / 2) < 20
    if numbered:
        glyphs = without_ids(glyphs, number)

    nodes: list[G] = list(glyphs)
    placed: list[tuple[float, object]] = []   # (vertical position, block)

    for group_, algorithm in ruled_regions(page, rules, nodes):
        top, bottom, x0, x1 = group_[0].y, group_[-1].y, group_[0].x0, group_[0].x1
        within = [n for n in nodes if top < n.base < bottom and x0 - 3 <= n.cx <= x1 + 3]
        if not within:
            continue
        rules = without_ids(rules, group_)
        nodes = without_ids(nodes, within)
        inner = [r for r in rules if top < r.y < bottom and x0 <= r.x0 and r.x1 <= x1]
        rules = without_ids(rules, inner)
        within, _ = structure.build(within, inner, vrules, s)
        if algorithm:
            code = [Para([ln], "code", x0, x1) for ln in cluster(within, s)]
            for para in code:
                base, above = para.lines[0].base, [r.y for r in group_[:-1] if r.y < para.lines[0].base]
                para.rule_above = bool(above) and not any(above[-1] < c.lines[0].base < base for c in code)
            code[-1].rule_below = True
            placed += [(p.lines[0].base, p) for p in code]
        else:
            placed.append((top, table(group_, within, s)))

    foot = next((r for r in rules if abs(r.x0 - m.left) < 3 and 60 < r.x1 - r.x0 < 260 and r.y > 0.55 * page.height
                 and all(g.size < 0.95 * s for g in nodes if g.base > r.y + 2)
                 and any(g.base > r.y for g in nodes)), None)
    footnotes: list[G] = []
    if foot is not None:
        rules = without_ids(rules, [foot])
        footnotes = [n for n in nodes if n.base > foot.y + 1]
        nodes = without_ids(nodes, footnotes)

    nodes, _ = structure.build(nodes, rules, vrules, s)

    for fig in figs:
        side = [n for n in nodes if fig.top - 2 < n.base < fig.bottom and (n.x0 > fig.x1 + 4 or n.x1 < fig.x0 - 4)
                and n.size > 0.7 * s]
        if len(side) < 20 or fig.x1 - fig.x0 > 0.65 * (m.right - m.left):
            placed.append((fig.top, fig))
            continue
        figure_first = sum(n.x0 > fig.x1 for n in side) >= sum(n.x1 < fig.x0 for n in side)
        split = min(n.x0 for n in side if n.x0 > fig.x1) - 2 if figure_first else fig.x0 - 2

        def own_side(n):
            return (n.cx < split) == figure_first

        end = page.height
        for ln in cluster([n for n in nodes if n.base > fig.top + 2], s):
            across = any(a.x0 < split - 1 and a.x1 > split + 1 for a in ln.atoms) or any(
                own_side(a) != own_side(c) and c.x0 - a.x1 < 0.8 * s for a, c in zip(ln.atoms, ln.atoms[1:]))
            if across:
                end = ln.base - 2
                break
        under = cluster([n for n in nodes if own_side(n) and fig.bottom < n.base < end], s)
        caption = [a for ln in under for a in ln.atoms]
        beside = [n for n in nodes if not own_side(n) and fig.top - 4 < n.base < end]
        nodes = without_ids(nodes, caption + beside)
        column = (m.left, split - 6) if figure_first else (split + 6, m.right)
        other = (split + 2, m.right) if figure_first else (m.left, split - 2)
        placed.append((fig.top, Beside(fig, paragraphs(under, m, *column),
                                       paragraphs(cluster(beside, s), m, *other), split, figure_first)))

    anchors = sorted(y for y, b in placed if not (isinstance(b, Para)))
    pending: list[Line] = []

    def flush():
        for para in paragraphs(pending, m, m.left, m.right):
            placed.append((para.lines[0].base, para))
        pending.clear()

    for line in cluster(nodes, s):
        if anchors and line.base > anchors[0]:
            flush()
            while anchors and line.base > anchors[0]:
                anchors.pop(0)
        pending.append(line)
    flush()
    ordered = [b for _, b in sorted(placed, key=lambda p: p[0])]
    notes = paragraphs(cluster(footnotes, s), m, m.left, m.right)
    for i, para in enumerate(notes):
        para.kind, para.rule_above = "footnote", i == 0
    return ordered + notes, numbered
