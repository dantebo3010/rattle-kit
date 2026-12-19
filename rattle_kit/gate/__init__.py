"""rattle-gate: no sensitive change without evidence."""

from .gate import Config, Result, classify, evaluate, is_evidence

__version__ = "0.1.0"
__all__ = ["Config", "Result", "classify", "evaluate", "is_evidence", "__version__"]
