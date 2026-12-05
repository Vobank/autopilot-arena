"""inilite: INI-dialect parser and writer."""

from .config import Config
from .errors import InterpolationError, ParseError

__all__ = ["loads", "dumps", "Config", "ParseError", "InterpolationError"]


def loads(text):
    """Parse ``text`` into a :class:`Config`."""
    return Config(text)


def dumps(cfg):
    """Serialize ``cfg`` back to text (BOM and CRLF normalized)."""
    return cfg._text
