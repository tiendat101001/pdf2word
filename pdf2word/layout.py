"""Turn positioned glyphs and rules into lines of text and 2-D math structures.

Node kinds
  g      one glyph
  frac   parts: num, den          (a rule with content above and below)
  rad    parts: body, deg         (radical sign touching the start of a rule)
  sys    parts: rows              (tall "{" with the rows it spans)
  script parts: base, sup, sub    (smaller glyphs raised or lowered)
  acc    parts: base, mark        (hat, bar or arrow over a letter)
"""
from __future__ import annotations

import unicodedata
from collections import Counter
from dataclasses import dataclass, field

from .pdfread import Glyph, Page, Rule


@dataclass
class Node:
    kind: str
    x0: float
    x1: float
    base: float
    size: float
    top: float
    bottom: float
    text: str = ""
    math: bool = True
    bold: bool = False
    italic: bool = False
    underline: bool = False
    parts: dict = field(default_factory=dict)

    @property
    def cx(self) -> float:
        return (self.x0 + self.x1) / 2


@dataclass
class Line:
    atoms: list[Node]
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
        return max(a.size for a in self.atoms)


def leaf(g: Glyph) -> Node:
    return Node("g", g.x0, g.x1, g.base, g.size, g.top, g.bottom, g.text, g.math, g.bold, g.italic)


def body_size(pages: list[Page]) -> float:
    count = Counter(round(g.size, 1) for p in pages for g in p.glyphs)
    return count.most_common(1)[0][0] if count else 12.0


def _group(kind: str, members: list[Node], base: float, size: float, **parts) -> Node:
    return Node(kind, min(m.x0 for m in members), max(m.x1 for m in members), base, size,
                min(m.top for m in members), max(m.bottom for m in members), parts=parts)


