"""inilite: INI-dialect parser and writer."""
from .config import Config
from .errors import InterpolationError, ParseError

__all__ = ["Config", "InterpolationError", "ParseError", "dumps", "loads"]


def loads(text):
    """Parse ``text`` into a :class:`Config`; raises :class:`ParseError`."""
    return Config(text)


def dumps(cfg):
    """Return the document text of ``cfg``."""
    return cfg.dumps()
