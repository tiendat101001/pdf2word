"""Turn TeX glyphs and rules into 2-D math structures.

Node kinds added here:
  frac    parts: num, den
  rad     parts: body, deg
  nary    parts: sup, sub          (sum/product with limits above and below)
  limlow  parts: body, sub         ("max" with a condition underneath)
  cases   parts: rows              (tall "{" with the rows it spans)
  script  parts: base, sup, sub
  paren   parts: body              (tall delimiter pair)
"""
from __future__ import annotations

import unicodedata

from .read import G, Rule, VRule

LIMIT_WORDS = ("max", "min", "lim", "sup", "inf", "argmax", "argmin")


def group(kind: str, members: list[G], base: float, size: float, **parts) -> G:
    return G(kind, min(m.x0 for m in members), max(m.x1 for m in members), base, size,
             min(m.top for m in members), max(m.bottom for m in members), math=True, parts=parts)


def without(nodes: list[G], gone: list[G]) -> list[G]:
    ids = set(map(id, gone))
    return [n for n in nodes if id(n) not in ids]


# ------------------------------------------------------------- composites ---
def compose(nodes: list[G]) -> list[G]:
    """Accents, negation slashes and the two halves of a mapsto arrow."""
    used: list[G] = []
    for slash in [n for n in nodes if n.text == "/"]:   # \notin is "∈" struck through
        host = next((n for n in nodes if n.text == "∈" and abs(n.base - slash.base) < 1
                     and abs(n.cx - slash.cx) < 2.5), None)
        if host is not None:
            host.text = "∉"
            used.append(slash)
    nodes = without(nodes, used)
    used = []
    for mark in [n for n in nodes if n.role in ("accent", "neg", "mapsto")]:
        near = [n for n in nodes if n is not mark and n.kind == "g" and not n.role in ("accent", "neg", "mapsto")
                and abs(n.base - mark.base) < 0.55 * mark.size]
        if mark.role == "accent":
            near = [n for n in near if n.x0 - 1.5 <= mark.cx <= n.x1 + 1.5 and n.text[:1].isalpha()]
        else:
            near = [n for n in near if -2 <= n.x0 - mark.x0 <= 0.5 * mark.size]
        if not near:
            continue
        target = min(near, key=lambda n: abs(n.cx - mark.cx) if mark.role == "accent" else abs(n.x0 - mark.x0))
        if mark.role == "mapsto":
            target.text = "↦"
        else:
            letter = {"ı": "i", "ȷ": "j"}.get(target.text, target.text)
            target.text = unicodedata.normalize("NFC", letter + mark.text)
        target.x0 = min(target.x0, mark.x0)
        used.append(mark)
    return [n for n in without(nodes, used) if n.role not in ("accent", "neg", "mapsto")]


def underscores(nodes: list[G], rules: list[Rule]) -> tuple[list[G], list[Rule]]:
    """TeX draws "\\_" as a short rule on the baseline."""
    left = []
    for r in rules:
        host = None
        if 2.0 <= r.x1 - r.x0 <= 5.5:
            covered = any(r.x0 - 0.5 <= n.cx <= r.x1 + 0.5 and 0 <= r.y - n.bottom < 4 for n in nodes)
            host = None if covered else next((n for n in nodes if -0.8 <= r.x0 - n.x1 <= 1.6
                                              and -1.0 <= r.y - n.base <= 1.6), None)
        if host is None:
            left.append(r)
        else:
            nodes.append(G("g", r.x0, r.x1, host.base, host.size, host.base - 1, host.base + 1, "_",
                           mono=host.mono, bold=host.bold, italic=host.italic, color=host.color))
    return nodes, left


