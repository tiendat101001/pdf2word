"""Offline PDF -> editable Word converter for exam papers."""
from .core import Report, convert

__version__ = "1.1.0.dev0"
__all__ = ["convert", "Report", "__version__"]
