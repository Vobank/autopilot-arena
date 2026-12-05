"""inilite: INI-dialect parser and writer."""

from .config import Config
from .errors import InterpolationError, ParseError
from .parser import split_lines

__all__ = ["loads", "dumps", "Config", "ParseError", "InterpolationError"]


def loads(text):
    """Parse ``text`` into a :class:`Config`."""
    return Config(split_lines(text))


def dumps(cfg):
    """Return the document text of ``cfg``."""
    return cfg.dumps()