def boxes_qed(nodes: list[G], rules: list[Rule], vrules: list[VRule], s: float):
    """The end-of-proof square is drawn as four short rules."""
    small = sorted((r for r in rules if 3.5 <= r.x1 - r.x0 <= 10), key=lambda r: r.y)
    used: list[Rule] = []
    for i, top in enumerate(small):
        for bottom in small[i + 1:]:
            w = top.x1 - top.x0
            if (top not in used and bottom not in used and abs(top.x0 - bottom.x0) < 1
                    and abs(top.x1 - bottom.x1) < 1 and abs((bottom.y - top.y) - w) < 2
                    and any(abs(v.x - top.x0) < 1.5 and abs(v.y0 - top.y) < 2 for v in vrules)):
                nodes.append(G("g", top.x0, top.x1, bottom.y, s, top.y, bottom.y, "□", math=False))
                used += [top, bottom]
    return nodes, [r for r in rules if r not in used]


def join_pieces(nodes: list[G]) -> list[G]:
    """Stack the segments of an extensible brace or bracket into one glyph."""
    pieces = sorted((n for n in nodes if n.role == "piece"), key=lambda n: (round(n.x0), n.top))
    merged: list[list[G]] = []
    for p in pieces:
        if merged and abs(merged[-1][-1].x0 - p.x0) < 3 and p.top - merged[-1][-1].bottom < 4:
            merged[-1].append(p)
        else:
            merged.append([p])
    for stack in merged:
        text = max((p.text for p in stack), key=[p.text for p in stack].count)
        whole = group("g", stack, 0, max(p.size for p in stack))
        whole.text, whole.role, whole.big, whole.math = text, "delim", True, True
        nodes = without(nodes, stack) + [whole]
    return nodes


def set_axis(nodes: list[G], s: float) -> None:
    """Extension glyphs hang from their baseline; put them on the text baseline instead."""
    for n in nodes:
        if n.role in ("op", "radical") or (n.role == "delim" and n.big):
            n.base = (n.top + n.bottom) / 2 + 0.25 * s


# ----------------------------------------------------------------- limits ---
def _stack(nodes: list[G], lo: float, hi: float, fits) -> list[G]:
    """Small glyphs passing `fits` that form one run touching the span lo..hi."""
    candidates = sorted((n for n in nodes if fits(n)), key=lambda n: n.x0)
    chosen = [n for n in candidates if n.x1 > lo and n.x0 < hi]
    grew = bool(chosen)
    while grew:
        more = [n for n in candidates if n not in chosen
                and any(max(c.x0 - n.x1, n.x0 - c.x1) < 3 and abs(c.base - n.base) < 3.5 for c in chosen)]
        chosen += more
        grew = bool(more)
    return chosen


def big_operators(nodes: list[G], s: float) -> list[G]:
    for op in sorted((n for n in nodes if n.role == "op" and n.big), key=lambda n: n.x0):
        def small(n, op=op):
            return n is not op and n.size < 0.9 * s and abs(n.cx - op.cx) < 45

        sup = _stack(nodes, op.x0, op.x1, lambda n: small(n) and n.bottom <= op.top + 1.5
                     and op.top - n.bottom < 0.8 * s)
        sub = _stack(nodes, op.x0, op.x1, lambda n: small(n) and n.top >= op.bottom - 1.5
                     and n.top - op.bottom < 0.9 * s)
        if sup or sub:
            node = group("nary", [op, *sup, *sub], op.base, op.size, sup=sup, sub=sub)
            node.text = op.text
            nodes = without(nodes, [op, *sup, *sub]) + [node]
    return nodes


def limit_words(nodes: list[G], s: float) -> list[G]:
    letters = sorted((n for n in nodes if n.kind == "g" and not n.math and n.text.isalpha() and n.size >= 0.6 * s),
                     key=lambda n: (round(n.base), n.x0))
    runs: list[list[G]] = []
    for n in letters:
        if runs and abs(runs[-1][-1].base - n.base) < 1 and -1 < n.x0 - runs[-1][-1].x1 < 0.12 * s:
            runs[-1].append(n)
        else:
            runs.append([n])
    for run in runs:
        word = "".join(n.text for n in run)
        if word not in LIMIT_WORDS:
            continue
        x0, x1, bottom, size = run[0].x0, run[-1].x1, max(n.bottom for n in run), run[0].size
        sub = _stack(nodes, x0, x1, lambda n: n.size < 0.85 * size and n.base - run[0].base > 0.5 * size
                     and n.top - bottom < 0.8 * s and abs(n.cx - (x0 + x1) / 2) < 45)
        # a plain subscript starts after the word; a limit is centred under it
        if sub and min(n.x0 for n in sub) < x1 - 0.5 * size:
            node = group("limlow", [*run, *sub], run[0].base, size, body=run, sub=sub)
            node.text = word
            nodes = without(nodes, [*run, *sub]) + [node]
    return nodes


