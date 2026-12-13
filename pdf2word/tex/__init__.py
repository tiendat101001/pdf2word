"""PDF -> DOCX for papers made with TeX/LaTeX (single column)."""
from .convert import convert_tex
from .read import is_tex_pdf

__all__ = ["convert_tex", "is_tex_pdf"]
