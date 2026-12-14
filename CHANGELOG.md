# Changelog

## 1.1.0 (2026-12-14)

- New: single-column LaTeX papers. Equations become native Word equations,
  figures become pictures, booktabs tables become Word tables.
- New: pictures in Word PDFs are copied, in their place between the lines.
- Fixed: the output uses the PDF's body font instead of always Times New Roman.
- Fixed: a hat or bar drawn over a letter in an equation stays on that letter.

## 1.0.1 (2026-12-14)

- Fixed: table properties were written in an order the Word schema rejects, so
  Word could report unreadable content.

## 1.0.0 (2026-12-14)

First stable release, for PDFs exported from Microsoft Word.

- Native, editable Word equations rebuilt from the PDF's own glyphs; no AI model,
  no internet.
- Keeps page size, indents, answer columns and page breaks.
- Command line (files or folders, all CPU cores) and a Vietnamese desktop window
  with light/dark themes.

Known limits: scanned pages, pictures and bordered tables are not converted.
PDFs made with LaTeX are not supported.