# -------------------------------------------------------- roots and bars ---
def radicals(nodes: list[G], rules: list[Rule], s: float) -> tuple[list[G], list[Rule]]:
    for sign in sorted((n for n in nodes if n.role == "radical"), key=lambda n: n.bottom - n.top):
        bar = next((r for r in rules if abs(r.x0 - sign.x1) < 2 and abs(r.y - sign.top) < 2), None)
        if bar is None:
            continue
        body = [n for n in nodes if n is not sign and bar.x0 - 0.5 <= n.cx <= bar.x1 + 0.5
                and bar.y - 1 < n.top and n.base <= sign.bottom + 3]
        if not body:
            continue
        index = [n for n in nodes if n is not sign and n not in body and n.size < 0.8 * s
                 and sign.x0 - 4 <= n.cx <= sign.x0 + 0.6 * (sign.x1 - sign.x0) and n.base < sign.base - 2]
        node = group("rad", [sign, *body, *index], body[0].base, sign.size, body=body, deg=index)
        node.top, node.x1 = min(node.top, bar.y), max(node.x1, bar.x1)
        nodes = without(nodes, [sign, *body, *index]) + [node]
        rules = [r for r in rules if r is not bar]
    return nodes, rules


def _grow(seed: list[G], pool: list[G]) -> list[G]:
    found = list(seed)
    rest = without(pool, found)
    while rest:
        more = [n for n in rest if any(
            (n.bottom > m.top + 0.3 and n.top < m.bottom - 0.3 and max(m.x0 - n.x1, n.x0 - m.x1) < 1.2 * m.size)
            or abs(n.base - m.base) < 0.8 for m in found)]
        if not more:
            break
        found += more
        rest = without(rest, more)
    return found


def fractions(nodes: list[G], rules: list[Rule], s: float) -> tuple[list[G], list[Rule]]:
    left: list[Rule] = []
    for r in sorted(rules, key=lambda r: r.x1 - r.x0):   # innermost first
        inside = [n for n in nodes if r.x0 - 0.8 <= n.cx <= r.x1 + 0.8]
        above = [n for n in inside if (n.top + n.bottom) / 2 < r.y and n.bottom <= r.y + 1.5 and r.y - n.base < 3 * s]
        below = [n for n in inside if (n.top + n.bottom) / 2 > r.y and n.top >= r.y - 1.5 and n.base - r.y < 3.5 * s]
        num = [n for n in above if r.y - n.bottom < 0.55 * s]
        den = [n for n in below if n.top - r.y < 0.55 * s]
        if num and den:
            num, den = _grow(num, above), _grow(den, below)
            if all(n.x0 >= r.x0 - 2 and n.x1 <= r.x1 + 2 for n in num + den):
                size = max(n.size for n in num + den)
                node = group("frac", num + den, r.y + 0.25 * s, size, num=num, den=den)
                node.x0, node.x1 = r.x0, r.x1
                nodes = without(nodes, num + den) + [node]
                continue
        left.append(r)
    return nodes, left


