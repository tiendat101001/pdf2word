# pdf2word — offline PDF to editable Word for exam papers

Converts a PDF that was exported from Word into a `.docx` with **native, editable
Word equations**, keeping page size, indents, answer columns and page breaks.
No AI model, no GPU, no internet.

## Use

```bash
pip install -r requirements.txt

python -m pdf2word                       # opens a small window
python -m pdf2word exam.pdf              # writes exam.docx next to it
python -m pdf2word folder/ -o out/       # whole folder, all CPU cores
```

Existing files are never overwritten (`exam (2).docx` is used instead).

The window is in Vietnamese. Each file gets a row marked `Xong`, `Cần kiểm tra`
or `Lỗi`, with the reason on the lines starting with `!`. **Mở thư mục kết quả**
opens File Explorer with the Word file selected; it turns green when all is well
and orange when something needs checking. Light/dark follows Windows until you
pick one.

To build the single-file `dist/pdf2word.exe` (needs `pip install pyinstaller`):

```bash
pyinstaller --onefile --windowed --name pdf2word --paths . --hidden-import PIL._tkinter_finder --collect-all pypdfium2 --collect-all pypdfium2_raw pdf2word_app.py
```

## What it handles, and what it does not

| Input | Result |
|---|---|
| PDF with a text layer (Word "Save as PDF" / "Print to PDF") | Converted |
| Fractions, roots, indices, powers, `{` systems, Vietnamese text | Native Word objects |
| Scanned or photographed pages | **Not converted**; a warning is shown |
| Pictures, drawn figures, bordered tables (Word PDFs) | **Not copied**; pictures are reported |
| Single-column LaTeX papers | Converted (see below); newer, check the result |
| Two-column LaTeX layouts, other tools | Not supported / untested |

Developed against one 6-page Vietnamese maths paper. Check the first few
conversions from a new source against the PDF.

## How it works

1. `pdfread.py` reads every glyph (position, size, font) and every thin rule.
   Glyphs without Unicode (small digits, stretched braces and roots) are resolved
   through the OpenType `GSUB`/`MATH` tables of the embedded font.
2. `layout.py` builds equations from geometry: a rule with content above and below
   is a fraction, a rule after `√` is a root, a tall `{` owns the rows beside it.
3. `docxout.py` writes OMML equations, tab stops at the PDF positions, and
   borderless tables where answers wrap inside columns.

## LaTeX papers

Chosen automatically from the PDF's fonts. The code is in `pdf2word/tex/`, and
the plan and limits are in `docs/latex-plan.md`. Figures are copied as pictures,
so their text is not editable. To check a conversion:

```bash
python tests/check_latex.py paper.pdf paper.docx rendered.pdf
```

## Why no OCR or formula model

On perfect crops of this paper's 167 equations, tiny CPU models were not accurate
enough for unattended use (`tests/bench_formula_model.py`):

| Model | Exact | Time per equation |
|---|---|---|
| PP-FormulaNet-S | 64.1 % | 0.67 s |
| PP-FormulaNet_plus-S | 67.7 % | 0.67 s |

Reading the PDF's own glyphs converts all 6 pages in about 1.2 s.

## Testing

```bash
python tests/compare_docx.py reference.docx candidate.docx
```

`tools/pdf_ocr_docx/` holds the earlier OCR experiments and is not used.
