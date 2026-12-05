"""inilite: a small, strict INI-dialect parser and writer."""
from .config import Config, InterpolationError, ParseError, dumps, loads

__all__ = ["loads", "dumps", "Config", "ParseError", "InterpolationError"]