def _main_base(items: list[Node], fallback: float) -> float:
    if not items:
        return fallback
    big = max(i.size for i in items)
    bases = sorted(i.base for i in items if i.size >= 0.9 * big)
    return bases[len(bases) // 2]


def _touching(items: list[Node], near: float, s: float) -> list[Node]:
    """The line nearest the bar plus whatever its ink overlaps (scripts, nested parts)."""
    group = [i for i in items if abs(i.base - near) <= 0.45 * s]
    rest = [i for i in items if abs(i.base - near) > 0.45 * s]
    while rest:
        top, bottom = min(i.top for i in group), max(i.bottom for i in group)
        more = [i for i in rest if i.bottom > top + 0.5 and i.top < bottom - 0.5]
        if not more:
            break
        group += more
        rest = [i for i in rest if i not in more]
    return group


def _apply_rule(items: list[Node], rule: Rule, s: float) -> list[Node]:
    inside = [i for i in items if rule.x0 - 1 <= i.cx <= rule.x1 + 1]
    under_text = [i for i in inside if not i.math]
    inside = [i for i in inside if i.math]  # equation content is set in the math font

    # Radical: the sign ends where the overline starts.
    for sign in items:
        if sign.text == "√" and abs(sign.x1 - rule.x0) < 3 and abs(sign.top - rule.y) < 3.5:
            body = [i for i in inside if i is not sign and rule.y < i.base <= sign.bottom + 3]
            index = [i for i in items if i is not sign and i.math and i.size <= 0.86 * sign.size
                     and sign.x0 - 4 <= i.cx <= sign.x0 + 0.7 * (sign.x1 - sign.x0)
                     and rule.y - 0.6 * s < i.base < sign.base - 1]
            if not body:
                continue
            node = _group("rad", [sign, *body, *index], _main_base(body, sign.base), s,
                          body=body, deg=index)
            used = {id(sign), *map(id, body), *map(id, index)}
            return [i for i in items if id(i) not in used] + [node]

    above = [i for i in inside if i.base < rule.y and i.bottom <= rule.y + 2 and rule.y - i.base < 2.2 * s]
    below = [i for i in inside if i.base > rule.y and i.top >= rule.y - 2 and i.base - rule.y < 2.6 * s]
    if above:
        near = max(i.base for i in above)
        above = _touching(above, near, s) if rule.y - near <= 0.8 * s else []
    if below:
        near = min(i.base for i in below)
        below = _touching(below, near, s) if near - rule.y <= 1.35 * s else []

    if above and below:
        node = _group("frac", above + below, rule.y + 0.28 * s, s, num=above, den=below)
        node.x0, node.x1 = min(node.x0, rule.x0), max(node.x1, rule.x1)
        used = set(map(id, above + below))
        return [i for i in items if id(i) not in used] + [node]
    for i in under_text:  # a rule just under ordinary text is an underline
        if 0 < rule.y - i.base < 0.35 * s:
            i.underline = True
    return items


def _apply_braces(items: list[Node], s: float) -> list[Node]:
    braces = [i for i in items if i.text == "{" and i.bottom - i.top > 1.6 * s]
    for brace in sorted(braces, key=lambda b: b.x0):
        span = sorted((i for i in items
                       if i is not brace and i.x0 >= brace.x1 - 1 and brace.top < i.base <= brace.bottom + 3),
                      key=lambda i: i.x0)
        members, right = [], brace.x1
        for i in span:
            if i.x0 - right > 2.5 * s or not i.math:
                break
            members.append(i)
            right = max(right, i.x1)
        if not members:
            continue
        rows = [ln.atoms for ln in cluster_lines(members, s)]
        node = _group("sys", [brace, *members], brace.base, s, rows=rows)
        used = {id(brace), *map(id, members)}
        items = [i for i in items if id(i) not in used] + [node]
    return items


def cluster_lines(items: list[Node], s: float) -> list[Line]:
    """Group by baseline; small raised/lowered glyphs join the nearest line."""
    if not items:
        return []
    biggest = max(i.size for i in items)
    anchors = sorted((i for i in items if i.kind != "g" or i.size >= 0.85 * biggest), key=lambda i: i.base)
    lines: list[Line] = []
    for a in anchors:
        if lines and a.base - lines[-1].base <= 3.8:
            lines[-1].atoms.append(a)
        else:
            lines.append(Line([a], a.base))
    for line in lines:
        line.base = _main_base(line.atoms, line.base)
    anchored = set(map(id, anchors))
    for i in items:
        if id(i) in anchored:
            continue
        near = [ln for ln in lines if -0.75 * s <= i.base - ln.base <= 0.5 * s]
        if near:
            best = min(near, key=lambda ln: min(max(a.x0 - i.x1, i.x0 - a.x1, 0) for a in ln.atoms) * 4
                       + abs(i.base - ln.base))
            best.atoms.append(i)
        else:
            lines.append(Line([i], i.base))
    for line in lines:
        line.atoms.sort(key=lambda a: a.x0)
    return sorted(lines, key=lambda ln: ln.base)


def attach_scripts(atoms: list[Node]) -> list[Node]:
    """Fold superscripts/subscripts into the atom they follow."""
    out: list[Node] = []
    for a in sorted(atoms, key=lambda n: n.x0):
        prev = out[-1] if out else None
        if prev is not None and a.kind == "g" and a.x0 - prev.x1 < 0.25 * prev.size:
            ref = prev.parts["base"] if prev.kind == "script" else prev
            rise = ref.base - a.base
            if a.size < 0.85 * ref.size and (rise > 2 or rise < -1.2):
                slot = "sup" if rise > 0 else "sub"
                if prev.kind != "script":
                    prev = Node("script", prev.x0, prev.x1, prev.base, prev.size, prev.top, prev.bottom,
                                math=True, parts={"base": prev, "sup": [], "sub": []})
                    out[-1] = prev
                prev.parts[slot].append(a)
                prev.x1, prev.top, prev.bottom = max(prev.x1, a.x1), min(prev.top, a.top), max(prev.bottom, a.bottom)
                continue
        out.append(a)
    return out


def apply_accents(items: list[Node]) -> list[Node]:
    """Equation accents are drawn as their own combining glyph above the letter."""
    for mark in [i for i in items if i.math and len(i.text) == 1 and unicodedata.combining(i.text)]:
        under = [i for i in items if i is not mark and i.kind == "g" and i.text[:1].isalpha()
                 and i.x0 - 1 <= mark.cx <= i.x1 + 2 and -1 <= i.top - mark.bottom < 0.6 * i.size]
        if not under:
            continue
        base = min(under, key=lambda i: abs(i.cx - mark.cx))
        node = _group("acc", [base, mark], base.base, base.size, letter=base, mark=mark.text)
        node.text = base.text
        items = [node if i is base else i for i in items if i is not mark]
    return items


def page_lines(page: Page, s: float) -> list[Line]:
    items = []
    for g in page.glyphs:
        if g.text == "\u2b1a":  # dotted box of an empty equation base: keep only its width
            prev = items[-1] if items else None
            if prev is not None and abs(prev.base - g.base) < 2 and g.x0 - prev.x1 < 2:
                prev.x1 = g.x1
            continue
        items.append(leaf(g))
    items = apply_accents(items)
    for rule in sorted(page.rules, key=lambda r: r.x1 - r.x0):  # innermost first
        items = _apply_rule(items, rule, s)
    items = _apply_braces(items, s)
    return cluster_lines(items, s)