def cases(nodes: list[G], s: float) -> list[G]:
    braces = [n for n in nodes if n.role == "delim" and n.text == "{" and n.bottom - n.top > 1.9 * s]
    for brace in sorted(braces, key=lambda n: n.x0):
        tall = [n for n in nodes if n.role == "delim" and n.text == "}" and n.x0 > brace.x1
                and abs((n.bottom - n.top) - (brace.bottom - brace.top)) < 3 and abs(n.top - brace.top) < 3]
        if tall:
            continue
        span = sorted((n for n in nodes if n is not brace and n.x0 >= brace.x1 - 1
                       and brace.top - 2 < (n.top + n.bottom) / 2 < brace.bottom + 2), key=lambda n: n.x0)
        members, right = [], brace.x1
        for n in span:
            if n.x0 - right > 6 * s:
                break
            members.append(n)
            right = max(right, n.x1)
        big = [n for n in members if n.kind != "g" or n.size >= 0.85 * s]
        if not members or not big:
            continue
        bases: list[float] = []
        for n in sorted(big, key=lambda n: n.base):
            if not bases or n.base - bases[-1] > 0.7 * s:
                bases.append(n.base)
        rows: list[list[G]] = [[] for _ in bases]
        for n in members:
            rows[min(range(len(bases)), key=lambda i: abs(n.base - bases[i]))].append(n)
        rows = [sorted(row, key=lambda n: n.x0) for row in rows]
        node = group("cases", [brace, *members], brace.base, s, rows=rows)
        nodes = without(nodes, [brace, *members]) + [node]
    return nodes


def build(nodes: list[G], rules: list[Rule], vrules: list[VRule], s: float) -> tuple[list[G], list[Rule]]:
    nodes, rules = underscores(nodes, rules)
    nodes, rules = boxes_qed(nodes, rules, vrules, s)
    nodes = join_pieces(compose(nodes))
    set_axis(nodes, s)
    nodes = limit_words(big_operators(nodes, s), s)
    nodes, rules = radicals(nodes, rules, s)
    nodes, rules = fractions(nodes, rules, s)
    nodes = cases(nodes, s)
    return nodes, rules


# ----------------------------------------------------- inside one sequence ---
def attach_scripts(atoms: list[G]) -> list[G]:
    out: list[G] = []
    for a in sorted(atoms, key=lambda n: n.x0):
        prev = out[-1] if out else None
        if prev is not None and a.x0 - prev.x1 < 0.3 * prev.size:
            ref = prev.parts["base"] if prev.kind == "script" else prev
            rise = ref.base - a.base
            tall = ref.kind in ("paren", "frac") or (ref.role == "delim" and ref.big)
            if tall:  # measure from the middle of a tall bracket
                rise = (ref.top + ref.bottom) / 2 - (a.top + a.bottom) / 2
            if a.size < 0.86 * ref.size and (rise > 1.2 or rise < -0.7) and a.x0 > ref.x0 + 0.5:
                slot = "sup" if rise > 0 else "sub"
                if prev.kind != "script":
                    prev = G("script", prev.x0, prev.x1, prev.base, prev.size, prev.top, prev.bottom,
                             math=prev.math, parts={"base": prev, "sup": [], "sub": []})
                    out[-1] = prev
                prev.parts[slot].append(a)
                prev.x1, prev.top, prev.bottom = max(prev.x1, a.x1), min(prev.top, a.top), max(prev.bottom, a.bottom)
                continue
        out.append(a)
    return out


PAIRS = {")": "(", "]": "[", "}": "{", "⟩": "⟨", "⌋": "⌊", "⌉": "⌈"}


def group_delimiters(atoms: list[G]) -> list[G]:
    """Make tall or big ( ... ) into a delimiter that grows with its content."""
    out: list[G] = []
    for a in atoms:
        closer = a.parts["base"] if a.kind == "script" else a
        if closer.kind == "g" and closer.text in PAIRS:
            depth = 0
            for j in range(len(out) - 1, -1, -1):
                if out[j].text == closer.text:
                    depth += 1
                elif out[j].text == PAIRS[closer.text]:
                    if depth:
                        depth -= 1
                        continue
                    inner = out[j + 1:]
                    if closer.big or any(n.kind in ("frac", "nary", "cases", "paren") for n in inner):
                        node = G("paren", out[j].x0, a.x1, closer.base, closer.size, a.top, a.bottom,
                                 text=closer.text, math=True, parts={"body": inner, "open": out[j].text})
                        if a.kind == "script":
                            node = G("script", node.x0, a.x1, node.base, node.size, a.top, a.bottom, math=True,
                                     parts={"base": node, "sup": a.parts["sup"], "sub": a.parts["sub"]})
                        del out[j:]
                        a = node
                    break
        out.append(a)
    return out
