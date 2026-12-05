"""inilite: INI-dialect parser and writer."""

from .config import Config
from .errors import InterpolationError, ParseError

__all__ = ["loads", "dumps", "Config", "ParseError", "InterpolationError"]


def loads(text):
    return Config(text)


def dumps(cfg):
    return cfg.dumps()
