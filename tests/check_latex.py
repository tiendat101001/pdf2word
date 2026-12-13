"""Acceptance checks for a converted LaTeX paper.

    python tests/check_latex.py paper.pdf paper.docx [rendered.pdf]

`rendered.pdf` is the DOCX exported by Word or LibreOffice; with it the page
count is checked too.
"""
import re
import sys
import unicodedata
import zipfile
from collections import Counter

import pypdfium2 as pdfium
from docx import Document
from pdfminer.high_level import extract_pages, extract_text
from pdfminer.layout import LTChar, LTTextContainer


def words(text: str) -> list[str]:
    text = unicodedata.normalize("NFKC", text).lower()
    return re.findall(r"[a-z]{4,}", text)


def pdf_words(path: str) -> Counter:
    """Words of the running text: horizontal TeX fonts only (not figure labels)."""
    found: list[str] = []
    for page in extract_pages(path):
        for box in page:
            if not isinstance(box, LTTextContainer):
                continue
            for line in box:
                if not isinstance(line, LTTextContainer):  # vertical boxes hold glyphs directly
                    continue
                text = ""
                for ch in line:
                    if isinstance(ch, LTChar):
                        tex = re.match(r"(.*\+)?(CM|SF|MS)", ch.fontname)
                        text += ch.get_text() if tex and ch.upright else " "
                    else:
                        text += ch.get_text()
                found.append(text)
    joined = re.sub(r"-\n\s*", "", "\n".join(found))
    return Counter(words(joined))


def main(pdf: str, docx: str, rendered: str | None = None) -> int:
    with zipfile.ZipFile(docx) as z:
        xml = z.read("word/document.xml").decode("utf-8")
    texts = re.findall(r"<(?:w|m):t(?: [^>]*)?>([^<]*)<|(</w:p>)", xml)
    body = "".join(t if not end else "\n" for t, end in texts)
    captions = set(re.findall(r"Figure (\d+):", body))
    expected = set(re.findall(r"Figure (\d+):", extract_text(pdf)))
    pictures = len(Document(docx).inline_shapes)

    outside_tables = re.sub(r"<w:tbl>.*?</w:tbl>", "", xml, flags=re.S)
    single = run = 0
    for line in "".join(t if not end else "\n" for t, end in
                        re.findall(r"<(?:w|m):t(?: [^>]*)?>([^<]*)<|(</w:p>)", outside_tables)).split("\n"):
        run = run + 1 if len(line.strip()) == 1 else 0
        single = max(single, run)

    want = pdf_words(pdf)
    # symbols of a formula sit next to each other ("Ehit"), so count substrings
    text = unicodedata.normalize("NFKC", body).lower()
    have = Counter({w: text.count(w) for w in want})
    recall = sum((want & have).values()) / max(1, sum(want.values()))

    results = [
        ("unreadable symbols", body.count("�"), body.count("�") == 0),
        ("longest run of one-letter paragraphs", single, single < 4),
        ("figure captions kept", f"{len(captions & expected)} / {len(expected)}", captions >= expected),
        ("pictures", pictures, pictures >= len(expected) > 0),
        ("running-text words present", f"{recall:.1%}", recall >= 0.95),
        ("equations", xml.count("<m:oMath>"), xml.count("<m:oMath>") > 100),
    ]
    if rendered:
        a, b = len(pdfium.PdfDocument(pdf)), len(pdfium.PdfDocument(rendered))
        results.append(("pages PDF / rendered", f"{a} / {b}", a == b))
    for name, value, ok in results:
        print(f"{'PASS' if ok else 'FAIL'}  {name}: {value}")
    if recall < 0.99:
        print("      most missing:", (want - have).most_common(12))
    return 0 if all(ok for *_, ok in results) else 1


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:4]))
