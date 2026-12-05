"""inilite: an INI-dialect parser and writer."""

from .config import Config
from .errors import InterpolationError, ParseError

__all__ = ["loads", "dumps", "Config", "ParseError", "InterpolationError"]


def loads(text):
    """Parse ``text`` into a :class:`Config`."""
    return Config(text)


def dumps(cfg):
    """Return the document text of ``cfg``."""
    return cfg.dumps()
