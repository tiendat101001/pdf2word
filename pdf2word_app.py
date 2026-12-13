"""Entry point for the packaged Windows app (PyInstaller)."""
import multiprocessing
import sys

from pdf2word.__main__ import main

if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
