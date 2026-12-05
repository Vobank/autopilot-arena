"""inilite: INI-dialect parser and writer (standard library only)."""

from .config import Config
from .errors import InterpolationError, ParseError

__all__ = ["loads", "dumps", "Config", "ParseError", "InterpolationError"]


def loads(text: str) -> Config:
    """Parse ``text`` into a :class:`Config`; raises :class:`ParseError`."""
    return Config(text)


def dumps(cfg: Config) -> str:
    """Return the document text of ``cfg`` (BOM removed, CRLF as LF)."""
    return cfg._text()
