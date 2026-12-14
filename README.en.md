# pdf2word — offline PDF to editable Word

[Tiếng Việt](README.md) · **English**

Converts a PDF into a `.docx` with **native, editable Word equations**, keeping
page size, indents, answer columns, pictures and page breaks. No AI model, no GPU,
and no file leaves your computer.

## Download and use (Windows)

1. Get `pdf2word.exe` from the [Releases](../../releases/latest) page.
2. Open it; nothing else needs installing. If Windows says "Windows protected your
   PC" (the file is not code-signed), choose **More info** → **Run anyway**.
3. Click **Chọn file PDF…** ("choose PDF files", several at once if you like), wait,
   then click **Mở thư mục kết quả** ("open the result folder"). Each Word file is
   saved next to its PDF.

The window is in Vietnamese. Each file gets a row marked `Xong` (done),
`Cần kiểm tra` (converted; read the lines starting with `!`) or `Lỗi` (failed).
Existing files are never overwritten (`exam (2).docx` is used instead).

## What it handles, and what it does not

| Input | Result |
|---|---|
| PDF exported from Word ("Save as PDF" / "Print to PDF") | Converted |
| Fractions, roots, indices, powers, `{` systems, Vietnamese text | Native Word objects |
| Pictures in Word PDFs | Copied as pictures, so text inside them is not editable |
| Single-column LaTeX papers | Converted (newer, check the result) |
| Scanned or photographed pages | **Not converted**; a warning is shown |
| Watermarks, backgrounds, small icons inside a line | **Not copied**; reported |
| Drawn shapes, bordered tables (Word PDFs) | **Not copied** |
| Text and link colours | **Not kept** |
| Two-column LaTeX layouts, other PDF producers | Not supported / untested |

Developed against a small set of documents (a maths exam outline, lecture notes,
one LaTeX paper). Check the first few conversions from a new source against the PDF.

## Run from source

Python 3.10 or newer.

```bash
pip install -r requirements.txt

python -m pdf2word                       # opens the window
python -m pdf2word exam.pdf              # writes exam.docx next to it
python -m pdf2word folder/ -o out/       # whole folder, all CPU cores
```

Build the single-file `dist/pdf2word.exe`:

```bash
pip install pyinstaller
pyinstaller --onefile --windowed --name pdf2word --paths . --hidden-import PIL._tkinter_finder --collect-all pypdfium2 --collect-all pypdfium2_raw pdf2word_app.py
```

## How it works

A PDF exported from Word still holds every character with its position, size and
font, so the converter reads that directly instead of recognising an image:

1. `pdfread.py` reads every glyph, every thin rule and each picture's position.
   Glyphs without Unicode (small digits, stretched braces and roots) are resolved
   through the OpenType `GSUB`/`MATH` tables of the embedded font.
2. `layout.py` builds equations from geometry: a rule with content above and below
   is a fraction, a rule after `√` is a root, a tall `{` owns the rows beside it.
3. `docxout.py` writes OMML equations, tab stops at the PDF positions, borderless
   tables where answers wrap inside columns, and pictures between the lines.

LaTeX papers are detected automatically and handled in `pdf2word/tex/`: it reads
Type1 glyph names, rebuilds fractions, sums and tall brackets, turns figures into
pictures and booktabs tables into Word tables. Limits: tried on one paper only;
text inside figures is not editable; the Word file uses Times New Roman and Cambria
Math, so line breaks differ from the PDF.

There is no OCR or formula-recognition model: on 167 equations, tiny CPU models
matched exactly only about 64–68 % of the time.

## Testing

```bash
python tests/compare_docx.py reference.docx candidate.docx       # against a reference DOCX
python tests/check_latex.py paper.pdf paper.docx rendered.pdf    # LaTeX paper checks
```

## Libraries

[pdfminer.six](https://github.com/pdfminer/pdfminer.six),
[fontTools](https://github.com/fonttools/fonttools),
[python-docx](https://github.com/python-openxml/python-docx),
[pypdfium2](https://github.com/pypdfium2-team/pypdfium2) and
[Pillow](https://github.com/python-pillow/Pillow), each under its own licence.

## Licence

[MIT](LICENSE)
