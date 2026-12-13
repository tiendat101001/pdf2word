"""Score a converted DOCX against a reference DOCX, equations included.

Both files are flattened to one string (equations as \\frac, \\sqrt, ^{ }, \\cases)
with whitespace removed, then diffed.

  python tests/compare_docx.py reference.docx candidate.docx [--diffs N]
"""
from __future__ import annotations

import argparse
import difflib
import re
import sys
import unicodedata

from docx import Document
from docx.oxml.ns import qn


def tag(el):
    return el.tag.split("}")[-1]


def child(el, name):
    return el.find(qn(f"m:{name}"))


def walk(el) -> str:
    t = tag(el)
    if t.endswith("Pr"):
        return ""
    if t == "t":
        return el.text or ""
    if t == "f":
        return f"\\frac{{{walk(child(el, 'num'))}}}{{{walk(child(el, 'den'))}}}"
    if t == "rad":
        deg = child(el, "deg")
        d = walk(deg) if deg is not None else ""
        return f"\\sqrt{'[' + d + ']' if d else ''}{{{walk(child(el, 'e'))}}}"
    if t == "sSup":
        return f"{walk(child(el, 'e'))}^{{{walk(child(el, 'sup'))}}}"
    if t == "sSub":
        return f"{walk(child(el, 'e'))}_{{{walk(child(el, 'sub'))}}}"
    if t == "d":
        pr = child(el, "dPr")
        beg, end = "(", ")"
        if pr is not None:
            if child(pr, "begChr") is not None:
                beg = child(pr, "begChr").get(qn("m:val"))
            if child(pr, "endChr") is not None:
                end = child(pr, "endChr").get(qn("m:val"))
        body = "".join(walk(e) for e in el.findall(qn("m:e")))
        if beg == "{" and not end:
            return f"\\cases{{{body.rstrip(';')}}}"
        return beg + body + end
    if t == "eqArr":
        return ";".join(walk(e) for e in el.findall(qn("m:e")))
    if t == "m":  # matrix
        return ";".join(walk(r) for r in el.findall(qn("m:mr")))
    return "".join(walk(c) for c in el)


def flatten(path: str) -> str:
    text = "".join(walk(p) + "\n" for p in Document(path).element.body.iter(qn("w:p")))
    text = text.replace("\u00b2", "^{2}").replace("\u00b3", "^{3}")
    text = unicodedata.normalize("NFKC", text.replace("\u200b", ""))
    text = re.sub(r"\^\{([\u2218\u00b0\u2032'])\}", r"\1", text)  # degree / prime as superscript or plain
    for a, b in (("\u2218", "\u00b0"), ("\u2032", "'"), ("\u27c2", "\u22a5"), ("\u223d", "\u223c"), ("\u2236", ":")):
        text = text.replace(a, b)
    text = text.replace("−", "-").replace("⋅", "·").replace("△", "Δ")
    text = re.sub(r"[•°](?=(Nh|Tìm|Vận|Nắm))", "", text)  # list bullets
    return re.sub(r"\s+", "", text)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("reference")
    ap.add_argument("candidate")
    ap.add_argument("--diffs", type=int, default=60)
    a = ap.parse_args()
    ref, cand = flatten(a.reference), flatten(a.candidate)
    sm = difflib.SequenceMatcher(None, ref, cand, autojunk=False)
    ops = [o for o in sm.get_opcodes() if o[0] != "equal"]
    same = sum(b.size for b in sm.get_matching_blocks())
    print(f"reference chars {len(ref)}, candidate chars {len(cand)}")
    print(f"reference reproduced: {100 * same / len(ref):.2f}%   differing spots: {len(ops)}")
    for _, i1, i2, j1, j2 in ops[: a.diffs]:
        print(f"  ref [{ref[max(0, i1 - 18):i1]}|{ref[i1:i2]}|{ref[i2:i2 + 12]}]  got |{cand[j1:j2]}|")


if __name__ == "__main__":
    main()
