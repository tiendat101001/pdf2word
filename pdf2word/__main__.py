"""Batch conversion: python -m pdf2word FILE_OR_FOLDER... [-o OUTDIR] [-j JOBS]

Without arguments the desktop window opens. Files are converted in parallel,
one process per CPU core.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from .batch import find_pdfs, plan, run


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        from .app import main as gui

        gui()
        return 0
    ap = argparse.ArgumentParser(prog="pdf2word", description="Offline PDF to editable Word.")
    ap.add_argument("inputs", nargs="+", help="PDF files or folders")
    ap.add_argument("-o", "--outdir", type=Path, help="output folder (default: next to each PDF)")
    ap.add_argument("-j", "--jobs", type=int, default=os.cpu_count() or 1)
    args = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if args.outdir:
        args.outdir.mkdir(parents=True, exist_ok=True)
    failed = 0
    for report in run(plan(find_pdfs(args.inputs), args.outdir), args.jobs):
        print(report, flush=True)
        failed += report.failed
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
