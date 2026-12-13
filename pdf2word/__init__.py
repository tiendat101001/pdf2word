"""Offline PDF -> editable Word converter for exam papers."""
from .core import Report, convert

__version__ = "1.0.1"
__all__ = ["convert", "Report", "__version__"]
